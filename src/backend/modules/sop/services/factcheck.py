"""
Fact Checking (Phase 14).

Cross-checks the draft against the student's own supplied facts and the
university target. Deterministic; flags rather than silently fixes:

  - contradiction : a number/year in the draft conflicts with profile sources
  - unverifiable  : a proper-noun-ish token or year appears in the draft but
                    nowhere in the profile or target (possible invention)
  - name_error    : the university name is missing from the draft

The report is advisory: it never blocks output, but issues surface to the
student and drive the final quality gate.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field as dc_field
from typing import List, Optional, Set

from ..domain.models import StudentAnswers, UniversityTarget

_YEAR_RE = re.compile(r"\b(?:19|20)\d{2}\b")
_NUMBER_RE = re.compile(r"\b\d+(?:\.\d+)?\b")
_SENTENCE_STARTERS = {
    "however", "therefore", "during", "after", "before", "while", "when",
    "this", "that", "these", "those", "my", "the", "it", "in", "at", "as",
    "beyond", "through", "throughout", "today", "now", "i", "but", "and",
    "also", "additionally", "furthermore", "moreover", "besides", "then",
    "first", "second", "finally", "overall", "ultimately", "currently",
}

# Generic field-of-study / boilerplate phrases: never verifiable entities.
_GENERIC_PHRASES = {
    "artificial intelligence", "machine learning", "deep learning",
    "data science", "data analytics", "computer science", "software engineering",
    "software development", "web development", "natural language processing",
    "computer vision", "information technology", "data structures",
    "problem solving", "critical thinking", "statement of purpose",
    "real world", "cutting edge", "state of the art",
}


@dataclass
class FactIssue:
    type: str          # contradiction | unverifiable | name_error
    claim: str
    detail: str

    def to_dict(self) -> dict:
        return {"type": self.type, "claim": self.claim, "detail": self.detail}


@dataclass
class FactCheckReport:
    issues: List[FactIssue] = dc_field(default_factory=list)

    @property
    def passed(self) -> bool:
        # Only hard contradictions fail the gate; unverifiable tokens warn.
        return not any(i.type == "contradiction" for i in self.issues)

    def to_dict(self) -> dict:
        return {"issues": [i.to_dict() for i in self.issues], "passed": self.passed}


def _profile_text(answers: StudentAnswers) -> str:
    return " ".join(v for v in answers.to_dict().values() if v).lower()




def check_facts(
    sop_text: str,
    answers: StudentAnswers,
    target: UniversityTarget,
    verified_entities: Optional[Set[str]] = None,
) -> FactCheckReport:
    """
    `verified_entities` carries proper-noun phrases observed on fetched
    official pages during research (see research.extract_verified_entities).
    An entity found there is an externally verifiable fact, NOT a possible
    invention -- "not in the student's profile" no longer implies false.
    """
    report = FactCheckReport()
    low = sop_text.lower()
    profile_low = _profile_text(answers)

    # -- University name fidelity -----------------------------------------
    tokens = [
        t for t in re.findall(r"[a-z]{4,}", target.university_name.lower())
        if t not in {"university", "college", "institute", "school", "science"}
    ]
    if tokens and not any(t in low for t in tokens):
        report.issues.append(FactIssue(
            "name_error", target.university_name,
            "The university name does not appear in the SOP as expected.",
        ))

    # -- Years: draft years must exist in the profile -----------------------
    source_years = set(_YEAR_RE.findall(profile_low))
    for year in sorted(set(_YEAR_RE.findall(low)) - source_years):
        report.issues.append(FactIssue(
            "unverifiable", year,
            f"Year {year} not present in the student profile.",
        ))

    # -- Grade contradictions against the education record ------------------
    # Only numbers in an explicit grade context count. Any decimal <=10 used
    # to be treated as a CGPA, so "Python 3.11", "TensorFlow 2.15" and
    # "version 1.2" all read as grade contradictions; 8.70 vs 8.7 also
    # false-flagged on string comparison.
    edu_low = (answers.current_education or "").lower()

    def _grade_values(text: str):
        vals = []
        for m in re.finditer(
            r"(?:cgpa|gpa|grade\s*point\s*average|cumulative\s*gpa)"
            r"[^0-9]{0,12}(\d+(?:\.\d+)?)", text):
            vals.append(m.group(1))
        for m in re.finditer(r"(\d+(?:\.\d+)?)\s*/\s*(?:10|4(?:\.0)?)\b", text):
            vals.append(m.group(1))
        return vals

    edu_grades = {round(float(v), 4) for v in _grade_values(edu_low)}
    # A bare number in the education string still counts as the record when
    # it is the only decimal there (e.g. "B.Tech, VIT, 8.9").
    if not edu_grades:
        edu_grades = {round(float(n), 4) for n in _NUMBER_RE.findall(edu_low)
                      if "." in n and 0.0 < float(n) <= 10.0}
    for raw in _grade_values(low):
        value = round(float(raw), 4)
        if value > 10.0:
            report.issues.append(FactIssue(
                "contradiction", raw,
                f"SOP states grade/CGPA {raw}, which is above the 10-point scale.",
            ))
            break
        # 4.0-scale GPA alongside a 10-point record is a conversion, not a
        # contradiction, when the draft names the scale.
        if edu_grades and value not in edu_grades and value <= 4.0 \
                and re.search(r"4\.0\s*scale|scale\s*of\s*4", low):
            continue
        if edu_grades and value not in edu_grades:
            report.issues.append(FactIssue(
                "contradiction", raw,
                f"SOP states grade/CGPA {raw}; education record says "
                f"{'/'.join(str(g) for g in sorted(edu_grades))}.",
            ))
            break

    # -- Percentage claims not in the profile -------------------------------
    profile_percents = {round(float(m), 4) for m in
                        re.findall(r"(\d+(?:\.\d+)?)\s*(?:%|percent)", profile_low)}
    for raw in re.findall(r"(\d+(?:\.\d+)?)\s*(?:%|percent)", low):
        if round(float(raw), 4) not in profile_percents:
            # Only flag grade-like percents (scored/overall/marks context),
            # not project metrics like "reduced latency by 35 percent".
            ctx = low[max(0, low.find(raw) - 40):low.find(raw) + 40]
            if re.search(r"scor|overall|marks|grade|aggregate|percentage", ctx):
                report.issues.append(FactIssue(
                    "unverifiable", f"{raw}%",
                    f"Percentage {raw}% not present in the student profile.",
                ))
            break

    # -- Degree contradictions ------------------------------------------------
    _DEGREES = ["b.tech", "btech", "m.tech", "mtech", "bca", "mca", "b.sc",
                "bsc", "m.sc", "msc", "mba", "b.e", "b.com", "bcom", "bba",
                "phd", "ph.d"]
    edu_degrees = {d for d in _DEGREES
                   if re.search(r"\b" + re.escape(d) + r"\b", edu_low)}
    if edu_degrees:
        for d in _DEGREES:
            if d not in edu_degrees and re.search(
                    r"\b(?:completed|pursuing|did|my|degree in|graduated with)"
                    r"[^.]{0,20}\b" + re.escape(d) + r"\b", low):
                report.issues.append(FactIssue(
                    "contradiction", d.upper(),
                    f"SOP claims a {d.upper()} degree; education record says "
                    f"{'/'.join(sorted(x.upper() for x in edu_degrees))}.",
                ))
                break

    # -- Unverifiable proper-noun-ish entities -------------------------------
    # Only tokens preceded mid-sentence by a lowercase word/comma are scanned;
    # sentence-initial and title words ("What", "Looking", "Statement") are
    # not entities. ponytail: prefix heuristic, a real NER if precision matters.
    allowed = _allowed_tokens(answers, target)
    verified_low = {e.strip().lower() for e in (verified_entities or set())}
    seen_claims = set()
    for match in re.findall(
        r"(?<=[a-z,;] )\b([A-Z][a-z]{3,}(?:\s+[A-Z][A-Za-z]+){0,2})\b",
        sop_text,
    ):
        token = match.strip()
        low_token = token.lower()
        if low_token in seen_claims or low_token in _GENERIC_PHRASES:
            continue
        if low_token in {"bachelor", "master", "technology", "engineering",
                         "bachelor of technology", "master of science"}:
            continue
        # Externally verified (seen on an official page) -> fine, not an invention.
        if low_token in verified_low:
            continue
        # Skip if every word is known from the profile/target (e.g. the
        # university's own name, "Karlsruhe Institute", the student's city).
        if all(w in allowed for w in low_token.split()):
            continue
        if token.split()[0].lower() in _SENTENCE_STARTERS:
            continue
        seen_claims.add(low_token)
        report.issues.append(FactIssue(
            "unverifiable", token,
            f"'{token}' not found in the student profile or verified external "
            f"sources; treat as unsupported.",
        ))

    # Deduplicate by (type, claim), cap volume.
    unique: List[FactIssue] = []
    seen_keys = set()
    for issue in report.issues:
        key = (issue.type, issue.claim.lower())
        if key in seen_keys:
            continue
        seen_keys.add(key)
        unique.append(issue)
    # Contradictions first: the cap must never delete the one issue type
    # that fails the gate (passed=True with a hidden contradiction).
    unique.sort(key=lambda i: 0 if i.type == "contradiction" else 1)
    report.issues = unique[:15]
    return report

_LABEL_FRAGMENT_RE = re.compile(
    r"^[A-Z][A-Za-z ]{2,40}:\s*.{0,80}$")
_INVENTED_UNI_RE = re.compile(
    r"\b(?:University|College|Institute) of [A-Z][A-Za-z]+"
    r"(?:\s+[A-Z][A-Za-z]+){0,2}\b")


def clean_fragment_paragraphs(sop_text: str) -> str:
    """Full prose paragraphs only.

    Label fragments ("Academic record: CGPA 8.") are dropped; short
    fragments are merged into the neighbouring paragraph so the draft
    reads as connected prose, never as raw answer fields.
    """
    paras = [p.strip() for p in (sop_text or "").split("\n\n") if p.strip()]
    kept: List[str] = []
    for para in paras:
        if len(para.split()) < 15 and _LABEL_FRAGMENT_RE.match(para):
            continue
        kept.append(para)
    merged: List[str] = []
    for para in kept:
        if merged and len(para.split()) < 25:
            merged[-1] = merged[-1].rstrip() + " " + para
        elif merged and len(merged[-1].split()) < 25:
            merged[-1] = merged[-1].rstrip() + " " + para
        else:
            merged.append(para)
    # Connected-paragraph cap: expansion used to ship 10-13 short
    # paragraphs (thin/empty profiles), which reads as fragments even
    # when each paragraph clears 25 words. Merge the shortest adjacent
    # pair until at most 7 paragraphs remain; opening and closing stay
    # distinct unless they are the shortest pair available.
    while len(merged) > 7:
        pair = min(
            range(len(merged) - 1),
            key=lambda i: len(merged[i].split()) + len(merged[i + 1].split()),
        )
        merged[pair:pair + 2] = [
            merged[pair].rstrip() + " " + merged[pair + 1].lstrip()]
    # Placeholders carry no internal period (generator), so "]." is
    # the single sentence terminator and must stay.
    return "\n\n".join(merged)


def strip_unsupported_entities(
    sop_text: str,
    answers: StudentAnswers,
    target: UniversityTarget,
    verified_entities: Optional[Set[str]] = None,
) -> tuple:
    """Deterministically remove sentences naming invented entities.

    An invented university ("University of Waterloo" when the target is
    elsewhere) or any unverifiable proper-noun claim from check_facts is
    stripped sentence by sentence -- repaired, not merely warned about.
    Returns (clean_text, removed_claims).
    """
    from ..utils.text import split_sentences

    report = check_facts(sop_text, answers, target,
                         verified_entities=verified_entities)
    claims = [i.claim for i in report.issues
              if i.type == "unverifiable"
              and not _YEAR_RE.fullmatch(i.claim)
              and not i.claim.endswith("%")]
    target_low = target.university_name.lower()
    invented = [m.group(0) for m in _INVENTED_UNI_RE.finditer(sop_text)
                if m.group(0).lower() not in target_low
                and target_low not in m.group(0).lower()]
    _never_strip = {"purpose", "statement", "university", "programme",
                    "program", "master", "bachelor", "science",
                    "engineering", "technology", "computer"}
    needles = sorted({c.lower() for c in claims + invented
                      if c.strip() and c.lower() not in _never_strip
                      and c.lower() not in _GENERIC_PHRASES})
    if not needles:
        return sop_text, []
    removed: List[str] = []
    out_paras: List[str] = []
    for para in [p.strip() for p in sop_text.split("\n\n") if p.strip()]:
        kept = []
        for sentence in split_sentences(para) or [para]:
            hit = [n for n in needles if n in sentence.lower()]
            if hit:
                removed.extend(hit)
            else:
                kept.append(sentence)
        if kept:
            out_paras.append(" ".join(kept))
    return "\n\n".join(out_paras), sorted(set(removed))


def _allowed_tokens(answers: StudentAnswers, target: UniversityTarget) -> Set[str]:
    """Lowercased vocabulary built from everything the student/target gave."""
    words: Set[str] = set()
    values = list(answers.to_dict().values()) + [
        target.university_name, target.course_name, target.country or "",
    ]
    for value in values:
        if value:
            words.update(re.findall(r"[a-z0-9+#.\-]+", value.lower()))
    return words
