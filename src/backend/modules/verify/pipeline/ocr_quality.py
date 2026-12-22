"""Measurable OCR quality: CER / WER against ground truth via jiwer.

Upstream: jitsi/jiwer (Apache-2.0). Gives UniQ a number instead of a
vibe for OCR changes: run the same fixture documents before/after a
preprocessing change and compare character/word error rates.

Also provides a quality gate used to decide "ask for a clearer
re-upload" vs "OCR is good enough to cross-check fields".
"""
from __future__ import annotations

import re
from typing import Any, Dict, Iterable, List, Tuple


def _normalise(text: str) -> str:
    return re.sub(r"\s+", " ", (text or "").strip().lower())


def cer_wer(reference: str, hypothesis: str) -> Dict[str, float]:
    """Character/word error rates (0 = perfect). Empty reference -> 1.0
    unless the hypothesis is also empty (0.0)."""
    ref, hyp = _normalise(reference), _normalise(hypothesis)
    if not ref:
        return {"cer": 0.0 if not hyp else 1.0,
                "wer": 0.0 if not hyp else 1.0}
    if not hyp:
        return {"cer": 1.0, "wer": 1.0}
    try:
        import jiwer
        return {"cer": round(float(jiwer.cer(ref, hyp)), 4),
                "wer": round(float(jiwer.wer(ref, hyp)), 4)}
    except ImportError:  # jiwer optional; rapidfuzz fallback
        from rapidfuzz.distance import Levenshtein
        cer = Levenshtein.distance(ref, hyp) / max(len(ref), 1)
        rw, hw = ref.split(), hyp.split()
        wer = Levenshtein.distance(rw, hw) / max(len(rw), 1)
        return {"cer": round(float(cer), 4), "wer": round(float(wer), 4)}


def corpus_score(pairs: Iterable[Tuple[str, str]]) -> Dict[str, Any]:
    """Mean CER/WER over (reference, hypothesis) fixture pairs."""
    rows = [cer_wer(r, h) for r, h in pairs]
    if not rows:
        return {"n": 0, "mean_cer": None, "mean_wer": None, "rows": []}
    return {
        "n": len(rows),
        "mean_cer": round(sum(r["cer"] for r in rows) / len(rows), 4),
        "mean_wer": round(sum(r["wer"] for r in rows) / len(rows), 4),
        "rows": rows,
    }


def quality_gate(mean_confidence: float, cer: float | None = None) -> Dict[str, Any]:
    """Decide whether OCR output is usable for field cross-checks.

    mean_confidence: Tesseract mean word confidence 0-100.
    cer: optional measured CER when ground truth exists (fixtures).
    """
    if cer is not None and cer > 0.25:
        return {"usable": False, "action": "reupload",
                "detail": f"CER {cer:.2f} too high; ask for a clearer scan."}
    if mean_confidence >= 80:
        return {"usable": True, "action": "proceed",
                "detail": "OCR confidence high."}
    if mean_confidence >= 55:
        return {"usable": True, "action": "proceed_with_review",
                "detail": "OCR confidence moderate; flag extracted fields "
                          "for human review."}
    return {"usable": False, "action": "reupload",
            "detail": "OCR confidence too low; ask for a clearer scan "
                      "before judging authenticity."}
