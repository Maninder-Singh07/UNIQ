"""Eligibility Match score: deterministic, server-side only (phase 3).

The score counts how many *published, verified* entry criteria a
student profile meets. It is never an admission probability, chance
or guarantee: universities also judge competition for places, SOP,
references, interviews and discretionary review. The label is exactly
"Match score" and the disclaimer travels with every response.

Rules enforced in code (SPEC.md section 3, prototype ported):
- Fixed weights summing to 100; callers cannot re-weight, and extra
  criteria (acceptance rate, salary, ranking, chance) are rejected.
- Unknown criteria earn 0, are listed by name, lower the confidence
  figure and widen the shown range. Never silently counted as met.
- Partial credit only where deterministic: budget ratio, reported
  credits ratio. No partial credit for grade or English.
- A hard fail (structured deadline already closed, grade below a
  published "not considered" minimum, explicitly ineligible
  background) suppresses the headline percentage entirely.
- Suspended/stale/retired/discovery-only records get no score.
- Derivation reuses verified.py gates (grade, English equivalents,
  credit buckets, programme costs) so the score can never disagree
  with the ranking card about the underlying rule.
"""
from __future__ import annotations

import math
import re
from datetime import date
from typing import Any, Dict, List, Optional

from . import verified as v
from .cost_breakup import convert, cost_breakup

WEIGHTS: Dict[str, int] = {
    "grade": 25,
    "background_credits": 25,
    "english": 20,
    "budget": 15,
    "deadline": 10,
    "documents": 5,
}
assert sum(WEIGHTS.values()) == 100

STATES = {"met", "missing", "unknown"}
SCOREABLE_STATUSES = {"verified"}
LABEL = "Match score"
DISCLAIMER = (
    "Match score counts published entry criteria your profile meets. "
    "It is not your chance of admission and not a guarantee. Meeting "
    "every criterion makes you eligible to apply; the university still "
    "decides, and places may be competitive."
)


class MatchScoreError(ValueError):
    pass


def _check_criterion(key: str, c: Any) -> Dict[str, Any]:
    if not isinstance(c, dict):
        raise MatchScoreError(f"criterion {key!r} must be a dict")
    state = c.get("state")
    if state not in STATES:
        raise MatchScoreError(
            f"criterion {key!r} state must be one of {sorted(STATES)}")
    frac = c.get("fraction", 1.0 if state == "met" else 0.0)
    if isinstance(frac, bool) or not isinstance(frac, (int, float)) \
            or not math.isfinite(frac) or not 0.0 <= frac <= 1.0:
        raise MatchScoreError(f"criterion {key!r} fraction must be 0..1")
    if state == "met" and frac != 1.0:
        raise MatchScoreError(f"criterion {key!r}: met means fraction 1.0")
    if state == "unknown" and frac != 0.0:
        raise MatchScoreError(
            f"criterion {key!r}: unknown earns 0, never partial credit")
    hard_fail = bool(c.get("hard_fail", False))
    if hard_fail and state != "missing":
        raise MatchScoreError(
            f"criterion {key!r}: hard_fail requires state 'missing'")
    return {
        "key": key, "weight": WEIGHTS[key], "state": state,
        "fraction": float(frac), "hard_fail": hard_fail,
        "earned": round(WEIGHTS[key] * float(frac), 1),
        "detail": str(c.get("detail") or ""),
        "source_url": c.get("source_url"),
        "checked_on": c.get("checked_on"),
    }


def compute_match_score(criteria: Dict[str, Any],
                        record_status: str = "verified") -> Dict[str, Any]:
    """Score criteria {key: {state, fraction?, hard_fail?, detail,
    source_url, checked_on}}. Missing key = unknown. Extra keys are
    rejected so no acceptance/salary/ranking signal can leak in."""
    if not isinstance(criteria, dict):
        raise MatchScoreError("criteria must be a dict")
    extra = set(criteria) - set(WEIGHTS)
    if extra:
        raise MatchScoreError(
            f"unknown criteria {sorted(extra)}: only the six published "
            "criteria may be scored")
    if record_status not in SCOREABLE_STATUSES:
        return {
            "label": LABEL, "disclaimer": DISCLAIMER,
            "status": "not_scoreable", "match_score": None,
            "display": None,
            "reason": (f"Record status is {record_status!r}; only "
                       "verified programmes get a match score. "
                       "Discovery-only, suspended, stale and retired "
                       "records show official information only, with "
                       "no percentage."),
            "breakdown": [], "confidence_percent": None,
            "score_range": None, "hard_fails": [],
            "unknown_criteria": [], "missing_criteria": [],
        }
    breakdown = [
        _check_criterion(key, criteria.get(key)
                         or {"state": "unknown", "detail": "Not checked yet."})
        for key in WEIGHTS
    ]
    earned = round(sum(b["earned"] for b in breakdown), 1)
    unknown_weight = sum(b["weight"] for b in breakdown
                         if b["state"] == "unknown")
    confidence = 100 - unknown_weight
    hard_fails = [b["key"] for b in breakdown if b["hard_fail"]]
    base = {
        "label": LABEL, "disclaimer": DISCLAIMER, "breakdown": breakdown,
        "confidence_percent": confidence, "hard_fails": hard_fails,
        "earned_points": earned,
        "unknown_criteria": [b["key"] for b in breakdown
                             if b["state"] == "unknown"],
        "missing_criteria": [b["key"] for b in breakdown
                             if b["state"] == "missing"],
        "weights": dict(WEIGHTS),
    }
    if hard_fails:
        return {
            **base, "status": "hard_fail", "match_score": None,
            "display": None, "score_range": None,
            "reason": ("Not eligible on a published rule "
                       f"({', '.join(hard_fails)}), so no headline "
                       "percentage is shown. The breakdown still shows "
                       "every criterion so you can plan the next step."),
        }
    score = int(round(earned))
    return {
        **base, "status": "scored", "match_score": score,
        "display": f"{LABEL}: {score}%",
        "confidence_note": (
            f"Based on {confidence}% of criteria checked; "
            f"{unknown_weight}% is unknown and counted as 0, not as met."
            if unknown_weight else
            "All six criteria checked against published rules."),
        "score_range": [score, int(round(earned + unknown_weight))],
        "reason": None,
    }


# ---------------------------------------------------------------------------
# Criterion derivation from a verified record + normalised profile
# ---------------------------------------------------------------------------

_BANNED_DETAIL = re.compile(
    r"\b(chances?|probability|guarantee[ds]?|salary|placement)\b", re.I)


def _clean(text: Any) -> str:
    """Record text is data, not copy: banned outcome words never sit
    beside the score, even inside a quoted rule."""
    return _BANNED_DETAIL.sub("[outcome]", str(text or "")).strip()


def _source(rec: Dict[str, Any], *keywords: str) -> Dict[str, Any]:
    for source in rec.get("sources") or []:
        group = str(source.get("field_group") or "").lower()
        if any(k in group for k in keywords) and source.get("url"):
            return {"source_url": source["url"],
                    "checked_on": source.get("checked_on")}
    return {"source_url": rec.get("official_programme_url"),
            "checked_on": rec.get("last_verified_on")}


def _crit(state: str, detail: str, rec: Dict[str, Any],
          keywords: Any, fraction: Optional[float] = None,
          hard_fail: bool = False) -> Dict[str, Any]:
    out: Dict[str, Any] = {"state": state, "detail": _clean(detail),
                           "hard_fail": hard_fail,
                           **_source(rec, *keywords)}
    if fraction is not None:
        out["fraction"] = fraction
    return out


_HARD_GRADE_PHRASES = ("not considered", "will not be considered",
                       "applications below", "ineligible",
                       "not admitted")


def _grade_criterion(rec, profile):
    percent = profile.get("grade_percent") or 0.0
    rule = rec.get("grade_rule") or {}
    conditions: List[str] = []
    undetermined: List[str] = []
    v._grade_gate(rec, percent, conditions, undetermined)
    system = rule.get("system")
    value = rule.get("value")
    rule_text = f"{system} {value}".strip() if value else str(system or "")
    if percent <= 0:
        return _crit("unknown",
                     f"Published grade rule: {rule_text or 'not stated'}. "
                     "Add your grade to the profile to check it.",
                     rec, ("grade", "entry"))
    if undetermined:
        return _crit("unknown",
                     f"Grade rule ({rule_text}) cannot be checked "
                     "against your profile from the published wording; "
                     "confirm the equivalent on the official page. "
                     "Unknown is counted as 0, not as met.",
                     rec, ("grade", "entry"))
    if conditions:
        hard_text = " ".join(str(rule.get(k) or "") for k in
                             ("value", "note")).lower() + " " + str(
                                 rec.get("india_percent_rule") or "").lower()
        hard = any(p in hard_text for p in _HARD_GRADE_PHRASES)
        return _crit("missing", conditions[0], rec, ("grade", "entry"),
                     hard_fail=hard)
    return _crit("met",
                 f"Your grade ({percent:g}%) clears the published rule "
                 f"({rule_text}) on UniQ's checked conversion; the "
                 "university's own conversion decides.",
                 rec, ("grade", "entry"))


_COMPUTING_BG = ("computer science", "computing", "software",
                 "information technology", "data science", "bca",
                 "bachelor of computer", "computer engineering",
                 "artificial intelligence", "cybersecurity",
                 "information systems")
_NON_COMPUTING_BG = ("mechanical", "civil", "electrical", "commerce",
                     "arts", "humanities", "biology", "chemistry",
                     "physics", "mathematics", "business", "economics",
                     "psychology", "law", "medicine", "nursing")


def _background_criterion(rec, profile):
    background_rule = str(rec.get("background_required") or "").strip()
    rule_low = background_rule.lower()
    student_bg = str(profile.get("background") or "").strip()
    bg_low = student_bg.lower()
    keywords = ("credits", "entry", "programme")

    # Explicit ineligibility, narrowly matched (hard fail needs the
    # published wording plus the student's own stated background).
    if "bca explicitly not admitted" in rule_low and (
            "bca" in bg_low or "bachelor of computer" in bg_low):
        return _crit("missing",
                     "Published rule states BCA is explicitly not "
                     "admitted for this programme, and your profile "
                     "background is BCA. No percentage is shown.",
                     rec, keywords, hard_fail=True)
    if "excluding core computer science" in rule_low and any(
            token in bg_low for token in _COMPUTING_BG):
        return _crit("missing",
                     "This conversion programme excludes core computer "
                     "science graduates, and your profile background is "
                     "computing. No percentage is shown.",
                     rec, keywords, hard_fail=True)

    credit_rules = [r for r in rec.get("subject_credit_rules") or []
                    if isinstance(r, dict)]
    credits = profile.get("subject_credits") or {}
    if credit_rules:
        fractions: List[float] = []
        unknown_parts: List[str] = []
        below_parts: List[str] = []
        for rule in credit_rules:
            area = str(rule.get("area") or "")
            need = rule.get("ects_or_credits")
            bucket = v._credit_bucket(area)
            if bucket and v._is_number(need) and bucket in credits:
                fractions.append(min(1.0, credits[bucket] / float(need)))
                if credits[bucket] < float(need):
                    below_parts.append(
                        f"{area} needs {float(need):g} credits; you "
                        f"reported {credits[bucket]:g}")
            else:
                unknown_parts.append(
                    f"{area}" + (f" {float(need):g} credits"
                                 if v._is_number(need) else ""))
        if below_parts and not unknown_parts:
            return _crit("missing",
                         "Subject credits below the published minimum: "
                         + "; ".join(below_parts) + ".",
                         rec, keywords,
                         fraction=round(sum(fractions) / len(fractions), 4))
        if below_parts:
            return _crit("missing",
                         "Subject credits below the published minimum: "
                         + "; ".join(below_parts)
                         + ". Other credit rules still need a transcript "
                           "check: " + "; ".join(unknown_parts) + ".",
                         rec, keywords, fraction=0.0)
        if unknown_parts:
            return _crit("unknown",
                         "Transcript credit check still needed: "
                         + "; ".join(unknown_parts)
                         + ". Add reported credits by area or confirm "
                           "against your transcript; unknown counts as 0.",
                         rec, keywords)
        return _crit("met",
                     "Reported credits meet every published subject-"
                     "credit rule (self-reported; the university "
                     "assesses the transcript).", rec, keywords)

    state: Optional[Dict[str, Any]] = None
    if rule_low == "any":
        state = _crit("met", "Published background rule accepts any "
                             "subject background.", rec, keywords)
    elif rule_low.startswith(("computing", "related", "numerate")):
        if any(token in bg_low for token in _COMPUTING_BG):
            state = _crit("met",
                          f"Published background rule is {background_rule}; "
                          f"your stated background ({student_bg}) fits it "
                          "(self-reported; transcript decides).",
                          rec, keywords)
        elif bg_low and any(token in bg_low for token in _NON_COMPUTING_BG):
            state = _crit("missing",
                          f"Published background rule is {background_rule}; "
                          f"your stated background ({student_bg}) does not "
                          "clearly fit it. The university decides on the "
                          "transcript.", rec, keywords)
        else:
            state = _crit("unknown",
                          f"Published background rule is {background_rule}. "
                          "Add your degree background to the profile to "
                          "check it; unknown counts as 0.", rec, keywords)
    elif rule_low.startswith("unknown") or not background_rule:
        state = _crit("unknown",
                      "Background requirement is not published clearly "
                      "on the official pages checked; confirm before "
                      "applying.", rec, keywords)
    else:
        state = _crit("unknown",
                      "Background rule needs a transcript check: "
                      + background_rule[:220]
                      + ". UniQ cannot clear it from the profile alone.",
                      rec, keywords)

    # Backlogs: unknown rule + reported backlogs downgrades met to
    # unknown (never met, never missing without a published rule).
    backlogs = profile.get("backlogs") or 0
    if backlogs and state["state"] == "met":
        rule = str(rec.get("backlog_rule") or "unknown").strip().lower()
        if rule in ("unknown", "", "none", "not published"):
            return _crit("unknown",
                         f"You reported {backlogs} backlog(s) and this "
                         "programme publishes no backlog rule on the "
                         "pages checked, so background cannot be counted "
                         "as met until you confirm the limit.",
                         rec, keywords)
        return _crit("unknown",
                     f"You reported {backlogs} backlog(s); a published "
                     "backlog rule exists for this programme, so confirm "
                     "how it applies to your transcript on the official "
                     "page.", rec, keywords)
    return state


def _english_criterion(rec, profile):
    keywords = ("english", "entry")
    floor = rec.get("ielts_overall")
    sub_min = rec.get("ielts_subscore_min")
    if floor is None:
        cefr = rec.get("english_cefr")
        detail = ("IELTS floor not published on the official pages "
                  "checked"
                  + (f"; English level stated as {cefr} (CEFR). UniQ "
                     "does not convert CEFR into an IELTS number."
                     if cefr else "."))
        if profile.get("ielts") is not None:
            detail += (f" Your IELTS {profile['ielts']:g} cannot be "
                       "checked against an unpublished floor.")
        return _crit("unknown", detail, rec, keywords)

    ielts, toefl, pte = (profile.get("ielts"), profile.get("toefl"),
                         profile.get("pte"))
    if ielts is None and toefl is None and pte is None:
        return _crit("missing",
                     f"IELTS {float(floor):g} required; no IELTS, TOEFL "
                     "or PTE score in your profile yet. The test can "
                     "still be taken before applying.", rec, keywords)

    # Named official alternatives decide over conversion tables.
    toefl_threshold, _ = v._toefl_acceptance(rec)
    pte_threshold, _ = v._pte_acceptance(rec)
    named_met = None
    if toefl is not None and toefl_threshold is not None \
            and toefl >= toefl_threshold:
        named_met = (f"TOEFL iBT {toefl:g} meets the named TOEFL iBT "
                     f"{toefl_threshold:g} score")
    if pte is not None and pte_threshold is not None \
            and pte >= pte_threshold:
        named_met = (f"PTE {pte:g} meets the named PTE "
                     f"{pte_threshold:g} score")

    proof: List[Any] = []
    if ielts is not None:
        proof.append((ielts, f"IELTS {ielts:g}", "ielts"))
    if pte is not None:
        proof.append((v.pte_ielts_equivalent(pte),
                      f"PTE {pte:g}", "pte"))
    if toefl is not None:
        proof.append((v.toefl_ielts_equivalent(toefl),
                      f"TOEFL iBT {toefl:g}", "toefl"))
    best = max(proof, key=lambda item: item[0])

    if named_met is None and best[0] < float(floor):
        return _crit("missing",
                     f"IELTS {float(floor):g} required; your {best[1]} "
                     "is below it. No partial credit for English.",
                     rec, keywords)
    if named_met is None and best[2] in ("pte", "toefl"):
        threshold = pte_threshold if best[2] == "pte" else toefl_threshold
        if threshold is not None:
            return _crit("missing",
                         f"This programme names {best[2].upper()} "
                         f"{threshold:g}; your {best[1]} is below that "
                         "named score.", rec, keywords)
        return _crit("unknown",
                     f"Your {best[1]} is about IELTS {best[0]:g}, but "
                     f"{best[2].upper()} acceptance is not named on the "
                     "official pages checked; confirm before counting "
                     "English as met.", rec, keywords)

    overall = named_met or f"{best[1]} meets IELTS {float(floor):g}"
    if sub_min is not None:
        bands = profile.get("ielts_bands") or {}
        if best[2] == "ielts" and len(bands) == 4:
            below = [b for b in v._IELTS_BANDS if bands[b] < float(sub_min)]
            if below:
                return _crit("missing",
                             f"{overall}, but subscore minimum is "
                             f"{float(sub_min):g} in each band; your "
                             + ", ".join(f"{b} {bands[b]:g}" for b in below)
                             + " is below it.", rec, keywords)
            return _crit("met",
                         f"{overall} and all four bands meet the "
                         f"{float(sub_min):g} minimum (self-reported).",
                         rec, keywords)
        return _crit("unknown",
                     f"{overall}, but a subscore minimum of "
                     f"{float(sub_min):g} in each band is published and "
                     "your band scores are not in the profile, so "
                     "English cannot be counted as met yet.",
                     rec, keywords)
    return _crit("met", overall + ".", rec, keywords)


def _budget_criterion(rec, profile, breakup):
    keywords = ("fee",)
    amount = profile.get("budget_amount")
    currency = profile.get("budget_currency")
    basis = profile.get("budget_basis") or "yearly"
    if amount is None or not currency:
        return _crit("unknown",
                     "Add your budget and its currency to check this "
                     "criterion; unknown counts as 0.", rec, keywords)
    subtotal = breakup["knownTotal"] if basis == "total" \
        else breakup["knownPerYear"]
    if subtotal is None:
        return _crit("unknown",
                     "Verified cost is incomplete (tuition, semester "
                     "fee or living basis unpublished), so budget "
                     "cannot be checked. Unknown cost is never counted "
                     "as within budget.", rec, keywords)
    cost_in_student = convert(subtotal["amount"], subtotal["currency"],
                              currency)
    if cost_in_student is None:
        return _crit("unknown",
                     f"Budget currency {currency} has no UniQ planning "
                     f"rate yet; verified known cost is "
                     f"{subtotal['currency']} {subtotal['amount']:,.0f} "
                     f"{subtotal['period'].replace('-', ' ')}. UniQ does "
                     "not fall back to another currency silently.",
                     rec, keywords)
    period_label = "for the whole programme" if basis == "total" \
        else "per year"
    detail_cost = (f"known verified cost is about {currency} "
                   f"{cost_in_student:,.0f} {period_label} at planning "
                   "rates (tuition, semester fee and living basis; "
                   "insurance, visa/application and flight are unknown "
                   "and excluded)")
    if amount >= cost_in_student:
        return _crit("met",
                     f"Your budget of {currency} {amount:,.0f} "
                     f"{period_label} covers the {detail_cost}.",
                     rec, keywords)
    return _crit("missing",
                 f"Your budget of {currency} {amount:,.0f} "
                 f"{period_label} is below the {detail_cost}.",
                 rec, keywords,
                 fraction=round(max(0.0, amount / cost_in_student), 4))


def _iso_date(value: Any) -> Optional[date]:
    if not isinstance(value, str):
        return None
    try:
        return date.fromisoformat(value.strip())
    except ValueError:
        return None


def _deadline_criterion(rec, profile, today: date):
    keywords = ("programme", "application", "entry")
    window = rec.get("application_window") or {}
    opens = _iso_date(window.get("opens")) if isinstance(window, dict) else None
    closes = _iso_date(window.get("closes")) if isinstance(window, dict) else None
    pattern = str(window.get("pattern_note") or "") if isinstance(
        window, dict) else ""
    if closes is not None and today > closes:
        return _crit("missing",
                     f"The structured application window in the "
                     f"verified record closed {closes.isoformat()}. No "
                     "later intake is structured in the record, so no "
                     "percentage is shown; confirm the next cycle on "
                     "the official page.", rec, keywords, hard_fail=True)
    if opens is not None and closes is not None \
            and opens <= today <= closes:
        return _crit("met",
                     f"Application window is open in the verified "
                     f"record ({opens.isoformat()} to "
                     f"{closes.isoformat()}); confirm it matches your "
                     "intake and applicant group.", rec, keywords)
    if opens is not None and today < opens:
        return _crit("missing",
                     f"Application window in the verified record opens "
                     f"{opens.isoformat()}; it is not open yet.",
                     rec, keywords)
    shown = "; ".join(str(window[k]) for k in ("opens", "closes",
                                               "pattern_note")
                      if isinstance(window, dict) and window.get(k))
    return _crit("unknown",
                 "Deadline cannot be decided from the record yet: "
                 + (shown[:240] if shown else
                    "no structured application window published")
                 + ". Free-text windows are never parsed by guess; "
                   "confirm current dates on the official page.",
                 rec, keywords)


def _documents_criterion(rec, profile):
    keywords = ("programme", "entry")
    held = profile.get("documents_held")
    home = str(profile.get("home_country") or "").strip().lower()
    aps = rec.get("aps_required_india")
    if aps is True and home in ("india", ""):
        if held is None:
            return _crit("unknown",
                         "Indian applicants need an APS certificate for "
                         "this programme. Add the documents you hold to "
                         "check this; unknown counts as 0.",
                         rec, keywords)
        if any("aps" in doc.lower() for doc in held):
            return _crit("met",
                         "APS certificate is required for Indian "
                         "applicants and is in your documents-held list "
                         "(self-reported).", rec, keywords)
        return _crit("missing",
                     "APS certificate is required for Indian applicants "
                     "and is not in your documents-held list; apply "
                     "early, it can take weeks.", rec, keywords,
                     fraction=0.0)
    if rec.get("country") == "Germany" and aps in (None, "unknown") \
            and home in ("india", ""):
        return _crit("unknown",
                     "Whether Indian applicants need an APS certificate "
                     "was not confirmed on the pages checked, and no "
                     "required-documents list is published in the "
                     "record.", rec, keywords)
    return _crit("unknown",
                 "No required-documents list is published in the "
                 "verified record, so documents cannot be checked yet.",
                 rec, keywords)


def derive_criteria(rec: Dict[str, Any], profile: Dict[str, Any],
                    today: Optional[date] = None,
                    breakup: Optional[Dict[str, Any]] = None,
                    ) -> Dict[str, Dict[str, Any]]:
    today = today or date.today()
    breakup = breakup or cost_breakup(rec, profile.get("budget_currency"))
    return {
        "grade": _grade_criterion(rec, profile),
        "background_credits": _background_criterion(rec, profile),
        "english": _english_criterion(rec, profile),
        "budget": _budget_criterion(rec, profile, breakup),
        "deadline": _deadline_criterion(rec, profile, today),
        "documents": _documents_criterion(rec, profile),
    }


def match_for_record(rec: Dict[str, Any], profile: Dict[str, Any],
                     today: Optional[date] = None) -> Dict[str, Any]:
    """Full match response for one record (any status)."""
    base = {
        "programmeId": rec.get("programme_id"),
        "institutionName": rec.get("institution_name"),
        "programmeName": rec.get("programme_name"),
        "degree": rec.get("degree"), "city": rec.get("city"),
        "country": rec.get("country"), "status": rec.get("status"),
        "officialUrl": rec.get("official_programme_url"),
        "checkedOn": rec.get("last_verified_on"),
    }
    if rec.get("status") != "verified":
        result = compute_match_score({}, record_status=str(
            rec.get("status") or "unknown"))
        return {**base, **result, "costBreakup": None}
    breakup = cost_breakup(rec, profile.get("budget_currency"))
    criteria = derive_criteria(rec, profile, today=today, breakup=breakup)
    result = compute_match_score(criteria, record_status="verified")
    return {**base, **result, "costBreakup": breakup}
