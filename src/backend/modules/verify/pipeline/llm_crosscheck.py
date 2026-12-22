"""
Step: Application-form cross-check (a.k.a "LLM cross-check").

Takes the OCR text from a single uploaded document and compares only the
fields relevant to THAT document type (e.g. a passport only checks
name/passport_number/nationality - it doesn't care about board exam
percentage) against what the student typed into their application form.

If ANTHROPIC_API_KEY is set, Claude does the comparison (handles messy OCR,
name variants, etc. much better than string matching). Otherwise falls back
to a deterministic fuzzy-match scorer (rapidfuzz) so the pipeline always
works offline/for demos.

Produces a plain-language `student_alert` message whenever something looks
inconsistent, meant to be shown directly to the student so they can fix or
explain the discrepancy before it holds up their application.

Embedded-module notes (vs the original standalone app):
  * ``rapidfuzz`` is imported lazily inside the fallback scorer so importing
    this module never requires the dependency (per src/backend/modules rules).
  * The API key is resolved through ``config/env.py`` (load_env + validation),
    NOT a bare ``os.environ`` read. The host app never called ``load_dotenv()``,
    so a bare read would silently never find a key placed in the repo-root
    ``.env`` -- the exact root cause of the SOP module's "stuck in fallback"
    bug. ``anthropic`` itself stays lazily imported as before.
"""
from __future__ import annotations

import json
import re
from typing import Any, Dict, List

from ..config.env import get_anthropic_key


def _fuzzy_field_score(field_value: str, ocr_text: str, fuzz: Any) -> int:
    if not field_value:
        return 0
    field_value = str(field_value).strip()
    text = ocr_text.lower()
    if re.fullmatch(r"[\d.]+%?", field_value):
        # Exact ID/roll match with digit boundaries (12345678 must match itself,
        # but 45 must not match inside it).
        if re.search(r"(?<!\d)" + re.escape(field_value.rstrip("%")) + r"(?!\d)", ocr_text):
            return 100
    elif field_value.lower() in text:
        return 100
    # Numeric fields: 86 == 86.0 == 86% (percentage/GPA/score tolerance).
    try:
        target = float(field_value.rstrip("%"))
        for num in re.findall(r"(?<!\d)\d{1,3}(?:\.\d{1,2})?(?!\d)", ocr_text):
            if abs(float(num) - target) <= 0.51:
                return 100
    except ValueError:
        pass
    # Board aliases: CBSE == Central Board of Secondary Education, etc.
    aliases = {"cbse": "central board of secondary education",
               "icse": "council for the indian school certificate",
               "isc": "council for the indian school certificate"}
    if aliases.get(field_value.lower(), "") in text and field_value.lower() in aliases:
        return 100
    # Name fields: every significant token present (order/case-proof).
    tokens = [t for t in re.split(r"[^a-z]+", field_value.lower()) if len(t) > 2]
    if len(tokens) >= 2 and all(t in text for t in tokens):
        return 100
    if re.fullmatch(r"[\d.]+%?", field_value):
        return 0  # numeric mismatch is a mismatch; fuzzy would match substrings of roll numbers
    return int(fuzz.partial_ratio(field_value.lower(), text))


def _rule_based_crosscheck(record: Dict[str, Any], fields: List[str], ocr_text: str) -> Dict[str, Any]:
    from rapidfuzz import fuzz

    field_scores = {f: _fuzzy_field_score(record.get(f, ""), ocr_text, fuzz) for f in fields if record.get(f)}
    if not field_scores:
        return {"method": "rule_based_fuzzy_match", "field_scores": {},
                "average_match_score": None, "mismatched_fields": [],
                "reasoning": "No application fields were available to cross-check; inconclusive, not a mismatch."}
    avg_score = sum(field_scores.values()) / len(field_scores)
    mismatches = [f for f, score in field_scores.items() if score < 60]
    return {
        "method": "rule_based_fuzzy_match",
        "field_scores": field_scores,
        "average_match_score": round(avg_score, 1),
        "mismatched_fields": mismatches,
        "reasoning": "Compared each relevant application field against extracted document text (exact, numeric-tolerant and name-token matching, then fuzzy). Fields below 60 are likely mismatches.",
    }


def _llm_crosscheck(record: Dict[str, Any], fields: List[str], ocr_text: str, doc_label: str) -> Dict[str, Any] | None:
    api_key = get_anthropic_key()
    if not api_key:
        return None
    try:
        import anthropic
    except ImportError:
        return None

    client = anthropic.Anthropic(api_key=api_key)
    relevant_record = {f: record.get(f) for f in fields if record.get(f)}

    prompt = f"""You are a document-verification assistant for a college admissions office.

Compare the OCR text extracted from a student's uploaded "{doc_label}" against
the relevant fields the student originally typed into their application form.
Only these fields matter for this document type: {fields}

APPLICATION FORM VALUES (submitted by student):
{json.dumps(relevant_record, indent=2)}

OCR TEXT (extracted from the uploaded document):
\"\"\"
{ocr_text[:4000]}
\"\"\"

Decide whether the document is consistent with the application form values.
Respond ONLY with a JSON object (no markdown, no preamble) in exactly this shape:
{{
  "average_match_score": <0-100 integer, overall consistency>,
  "mismatched_fields": [<field names that do NOT appear to match the OCR text>],
  "reasoning": "<2-3 sentence explanation>"
}}"""

    try:
        response = client.messages.create(
            model="claude-sonnet-4-6",
            max_tokens=500,
            messages=[{"role": "user", "content": prompt}],
        )
        text = "".join(block.text for block in response.content if hasattr(block, "text"))
        cleaned = re.sub(r"^```json|```$", "", text.strip(), flags=re.MULTILINE).strip()
        parsed = json.loads(cleaned)
        parsed["method"] = "llm_claude"
        return parsed
    except Exception:
        return None


def crosscheck(record: Dict[str, Any], fields: List[str], ocr_text: str, doc_label: str) -> Dict[str, Any]:
    result: Dict[str, Any] = {
        "step": "form_crosscheck",
        "flags": [],
        "suspicious": False,
        "student_alert": None,
    }

    if len((ocr_text or "").strip()) < 15:
        result.update({"method": "skipped_no_text", "field_scores": {},
                       "average_match_score": None, "mismatched_fields": []})
        result["flags"].append("No readable text was extracted, so fields could not be cross-checked. Re-upload a clearer scan.")
        result["student_alert"] = f"{doc_label}: could not be read - please re-upload a clear, full-page scan/photo."
        result["inconclusive"] = True
        return result
    llm_result = _llm_crosscheck(record, fields, ocr_text, doc_label)
    check_result = llm_result or _rule_based_crosscheck(record, fields, ocr_text)
    result.update(check_result)

    if result.get("average_match_score") is not None and (result["average_match_score"] < 60 or result.get("mismatched_fields")):
        mismatched = result.get("mismatched_fields") or []
        pretty_fields = ", ".join(m.replace("_", " ") for m in mismatched) or "some details"
        result["flags"].append(
            f"Overall match score ({result.get('average_match_score')}) is low for this document; "
            f"fields that look inconsistent: {pretty_fields or 'none specifically identified'}."
        )
        result["suspicious"] = True
        result["student_alert"] = f"{doc_label}: mismatch on {pretty_fields}."

    return result
