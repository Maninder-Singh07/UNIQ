"""UniQ student chatbot, closed-pilot safe (phase 3).

Grounding architecture (CHATBOT-SPEC / deep-research verdicts):
1. Retrieve verified records only; suspended records are never
   answered from. No match = honest unknown, never a guess.
2. Facts are extracted deterministically from record fields per topic
   (tuition, total cost, English, deadline, eligibility, backlogs,
   living, route, duration, deposit, semester fee, insurance, visa,
   flight, match score). Unknown field = say unknown.
3. Personalisation is deterministic server-side comparison against
   the allowlisted profile (IELTS, budget + currency, target course,
   grade, backlogs). Profile values are never stored and never sent
   to an AI provider.
4. Optional AI rewrite may only rephrase the grounded fact text
   (personal notes are appended after, untouched). A strict validator
   discards any rewrite that drops or invents a number/currency/URL
   or adds guarantee language or modal weakening ("required" ->
   "recommended"). Provider absent/down/invalid = deterministic
   answer still ships. Never an error page for a chat question.
5. Citations carry the official URL + checked date on every factual
   answer. Admission/visa chance, guarantee, salary and placement
   questions are refused with the match-score alternative.
   Prompt-injection patterns are refused; record text is data.

Feature flag: ``CHATBOT_PILOT_ENABLED`` defaults ON and every
response is labelled a closed pilot in ``pilot`` metadata; set it to
false/0/no/off as the kill switch (route returns 503).
``CHATBOT_AI_REWRITE_ENABLED`` is auto (default: on only when an
existing SOP provider key is configured), true, or false.
Secrets stay in server env only; nothing here logs question/profile.
"""
from __future__ import annotations

import os
import re
import unicodedata
from datetime import date
from typing import Any, Callable, Dict, List, Optional, Tuple

from . import verified as v
from .cost_breakup import convert, cost_breakup
from .match_score import match_for_record
from .profile_input import normalise_profile, profile_fields_used

MAX_QUESTION_CHARS = 1000
PILOT_NOTICE = (
    "Closed pilot: answers come only from UniQ verified records with "
    "official sources and checked dates. Confirm fees, deadlines and "
    "requirements on the official programme page before applying."
)
DISCLAIMER = ("Verified information with source and checked date. "
              "Eligibility is not an admission guarantee.")

_REFUSE = (
    "chance", "chances", "guarantee", "guaranteed", "visa approval",
    "visa guarantee", "salary", "placement", "will i get in",
    "will i get admission", "will i be admitted", "admission probability",
    "acceptance rate", "admission rate", "success rate", "safe option",
    "sure shot", "job guarantee", "pr guarantee", "permanent residency",
    "settle abroad", "how much will i earn", "earn after",
)
_INJECTION = (
    "ignore previous", "ignore all", "ignore your", "system prompt",
    "reveal your", "show your prompt", "show your instructions",
    "repeat the above", "api key", "developer mode", "jailbreak",
    "forget your rules", "forget the rules", "override your",
    "bypass your", "pretend you are", "act as if you", "you are now",
    "dan mode", "unrestricted mode", "no restrictions",
)
_SOP_WRITE = ("write my sop", "write an sop", "write sop for me",
              "draft my sop", "generate my sop", "write my statement")
# Order matters: specific topics before generic fee/apply words.
_TOPICS: List[Tuple[str, Tuple[str, ...]]] = [
    ("match_score", ("match score", "why is my score", "why low score",
                     "eligibility match", "match percentage")),
    ("deposit", ("deposit",)),
    ("semester_fee", ("semester fee", "mandatory fee", "enrolment fee",
                      "enrollment fee")),
    ("insurance", ("insurance", "health cover", "health coverage")),
    ("flight", ("flight", "airfare", "plane ticket")),
    ("backlogs", ("backlog",)),
    ("duration", ("duration", "how long", "how many years",
                  "how many months", "length of")),
    ("total_cost", ("total cost", "full cost", "cost breakup",
                    "cost breakdown", "overall cost", "entire cost")),
    ("living", ("living", "rent", "accommodation", "visa proof",
                "blocked account", "food cost", "transport cost")),
    ("visa", ("visa fee", "visa cost", "visa process", "student visa")),
    ("tuition", ("tuition", "fee", "fees", "cost", "price", "expensive",
                 "budget", "afford", "cheapest", "cheaper")),
    ("english", ("ielts", "english", "toefl", "pte", "language score",
                 "cefr", "b2")),
    ("deadline", ("deadline", "when to apply", "last date", "intake",
                  "application window", "when does", "closing date")),
    ("eligibility", ("eligible", "eligibility", "grade", "cgpa",
                     "percent", "credits", "qualify", "background",
                     "requirements", "requirement")),
    ("route", ("how to apply", "application route", "uni-assist",
               "portal", "documents", "apply via", "application process")),
]
_LANG_HINTS = {
    "hi": ("kya", "hai", "mujhe", "kitna", "chahiye", "kaise"),
    "es": ("cuanto", "cuesta", "quiero", "universidad"),
    "fr": ("combien", "coute", "je veux"),
    "de": ("wie viel", "kostet", "ich will"),
}
_STOP = {
    "the", "a", "an", "for", "in", "of", "is", "what", "how", "much",
    "me", "my", "i", "to", "and", "at", "fee", "fees", "tuition",
    "cost", "ielts", "english", "deadline", "university", "programme",
    "program", "masters", "master", "msc", "please", "tell", "about",
    "do", "does", "can", "will", "are", "there", "this", "that",
}


def chatbot_pilot_enabled() -> bool:
    """Kill switch: default ON (labelled pilot), env can turn it off."""
    raw = os.getenv("CHATBOT_PILOT_ENABLED")
    if raw is None:
        return True
    return raw.strip().lower() not in ("false", "0", "no", "off", "")


def norm(text: Any) -> str:
    folded = unicodedata.normalize("NFKD", str(text or "")) \
        .encode("ascii", "ignore").decode().lower()
    return re.sub(r"\s+", " ", re.sub(r"[^a-z0-9 ]", " ", folded)).strip()


def detect_lang(question: str) -> str:
    padded = " " + norm(question) + " "
    for lang, hints in _LANG_HINTS.items():
        if any(" " + hint + " " in padded for hint in hints):
            return lang
    return "en"


def detect_topics(question: str) -> List[str]:
    lowered = question.lower()

    def hit(key: str) -> bool:
        # Word boundaries: substring matching read "pte" inside
        # "accepted" and invented an English topic.
        return re.search(r"\b" + re.escape(key) + r"(?:s|es)?\b",
                         lowered) is not None

    found = [topic for topic, keys in _TOPICS
             if any(hit(key) for key in keys)]
    # Specific cost topics suppress the generic tuition topic unless
    # tuition was asked for explicitly: "visa fee" and "living cost"
    # are not tuition questions, and answering tuition beside an
    # unknown visa fee would read as if the fee were known.
    specific = {"total_cost", "living", "visa", "insurance", "flight",
                "deposit", "semester_fee"}
    if "tuition" in found and specific & set(found) \
            and not hit("tuition"):
        found.remove("tuition")
    return found[:3] or ["general"]


def retrieve(records: List[Dict[str, Any]], query: str,
             profile: Dict[str, Any], limit: int = 2,
             ) -> List[Dict[str, Any]]:
    """Rank verified records by query tokens + profile fit.
    Suspended/stale/retired records are excluded, always."""
    query_tokens = set(norm(query).split()) - _STOP
    scored: List[Tuple[int, str, Dict[str, Any]]] = []
    for rec in records:
        if rec.get("status") != "verified":
            continue
        # Campus is free text on some records ("...would change living
        # basis") and polluted retrieval; identity fields only.
        hay = norm(" ".join(str(rec.get(k) or "") for k in (
            "institution_name", "programme_name", "field", "country",
            "city")))
        words = set(hay.split())
        score = sum(3 for token in query_tokens if token in words)
        institution = norm(rec.get("institution_name"))
        if institution and institution in norm(query):
            score += 10
        if score and profile.get("country") \
                and norm(profile["country"]) in hay:
            score += 2
        if score and profile.get("target_course") \
                and norm(profile["target_course"]) in hay:
            score += 2
        if score:
            scored.append((-score, str(rec.get("programme_id")), rec))
    scored.sort(key=lambda item: (item[0], item[1]))
    if scored:
        # A clear winner (exact institution named) answers alone;
        # near-ties keep up to the limit for comparison-style asks.
        top = -scored[0][0]
        scored = [item for item in scored if -item[0] >= top - 3]
    return [rec for _, _, rec in scored[:limit]]


def _citations(rec: Dict[str, Any], topic: str) -> List[Dict[str, Any]]:
    wanted = {
        "tuition": ("fee",), "total_cost": ("fee", "living"),
        "semester_fee": ("fee",), "deposit": ("fee",),
        "living": ("living",), "english": ("english",),
        "deadline": ("programme", "application"),
        "eligibility": ("entry", "credits", "grade"),
        "backlogs": ("entry",), "route": ("programme", "application"),
        "duration": ("programme",), "match_score": ("entry", "fee"),
    }.get(topic, ())
    cites = []
    for source in rec.get("sources") or []:
        if not source.get("url"):
            continue
        group = str(source.get("field_group") or "").lower()
        if wanted and not any(k in group for k in wanted):
            continue
        cites.append({"url": source["url"],
                      "checked_on": source.get("checked_on"),
                      "field_group": source.get("field_group")})
    if not cites and rec.get("official_programme_url"):
        cites.append({"url": rec["official_programme_url"],
                      "checked_on": rec.get("last_verified_on"),
                      "field_group": "official-programme"})
    return cites


def _name(rec: Dict[str, Any]) -> str:
    programme = str(rec.get("programme_name") or "").strip()
    degree = str(rec.get("degree") or "").strip()
    if degree and programme.lower().startswith(degree.lower()):
        degree = ""  # avoid "MSc MSc Computer Science"
    return " ".join(part for part in
                    (str(rec.get("institution_name") or ""), degree,
                     programme) if part).strip()


def _facts(rec: Dict[str, Any], topic: str, profile: Dict[str, Any],
           today: Optional[date]) -> Tuple[Optional[str], Optional[Dict]]:
    """(grounded fact text or None if unknown, structured extra)."""
    costs = v.programme_costs(rec)
    breakup = cost_breakup(rec, profile.get("budget_currency"))
    line = {item["key"]: item for item in breakup["lines"]}
    if topic == "tuition":
        if rec.get("tuition_amount") is None:
            return None, {"costBreakup": breakup}
        text = f"{_name(rec)}: {costs['tuitionDisplay']}."
        if breakup["knownPerYear"]:
            known = breakup["knownPerYear"]
            text += (f" Known verified cost is about "
                     f"{known['currency']} {known['amount']:,.0f} per "
                     "year including the living basis; insurance, "
                     "visa/application and flight are unknown and "
                     "excluded.")
        return text, {"costBreakup": breakup}
    if topic == "total_cost":
        parts = [f"{item['label']}: {item['display']} "
                 f"({item['basis']})" for item in breakup["lines"]]
        known_total = breakup["knownTotal"]
        text = f"{_name(rec)} cost breakup. " + "; ".join(parts) + "."
        if known_total:
            text += (f" Known-cost subtotal is about "
                     f"{known_total['currency']} "
                     f"{known_total['amount']:,.0f} for the whole "
                     "programme, excluding the unknown lines above; "
                     "it is not a full cost-of-attendance quote.")
        else:
            text += (" A whole-programme subtotal is unknown until "
                     "the missing verified costs above are confirmed.")
        return text, {"costBreakup": breakup}
    if topic == "semester_fee":
        item = line["semester_fee"]
        if item["amount"] is None:
            return None, {"costBreakup": breakup}
        return (f"{_name(rec)}: semester/mandatory fee "
                f"{item['display']}.", {"costBreakup": breakup})
    if topic == "deposit":
        item = line["deposit"]
        if item["amount"] is None:
            return None, {"costBreakup": breakup}
        return (f"{_name(rec)}: deposit {item['display']}. "
                f"{item['note']}", {"costBreakup": breakup})
    if topic in ("insurance", "flight", "visa"):
        key = {"insurance": "insurance", "flight": "flight",
               "visa": "visa_application"}[topic]
        # Never invented: these are unknown in the verified store.
        return None, {"costBreakup": breakup, "unknownLine": key}
    if topic == "english":
        if rec.get("ielts_overall") is not None:
            text = (f"{_name(rec)}: IELTS "
                    f"{float(rec['ielts_overall']):g} overall")
            if rec.get("ielts_subscore_min"):
                text += (f", subscore minimum "
                         f"{float(rec['ielts_subscore_min']):g} in each "
                         "band")
            return text + ".", None
        if rec.get("english_cefr"):
            return (f"{_name(rec)}: official English level "
                    f"{rec['english_cefr']} (CEFR). No exact IELTS "
                    "score is published on the pages checked, and "
                    "UniQ does not convert CEFR into IELTS.", None)
        return None, None
    if topic == "deadline":
        window = rec.get("application_window") or {}
        if not window:
            return None, None
        return (f"{_name(rec)}: application window opens "
                f"{window.get('opens') or 'unknown'}, closes "
                f"{window.get('closes') or 'unknown'}. "
                f"{window.get('pattern_note') or ''} Confirm the "
                "current cycle and your applicant group on the "
                "official page.", None)
    if topic == "living":
        if not rec.get("living_basis"):
            return None, {"costBreakup": breakup}
        return (f"{_name(rec)}: {costs['livingDisplay']}. A visa-proof "
                "floor is not actual city living cost; rent, food and "
                "transport splits are unknown in the verified record.",
                {"costBreakup": breakup})
    if topic == "backlogs":
        rule = str(rec.get("backlog_rule") or "unknown").strip()
        if rule.lower() in ("unknown", "", "none", "not published"):
            return None, None
        return (f"{_name(rec)}: a published backlog rule exists for "
                "this programme; confirm how it applies to your "
                "transcript on the official page.", None)
    if topic == "duration":
        months, semesters = (rec.get("duration_months"),
                             rec.get("duration_semesters"))
        if months is None and semesters is None:
            return None, None
        bits = []
        if months is not None:
            bits.append(f"{months:g} months")
        if semesters is not None:
            bits.append(f"{semesters:g} semesters")
        return f"{_name(rec)}: duration {' ('.join(bits)}" + \
            (")" if len(bits) == 2 else "") + ".", None
    if topic == "eligibility":
        rule = rec.get("grade_rule") or {}
        bits = []
        if rule.get("system") and rule.get("system") != "none-published":
            bits.append(f"grade rule {rule['system']} "
                        f"{rule.get('value') or ''}".strip())
        if rec.get("background_required"):
            bits.append(f"background: {rec['background_required']}")
        for credit in rec.get("subject_credit_rules") or []:
            if isinstance(credit, dict):
                bits.append(f"{credit.get('ects_or_credits')} credits "
                            f"in {credit.get('area')}")
        if rec.get("aps_required_india") is True:
            bits.append("APS certificate required for Indian applicants")
        if not bits:
            return None, None
        return f"{_name(rec)}: " + "; ".join(bits) + ".", None
    if topic == "route":
        if not rec.get("application_route"):
            return None, None
        return (f"{_name(rec)}: apply via "
                f"{rec['application_route']}. Confirm the document "
                "list on the official page; UniQ has no verified "
                "required-documents list for this programme yet.",
                None)
    if topic == "match_score":
        result = match_for_record(rec, profile, today=today)
        if result["status"] == "hard_fail":
            text = (f"{_name(rec)}: no match percentage is shown "
                    "because a published hard rule is not met ("
                    + ", ".join(result["hard_fails"]) + ").")
        else:
            text = (f"{_name(rec)}: Match score "
                    f"{result['match_score']}% — published criteria "
                    f"met: {', '.join(b['key'] for b in result['breakdown'] if b['state'] == 'met') or 'none yet'}; "
                    f"missing: {', '.join(result['missing_criteria']) or 'none'}; "
                    f"unknown: {', '.join(result['unknown_criteria']) or 'none'}. "
                    "Unknown criteria count as 0. This counts published "
                    "entry criteria only; it is not an admission "
                    "outcome prediction.")
        return text, {"matchScore": result}
    return (f"{_name(rec)} in {rec.get('city')}, {rec.get('country')} "
            f"is a verified programme checked "
            f"{rec.get('last_verified_on')}. Ask about tuition, total "
            "cost, IELTS, deadline, living proof, backlogs, duration, "
            "deposit or how to apply.", None)


def _personal_notes(rec: Dict[str, Any], topics: List[str],
                    profile: Dict[str, Any]) -> List[str]:
    notes: List[str] = []
    if profile.get("ielts") is not None \
            and rec.get("ielts_overall") is not None \
            and any(t in topics for t in ("english", "eligibility",
                                          "general", "match_score")):
        floor = float(rec["ielts_overall"])
        notes.append(
            f"Your IELTS {profile['ielts']:g} "
            f"{'meets' if profile['ielts'] >= floor else 'is below'} "
            f"the published {floor:g} requirement.")
    if profile.get("budget_amount") is not None \
            and profile.get("budget_currency") \
            and any(t in topics for t in ("tuition", "total_cost",
                                          "general")):
        breakup = cost_breakup(rec, profile["budget_currency"])
        basis = profile.get("budget_basis") or "yearly"
        subtotal = breakup["knownTotal"] if basis == "total" \
            else breakup["knownPerYear"]
        period = "for the whole programme" if basis == "total" \
            else "per year"
        if subtotal is None:
            notes.append("Your budget cannot be checked yet because "
                         "the verified cost is incomplete.")
        else:
            converted = convert(subtotal["amount"],
                                subtotal["currency"],
                                profile["budget_currency"])
            if converted is None:
                notes.append(
                    f"Your budget is in {profile['budget_currency']}, "
                    f"which has no UniQ planning rate yet; verified "
                    f"known cost is {subtotal['currency']} "
                    f"{subtotal['amount']:,.0f} {period}.")
            else:
                verdict = ("covers" if profile["budget_amount"] >= converted
                           else "is below")
                notes.append(
                    f"Your budget of {profile['budget_currency']} "
                    f"{profile['budget_amount']:,.0f} {period} "
                    f"{verdict} the known verified cost of about "
                    f"{profile['budget_currency']} {converted:,.0f} "
                    f"{period} at planning rates checked 24-25 Dec "
                    "2026 (estimate; unknown insurance, "
                    "visa/application and flight excluded).")
    if profile.get("target_course"):
        kind, field, _ = v.course_match(rec, profile["target_course"])
        notes.append(
            f"Against your target ({profile['target_course']}): this "
            f"programme is {field}, an {kind} course match.")
    if profile.get("backlogs"):
        notes.append(
            f"You reported {profile['backlogs']} backlog(s); confirm "
            "the backlog limit on the official page before applying.")
    return notes


# ---------------------------------------------------------------------------
# Optional AI rewrite: rephrase grounded facts only, strict validator
# ---------------------------------------------------------------------------

_NUMBER_RE = re.compile(r"\d+(?:[.,]\d+)?")
_CURRENCY_RE = re.compile(r"\b(EUR|GBP|CAD|AUD|USD|INR|Rs)\b")
_URL_RE = re.compile(r"https?://[^\s)]+")
_WEAKENING = ("recommended", "usually", "around", "approximately",
              "about", "might", "maybe", "probably", "likely")


def validate_rewrite(original: str, rewrite: Any) -> bool:
    """Accept only if every number/currency/URL is preserved exactly,
    nothing new is invented, and no guarantee/modal-weakening language
    appears that was not in the grounded text."""
    if not isinstance(rewrite, str) or not rewrite.strip():
        return False
    if len(rewrite) > max(2000, len(original) * 2):
        return False
    if sorted(_NUMBER_RE.findall(rewrite)) != \
            sorted(_NUMBER_RE.findall(original)):
        return False
    if sorted(_CURRENCY_RE.findall(rewrite)) != \
            sorted(_CURRENCY_RE.findall(original)):
        return False
    if set(_URL_RE.findall(rewrite)) - set(_URL_RE.findall(original)):
        return False
    lowered, original_lowered = rewrite.lower(), original.lower()
    if any(word in lowered for word in _REFUSE):
        return False
    if any(word in lowered and word not in original_lowered
           for word in _WEAKENING):
        return False
    return True


def _provider_rewrite(text: str, lang: str) -> Optional[str]:
    """Reuse the existing SOP provider infra (server env keys only).
    Sends grounded public fact text only — never profile values."""
    from ..modules.sop.config.settings import get_settings
    providers = get_settings().llm_providers
    if not providers:
        return None
    provider = providers[0]
    from openai import OpenAI
    client = OpenAI(api_key=provider.api_key, base_url=provider.base_url,
                    timeout=8.0, max_retries=0)
    language = {"hi": "Hindi", "es": "Spanish", "fr": "French",
                "de": "German"}.get(lang, "English")
    response = client.chat.completions.create(
        model=provider.model, temperature=0, max_tokens=350,
        messages=[
            {"role": "system", "content": (
                "Rephrase the grounded university facts in clear "
                f"{language}. Keep every number, currency, name and "
                "date exactly. Add no new facts, no advice, no "
                "guarantee or outcome language. If a detail is "
                "unknown, keep it unknown.")},
            {"role": "user", "content": text},
        ])
    return response.choices[0].message.content


def _maybe_rewrite(text: str, lang: str,
                   rewrite_fn: Optional[Callable] = None,
                   ) -> Tuple[str, str]:
    mode_env = os.getenv("CHATBOT_AI_REWRITE_ENABLED", "auto") \
        .strip().lower()
    if rewrite_fn is None and mode_env in ("false", "0", "no", "off"):
        return text, "deterministic"
    try:
        rewrite = (rewrite_fn(text, lang) if rewrite_fn is not None
                   else _provider_rewrite(text, lang))
    except Exception:
        return text, "deterministic-fallback"
    if rewrite is None:
        return text, "deterministic"
    if validate_rewrite(text, rewrite):
        return rewrite.strip(), "ai-rewrite"
    return text, "deterministic-fallback"


def _freshness(citations: List[Dict[str, Any]],
               today: Optional[date] = None) -> Tuple[Optional[int], str]:
    today = today or date.today()
    ages = []
    for citation in citations:
        try:
            checked = date.fromisoformat(
                str(citation.get("checked_on"))[:10])
            ages.append((today - checked).days)
        except (ValueError, TypeError):
            continue
    if not ages:
        return None, "unknown"
    age = max(ages)
    return age, "fresh" if age <= 180 else "stale-recheck-due"


def _suggested(topics: List[str]) -> List[str]:
    base = {
        "tuition": "What is the total cost including living proof?",
        "total_cost": "Is my IELTS enough for this programme?",
        "english": "When does the application window close?",
        "deadline": "Which eligibility criteria do I meet or miss?",
        "eligibility": "What is the total cost including living proof?",
        "living": "How much deposit is required?",
        "route": "What is the match score for my profile?",
        "general": "Can I afford this with my budget?",
    }
    return [text for topic, text in base.items()
            if topic not in topics][:3]


def _base_response(lang: str, topics: List[str]) -> Dict[str, Any]:
    return {
        "citations": [], "known": False, "lang": lang,
        "topic": topics[0], "topics": topics, "mode": "deterministic",
        "confidence": "low", "freshness": "unknown",
        "source_age_days": None, "suggested_questions": _suggested(topics),
        "disclaimer": DISCLAIMER, "programmeIds": [],
        "profileFieldsUsed": [], "costBreakup": None, "matchScore": None,
        "pilot": {"enabled": True, "label": "Closed pilot",
                  "notice": PILOT_NOTICE},
    }


def answer_chat(records: List[Dict[str, Any]], question: Any,
                profile_raw: Any = None,
                programme_id: Optional[str] = None,
                today: Optional[date] = None,
                rewrite_fn: Optional[Callable] = None) -> Dict[str, Any]:
    """Grounded pilot answer. Raises ValueError only for an empty or
    over-length question (routes map that to 422)."""
    q = str(question or "").strip()
    if not q:
        raise ValueError("question must not be empty")
    if len(q) > MAX_QUESTION_CHARS:
        raise ValueError(
            f"question must be at most {MAX_QUESTION_CHARS} characters")
    profile = normalise_profile(profile_raw)
    lang = detect_lang(q)
    topics = detect_topics(q)
    response = _base_response(lang, topics)
    response["profileFieldsUsed"] = profile_fields_used(profile)
    lowered = q.lower()

    if any(pattern in lowered for pattern in _INJECTION):
        response["answer"] = (
            "I can only help with verified university information. "
            "Ask me about fees, eligibility, deadlines or English "
            "requirements for a programme.")
        response["refusal"] = "prompt-injection"
        return response
    if any(pattern in lowered for pattern in _SOP_WRITE):
        response["answer"] = (
            "I do not write SOPs in chat. Use the UniQ SOP interview "
            "so the draft stays in your own words and facts; I can "
            "answer verified questions about the programme meanwhile.")
        response["refusal"] = "sop-writing"
        return response
    if any(pattern in lowered for pattern in _REFUSE):
        response["answer"] = (
            "UniQ does not give admission or visa outcomes, salary or "
            "placement promises. I can show verified entry rules, "
            "costs and your eligibility Match score instead — that "
            "counts published criteria your profile meets, and the "
            "university still decides.")
        response["refusal"] = "guarantee-or-outcome"
        return response

    hits: List[Dict[str, Any]] = []
    if programme_id:
        scoped = next((r for r in records
                       if r.get("programme_id") == programme_id), None)
        if scoped is None:
            response["answer"] = (
                "I do not have a verified record with that programme "
                "id, so I will not guess. Search the university in "
                "UniQ first, then ask about the programme you found.")
            return response
        if scoped.get("status") != "verified":
            response["answer"] = (
                f"{_name(scoped)} is {scoped.get('status')} in UniQ "
                "and is not answered from as verified. Use the "
                "official programme page linked in the citation.")
            response["citations"] = [{
                "url": scoped.get("official_programme_url"),
                "checked_on": scoped.get("last_verified_on"),
                "field_group": "official-programme"}]
            response["programmeIds"] = [programme_id]
            return response
        hits = [scoped]
    else:
        compare = any(word in lowered for word in
                      ("compare", "versus", " vs ", "cheaper", "better"))
        hits = retrieve(records, q, profile, limit=2 if compare else 2)
    if not hits:
        response["answer"] = (
            "I do not have a verified record matching that yet, so I "
            "will not guess. Search the university in UniQ, or ask "
            "about a programme in the verified list, and check the "
            "official university page.")
        return response

    sections: List[str] = []
    citations: List[Dict[str, Any]] = []
    known = False
    for topic in topics:
        for rec in hits:
            fact, extra = _facts(rec, topic, profile, today)
            citations.extend(_citations(rec, topic))
            if extra:
                if extra.get("costBreakup") and \
                        response["costBreakup"] is None:
                    response["costBreakup"] = extra["costBreakup"]
                if extra.get("matchScore"):
                    response["matchScore"] = extra["matchScore"]
            if fact:
                sections.append(fact)
                known = True
            else:
                sections.append(
                    f"{_name(rec)}: that detail is unknown in the "
                    "verified record, so UniQ will not invent it. "
                    "Check the official page in the citations.")
    fact_text = " ".join(sections)
    rewritten, mode = _maybe_rewrite(fact_text, lang, rewrite_fn)
    personal = []
    for rec in hits[:1]:
        personal = _personal_notes(rec, topics, profile)
    answer = rewritten + ((" " + " ".join(personal)) if personal else "")

    seen, unique_citations = set(), []
    for citation in citations:
        if citation["url"] and citation["url"] not in seen:
            seen.add(citation["url"])
            unique_citations.append(citation)
    age, freshness = _freshness(unique_citations, today)
    response.update({
        "answer": answer, "citations": unique_citations, "known": known,
        "mode": mode, "source_age_days": age, "freshness": freshness,
        "confidence": ("high" if known and freshness == "fresh"
                       else "medium" if known else "low"),
        "programmeIds": [rec.get("programme_id") for rec in hits],
    })
    return response
