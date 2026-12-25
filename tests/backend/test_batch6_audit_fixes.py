"""Batch 6 parallel-audit P1 fixes: IELTS 6.3 silent drop, course note."""

import pytest
from pydantic import ValidationError

from src.backend.api.routes import ProfilePayload
from src.backend.core.models import resolve_course


def test_ielts_overall_non_half_step_rejected():
    with pytest.raises(ValidationError, match="0.5 steps"):
        ProfilePayload(englishTests={"IELTS Academic": 6.3})


def test_ielts_overall_half_step_accepted():
    payload = ProfilePayload(englishTests={"IELTS Academic": 6.5})
    assert payload.englishTests["IELTS Academic"] == 6.5


def test_ielts_ukvi_non_half_step_rejected():
    with pytest.raises(ValidationError, match="0.5 steps"):
        ProfilePayload(englishTests={"IELTS UKVI": "7.2"})


def test_pte_score_not_subject_to_ielts_rule():
    payload = ProfilePayload(englishTests={"PTE Academic": 63})
    assert payload.englishTests["PTE Academic"] == 63


def test_unknown_course_note_matches_search_behaviour():
    resolution = resolve_course("Basket Weaving")
    assert resolution.method == "none"
    assert "free text" not in resolution.note
    assert "supported course" in resolution.note
