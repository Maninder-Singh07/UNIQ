"""Application readiness score + verified-application badge.

One honest 0-100 number per application, built from four named parts so
the student sees *why*, in the concrete style admissions actually uses:

    "2 required documents missing: transcripts, financial proof"
    "IELTS 6.0 is 0.5 below the 6.5 requirement"
    "Deadline in 12 days -- runway is short"

Weights: profile completeness 30, documents verified 35, SOP 20,
deadline runway 15. Unknown inputs score low and say so; nothing is
assumed present. The badge is a UniQ-internal readiness signal (profile
complete + every required document verified + evidence-clean SOP +
deadline still ahead) -- never a claim that a university verified
anything, and the payload says exactly that.
"""
from __future__ import annotations

from datetime import date, datetime
from typing import Any, Dict, List, Optional

from .profile import (english_score, normalize_profile,
                      profile_completeness, profile_fingerprint)

WEIGHTS = {"profile": 30, "documents": 35, "sop": 20, "deadline": 15}

_VERIFIED = {"verified", "approved", "accepted", "passed"}
_HALF = {"uploaded", "submitted", "pending", "in_review", "processing"}
_REJECTED = {"rejected", "failed", "invalid"}


def _parse_date(value: Any) -> Optional[date]:
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    if isinstance(value, str) and value.strip():
        try:
            return date.fromisoformat(value.strip()[:10])
        except ValueError:
            return None
    return None


def _doc_key(doc: Dict[str, Any]) -> str:
    return str(doc.get("type") or doc.get("name") or "document").strip()


def _documents_component(documents: List[Dict[str, Any]],
                         required: Optional[List[str]]):
    """(score 0-100, detail dict, blockers, next_actions)"""
    docs = [d for d in (documents or []) if isinstance(d, dict)]
    by_key = {_doc_key(d).lower(): d for d in docs}
    required_keys = [str(r).strip() for r in (required or []) if str(r).strip()]
    if not required_keys:
        required_keys = [_doc_key(d) for d in docs
                         if d.get("required", True)]
    blockers, actions = [], []
    if not required_keys:
        return 0, {"required": [], "verified": [], "missing": [],
                   "pending": [], "rejected": [],
                   "note": "No required-document list supplied; document "
                           "readiness cannot be judged and scores 0."}, \
            ["Required documents unknown -- add the university's document "
             "list so readiness can be checked."], \
            ["Add the required document list for this application."]
    verified, missing, pending, rejected, credit = [], [], [], [], 0.0
    for key in required_keys:
        doc = by_key.get(key.lower())
        status = str((doc or {}).get("status") or "missing").lower()
        if doc is not None and status in _VERIFIED:
            verified.append(key)
            credit += 1.0
        elif doc is not None and status in _HALF:
            pending.append(key)
            credit += 0.5
        elif doc is not None and status in _REJECTED:
            rejected.append(key)
        else:
            missing.append(key)
    score = round(100 * credit / len(required_keys))
    if missing:
        blockers.append(
            f"{len(missing)} required document"
            f"{'s' if len(missing) != 1 else ''} missing: "
            + ", ".join(missing))
        actions.append("Upload: " + ", ".join(missing) + ".")
    if rejected:
        blockers.append("Rejected document"
                        + ("s" if len(rejected) != 1 else "")
                        + " to re-upload: " + ", ".join(rejected))
        actions.append("Re-upload rejected: " + ", ".join(rejected) + ".")
    if pending:
        actions.append("Awaiting verification: " + ", ".join(pending)
                       + " (half credit until verified).")
    detail = {"required": required_keys, "verified": verified,
              "missing": missing, "pending": pending,
              "rejected": rejected}
    return score, detail, blockers, actions


def _sop_component(sop: Optional[Dict[str, Any]]):
    if not isinstance(sop, dict) or sop.get("score") is None:
        return 0, {"reported_score": None, "unsupported_claims": None,
                   "note": "No SOP score supplied; scores 0."}, \
            ["No SOP yet (or no SOP score supplied)."], \
            ["Draft the SOP and run the evidence check."]
    try:
        score = max(0, min(100, round(float(sop["score"]))))
    except (TypeError, ValueError):
        score = 0
    unsupported = sop.get("unsupported_claims")
    blockers, actions = [], []
    if isinstance(unsupported, int) and unsupported > 0:
        # An evidence-dirty SOP is not submission-ready however well it
        # reads: cap the component and name the fix.
        score = min(score, 50)
        blockers.append(
            f"SOP has {unsupported} unsupported claim"
            f"{'s' if unsupported != 1 else ''} with no profile evidence.")
        actions.append("Source, add to profile, or delete each "
                       "unsupported SOP claim.")
    return score, {"reported_score": sop.get("score"), "unsupported_claims": unsupported}, \
        blockers, actions


def _deadline_component(deadline: Any, today: date):
    parsed = _parse_date(deadline)
    if parsed is None:
        return 40, {"deadline": None, "days_left": None,
                    "note": "Deadline unknown; runway cannot be judged."}, \
            [], ["Add the application deadline."]
    days = (parsed - today).days
    if days < 0:
        return 0, {"deadline": parsed.isoformat(), "days_left": days}, \
            [f"Deadline passed {-days} day{'s' if days != -1 else ''} ago "
             f"({parsed.isoformat()})."], \
            ["Check for a later intake or a deadline extension."]
    score = (30 if days <= 7 else 50 if days <= 14 else 70 if days <= 30
             else 85 if days <= 60 else 95 if days <= 90 else 100)
    blockers = ([f"Deadline in {days} days -- runway is short."]
                if days <= 14 else [])
    actions = (["Prioritise this application: deadline in "
                f"{days} days."] if days <= 30 else [])
    return score, {"deadline": parsed.isoformat(), "days_left": days}, \
        blockers, actions


def compute_readiness(profile_raw: Optional[Dict[str, Any]],
                      documents: Optional[List[Dict[str, Any]]] = None,
                      required_documents: Optional[List[str]] = None,
                      sop: Optional[Dict[str, Any]] = None,
                      deadline: Any = None,
                      english_requirement: Optional[Dict[str, Any]] = None,
                      today: Optional[date] = None) -> Dict[str, Any]:
    """Readiness for one application from the one shared profile."""
    today = today or date.today()
    profile = normalize_profile(profile_raw)
    completeness = profile_completeness(profile)

    doc_score, doc_detail, blockers, actions = _documents_component(
        documents or [], required_documents)
    sop_score, sop_detail, b, a = _sop_component(sop)
    blockers += b
    actions += a
    dl_score, dl_detail, b, a = _deadline_component(deadline, today)
    blockers += b
    actions += a

    if completeness["missing"]:
        top = completeness["missing"][:3]
        actions.append("Complete profile: "
                       + ", ".join(m["label"] for m in top) + ".")

    # Concrete eligibility gap, e.g. "IELTS 6.0 is 0.5 below the 6.5
    # requirement" -- a blocker, not a vague deduction.
    english_gap = None
    if isinstance(english_requirement, dict) \
            and english_requirement.get("required") is not None:
        test = str(english_requirement.get("test") or "IELTS")
        required = float(english_requirement["required"])
        have = english_score(profile, test)
        if have is None:
            english_gap = {"test": test, "required": required, "have": None}
            blockers.append(f"No {test} score on profile; "
                            f"{required:g} required.")
            actions.append(f"Take {test} (target {required:g}+) or add "
                           "your existing score to the profile.")
        elif have < required:
            short = round(required - have, 2)
            english_gap = {"test": test, "required": required,
                           "have": have, "short_by": short}
            blockers.append(f"{test} {have:g} is {short:g} below the "
                            f"{required:g} requirement.")
            actions.append(f"Retake {test}: need {short:g} more "
                           f"({have:g} -> {required:g}).")
        else:
            english_gap = {"test": test, "required": required,
                           "have": have, "short_by": 0}

    components = {
        "profile": {"score": completeness["score"],
                    "weight": WEIGHTS["profile"],
                    "missing": completeness["missing"]},
        "documents": {"score": doc_score, "weight": WEIGHTS["documents"],
                      **doc_detail},
        "sop": {"score": sop_score, "weight": WEIGHTS["sop"],
                **sop_detail},
        "deadline": {"score": dl_score, "weight": WEIGHTS["deadline"],
                     **dl_detail},
    }
    total = round(sum(c["score"] * c["weight"] for c in components.values())
                  / 100)
    hard_blocked = bool(doc_detail["rejected"]) or (
        dl_detail["days_left"] is not None and dl_detail["days_left"] < 0) \
        or (english_gap is not None and english_gap.get("short_by"))
    band = ("ready_to_submit" if total >= 85 else
            "nearly_ready" if total >= 65 else
            "in_progress" if total >= 40 else "early")
    can_submit = total >= 85 and not hard_blocked and not blockers
    return {
        "score": total,
        "band": band,
        "can_submit": can_submit,
        "components": components,
        "blockers": blockers,
        "next_actions": actions,
        "english_gap": english_gap,
        "profile_fingerprint": profile_fingerprint(profile),
        "profile_completeness": completeness["score"],
        "note": "Readiness measures preparation, not admission chances.",
    }


def verified_badge(readiness: Dict[str, Any]) -> Dict[str, Any]:
    """Verified-application badge from a readiness result.

    Awarded only when every criterion is actually met; each unmet
    criterion is named so the badge can never be gamed by a high
    average hiding one missing piece.
    """
    comp = readiness["components"]
    docs = comp["documents"]
    criteria = {
        "profile_complete": comp["profile"]["score"] >= 90,
        "all_documents_verified": bool(docs["required"])
        and not docs["missing"] and not docs["pending"]
        and not docs["rejected"],
        "sop_evidence_clean": (comp["sop"]["score"] or 0) >= 70
        and comp["sop"].get("unsupported_claims") == 0,
        "deadline_ahead": comp["deadline"]["days_left"] is not None
        and comp["deadline"]["days_left"] >= 0,
        "english_requirement_met": readiness.get("english_gap") is None
        or readiness["english_gap"].get("short_by") == 0,
    }
    labels = {
        "profile_complete": "profile at least 90% complete",
        "all_documents_verified": "every required document verified",
        "sop_evidence_clean": "SOP scored 70+ with zero unsupported claims",
        "deadline_ahead": "known deadline still ahead",
        "english_requirement_met": "English requirement met",
    }
    unmet = [labels[k] for k, ok in criteria.items() if not ok]
    level = ("verified" if not unmet else
             "ready" if readiness["can_submit"] else "none")
    return {
        "level": level,
        "criteria": criteria,
        "unmet": unmet,
        "note": "UniQ-internal readiness badge. It means the application "
                "package is complete and evidence-checked in UniQ; it is "
                "not issued or endorsed by any university.",
    }


def evaluate_applications(profile_raw: Optional[Dict[str, Any]],
                          applications: List[Dict[str, Any]],
                          today: Optional[date] = None) -> Dict[str, Any]:
    """One profile, every application: same fingerprint on each result."""
    profile = normalize_profile(profile_raw)
    results = []
    for app in applications or []:
        if not isinstance(app, dict):
            continue
        readiness = compute_readiness(
            profile,
            documents=app.get("documents"),
            required_documents=app.get("required_documents")
            or app.get("requiredDocuments"),
            sop=app.get("sop"),
            deadline=app.get("deadline"),
            english_requirement=app.get("english_requirement")
            or app.get("englishRequirement"),
            today=today)
        results.append({
            "application_id": app.get("id") or app.get("application_id"),
            "university": app.get("university"),
            "course": app.get("course"),
            "readiness": readiness,
            "badge": verified_badge(readiness),
        })
    ranked = sorted(results, key=lambda r: -r["readiness"]["score"])
    for rank, result in enumerate(ranked, 1):
        result["rank"] = rank
    return {
        "profile_fingerprint": profile_fingerprint(profile),
        "profile_completeness": profile_completeness(profile),
        "applications": results,
        "note": "Every application was scored from the same single "
                "profile (identical fingerprint).",
    }
