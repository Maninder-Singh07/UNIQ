"""Privacy-safe first-party analytics: aggregate counters only.

Design (27 Dec 2026, Lane 2):
- Only seven allowlisted funnel events are recorded. No third party,
  no cookie, no user/session/device id, no IP address, no free text,
  and no profile data (grades, exact budget, IELTS, documents, email
  or name) ever enters this module. Callers pass only an event name
  plus two coarse enum dimensions: surface and result bucket.
- Storage is an in-memory aggregate Counter keyed by
  (UTC date, event, surface, result_bucket). It is EPHEMERAL: counts
  reset on process restart/redeploy and are per-process. That is
  stated honestly wherever counts are read; this is not durable
  analytics. If UNIQ_ANALYTICS_PATH is set, each event is also
  appended as one aggregate JSON line {date,event,surface,
  result_bucket} (no timestamp, no identity) with a 5 MB rotation
  cap -- on Render's ephemeral disk that file is still not durable.
  A real database is the future durable route.
- Kill switch: UNIQ_ANALYTICS_ENABLED=false records nothing
  (default on, because nothing personal is collected; the frontend
  also respects Do Not Track).
- Validation is fail-closed: unknown event/surface/bucket, or any
  value that looks like an email/phone/long number, is rejected.
"""
from __future__ import annotations

import json
import os
import re
import threading
from collections import Counter
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Dict, Optional, Tuple

ALLOWED_EVENTS = frozenset({
    "shortlist_started",
    "shortlist_completed",
    "university_search",
    "ask_uniq_success",
    "ask_uniq_unknown",
    "sop_started",
    "sop_completed",
})

ALLOWED_SURFACES = frozenset({
    "home", "wizard", "results", "universities", "ask", "chat_widget",
    "sop", "guide", "sample", "unknown",
})

ALLOWED_RESULT_BUCKETS = frozenset({
    "none", "0", "1-5", "6-20", "21+", "unknown",
})

# Defence in depth: even enum fields are screened for PII-shaped
# values so a future caller bug cannot smuggle personal data in.
_PII_RE = re.compile(
    r"(@|\+?\d[\d\s-]{7,}\d|https?://)", re.IGNORECASE)

_MAX_FILE_BYTES = 5_000_000
_RETENTION_DAYS = 90

_lock = threading.Lock()
_counts: Counter = Counter()


def analytics_enabled() -> bool:
    return os.getenv("UNIQ_ANALYTICS_ENABLED", "true").strip().lower() \
        in ("true", "1", "yes", "on")


def result_bucket_for_count(count: Optional[int]) -> str:
    if count is None:
        return "unknown"
    if count <= 0:
        return "0"
    if count <= 5:
        return "1-5"
    if count <= 20:
        return "6-20"
    return "21+"


def validate_event(event: str, surface: str = "unknown",
                   result_bucket: str = "none") -> Tuple[str, str, str]:
    """Return the normalised triple or raise ValueError."""
    for value in (event, surface, result_bucket):
        if not isinstance(value, str) or len(value) > 40 \
                or _PII_RE.search(value):
            raise ValueError("invalid analytics field")
    if event not in ALLOWED_EVENTS:
        raise ValueError("unknown analytics event")
    if surface not in ALLOWED_SURFACES:
        raise ValueError("unknown analytics surface")
    if result_bucket not in ALLOWED_RESULT_BUCKETS:
        raise ValueError("unknown analytics result bucket")
    return event, surface, result_bucket


def _prune_locked(today: date) -> None:
    cutoff = (today - timedelta(days=_RETENTION_DAYS)).isoformat()
    for key in [k for k in _counts if k[0] < cutoff]:
        del _counts[key]


def _append_file(row: Dict[str, str]) -> bool:
    path_raw = os.getenv("UNIQ_ANALYTICS_PATH", "").strip()
    if not path_raw:
        return False
    try:
        path = Path(path_raw)
        path.parent.mkdir(parents=True, exist_ok=True)
        if path.exists() and path.stat().st_size > _MAX_FILE_BYTES:
            path.replace(path.with_suffix(path.suffix + ".1"))
        with path.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(row) + "\n")
        return True
    except OSError:
        return False


def record_event(event: str, surface: str = "unknown",
                 result_bucket: str = "none",
                 today: Optional[date] = None) -> bool:
    """Record one aggregate event. Returns False when disabled.

    Raises ValueError for anything outside the allowlists, so bad
    input is loud in tests and a 422 at the HTTP boundary, never
    silently stored.
    """
    event, surface, result_bucket = validate_event(
        event, surface, result_bucket)
    if not analytics_enabled():
        return False
    day = today or datetime.now(timezone.utc).date()
    row = {"date": day.isoformat(), "event": event,
           "surface": surface, "result_bucket": result_bucket}
    with _lock:
        _prune_locked(day)
        _counts[(row["date"], event, surface, result_bucket)] += 1
        _append_file(row)
    return True


def record_count_event(event: str, surface: str,
                       count: Optional[int]) -> bool:
    """Record with a coarse bucket derived from a result count.

    The exact count is never stored. Analytics must never break the
    product path, so internal callers use this best-effort wrapper.
    """
    try:
        return record_event(event, surface,
                            result_bucket_for_count(count))
    except Exception:
        return False


def snapshot() -> Dict[str, object]:
    """Aggregate counts for the operator. Ephemeral by design."""
    with _lock:
        rows = [
            {"date": d, "event": e, "surface": s,
             "result_bucket": b, "count": n}
            for (d, e, s, b), n in sorted(_counts.items())
        ]
    return {
        "enabled": analytics_enabled(),
        "storage": "ephemeral_in_memory_aggregate",
        "durable": False,
        "note": ("Counts reset on restart/redeploy and are "
                 "per-process. No personal data is collected."),
        "events": rows,
        "totals": dict(Counter(
            {e: sum(r["count"] for r in rows if r["event"] == e)
             for e in sorted(ALLOWED_EVENTS)})),
    }


def reset_analytics() -> None:
    """Clear counters. For tests; not exposed over HTTP."""
    with _lock:
        _counts.clear()
