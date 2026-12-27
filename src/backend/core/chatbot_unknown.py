"""Privacy-safe unknown-question mining for the UniQ chat pilot.

Purpose: learn which verified fields to research next (unknown fee,
deadline, insurance...) without storing what a student typed.

What is NEVER stored: raw question text, name, email, phone, profile
values, IP, precise timestamp, documents. What IS stored, aggregate
only: day bucket, reason, topic, detected language, scoped
programme_id (a public catalogue id, only when the student scoped to
it), fixed-vocabulary keywords present, and a truncated SHA-256 of
the redacted token set for dedupe counting. The hash input has
emails/URLs/numbers removed first and only fixed-vocabulary tokens
plus topic/lang/reason are hashed, so it cannot be reversed into a
question and carries no personal data.

Storage: bounded in-memory aggregate (default). A JSONL append of
the same redacted aggregate event happens only when the server env
``CHATBOT_UNKNOWN_LOG_PATH`` is set by the operator; failures are
swallowed so mining can never break an answer. There is deliberately
no public endpoint exposing this: snapshot() is for server-side ops
and tests only, until auth exists.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import threading
import unicodedata
from datetime import date
from typing import Any, Dict, List, Optional, Tuple

MAX_KEYS = 500
REASONS = ("no_match", "unknown_field", "scoped_missing",
           "scoped_suspended")

# Fixed vocabulary: the only question-derived tokens ever kept.
_KEYWORDS = frozenset({
    "tuition", "fee", "fees", "cost", "deadline", "ielts", "english",
    "toefl", "pte", "living", "rent", "deposit", "insurance",
    "flight", "visa", "backlog", "backlogs", "duration", "scholarship",
    "scholarships", "eligibility", "grade", "cgpa", "credits",
    "documents", "apply", "intake", "budget", "afford", "compare",
    "kitna", "cuesta", "coute", "kostet", "shulk",
})
_EMAIL_RE = re.compile(r"[\w.+-]+@[\w-]+\.[\w.]+")
_URL_RE = re.compile(r"(?:https?://|www\.)\S+", re.I)
_DIGITS_RE = re.compile(r"\d[\d\s.,/-]*\d|\d")


def _fold(text: Any) -> str:
    folded = unicodedata.normalize("NFKD", str(text or "")) \
        .encode("ascii", "ignore").decode().lower()
    return re.sub(r"\s+", " ", re.sub(r"[^a-z0-9 ]", " ", folded)).strip()


def redact_keywords(question: Any) -> List[str]:
    """Fixed-vocabulary keywords present after PII-shaped spans are
    removed. Anything outside the vocabulary (names, places typed by
    the student, free text) is dropped, never stored."""
    text = _URL_RE.sub(" ", _EMAIL_RE.sub(" ", str(question or "")))
    text = _DIGITS_RE.sub(" ", text)
    tokens = set(_fold(text).split())
    return sorted(tokens & _KEYWORDS)


def question_signature(question: Any, topic: str, lang: str,
                       reason: str) -> str:
    """Dedupe hash over redacted vocabulary only (see module doc)."""
    material = "|".join([reason, topic, lang]
                        + redact_keywords(question))
    return hashlib.sha256(material.encode()).hexdigest()[:16]


class UnknownMiningLog:
    """Bounded aggregate counter. Thread-safe, no raw text."""

    def __init__(self, max_keys: int = MAX_KEYS) -> None:
        self._max_keys = max_keys
        self._lock = threading.Lock()
        self._rows: Dict[Tuple, Dict[str, Any]] = {}
        self.overflow = 0

    def record(self, *, question: Any, reason: str, topic: str,
               lang: str, programme_id: Optional[str] = None,
               day: Optional[date] = None) -> Dict[str, Any]:
        if reason not in REASONS:
            reason = "no_match"
        # Only catalogue-shaped ids are kept; anything else is dropped
        # so a crafted id cannot smuggle free text into the log.
        pid = programme_id if programme_id and re.fullmatch(
            r"[a-z0-9][a-z0-9-]{2,119}", programme_id) else None
        event = {
            "day": (day or date.today()).isoformat(),
            "reason": reason,
            "topic": topic if topic in _TOPICS else "general",
            "lang": lang if lang in ("en", "hi", "es", "fr", "de")
                    else "en",
            "programme_id": pid,
            "keywords": redact_keywords(question),
            "signature": question_signature(question, topic, lang,
                                            reason),
        }
        key = (event["day"], event["reason"], event["topic"],
               event["lang"], event["programme_id"] or "",
               tuple(event["keywords"]), event["signature"])
        with self._lock:
            row = self._rows.get(key)
            if row is None:
                if len(self._rows) >= self._max_keys:
                    self.overflow += 1
                    return event
                row = {**event, "count": 0}
                self._rows[key] = row
            row["count"] += 1
        self._append_file(event)
        return event

    @staticmethod
    def _append_file(event: Dict[str, Any]) -> None:
        path = os.getenv("CHATBOT_UNKNOWN_LOG_PATH", "").strip()
        if not path:
            return
        try:
            with open(path, "a", encoding="utf-8") as handle:
                handle.write(json.dumps(event, sort_keys=True) + "\n")
        except OSError:
            pass  # mining must never break an answer

    def snapshot(self) -> List[Dict[str, Any]]:
        with self._lock:
            rows = [dict(row) for row in self._rows.values()]
        return sorted(rows, key=lambda r: (-r["count"], r["day"],
                                           r["topic"], r["reason"]))

    def reset(self) -> None:
        with self._lock:
            self._rows.clear()
            self.overflow = 0


_TOPICS = frozenset({
    "match_score", "deposit", "semester_fee", "insurance", "flight",
    "backlogs", "duration", "total_cost", "living", "visa",
    "tuition", "english", "deadline", "eligibility", "route",
    "scholarship", "ranking",
    "general",
})

unknown_log = UnknownMiningLog()


def record_unknown(**kwargs: Any) -> Dict[str, Any]:
    return unknown_log.record(**kwargs)
