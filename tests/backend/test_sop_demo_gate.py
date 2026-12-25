"""Anonymised SOP demo gate (25 Dec 2026 super-upgrade).

Split gate contract:
- Real gate (UNIQ_ENABLE_DOCUMENT_UPLOAD_SOP) off + demo
  (UNIQ_SOP_ANONYMISED_DEMO, default ON) on: SOP interview /
  requirements / generate / revise work ONLY anonymised -- name
  stripped server-side, no version saved to disk, no-store headers,
  word target clamped 700-1000 (default 850), thin core answers
  still generate with honest gap warnings (never a 422 dead-end).
- Document verify / apply / readiness / saved versions stay behind
  the real gate; the demo never opens them.
- Demo explicitly disabled + real gate off: SOP routes 403 again.
- Production failsafe for the real gate is unchanged.

All profiles here are fictional.
"""
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from src.backend.core.beta_gate import (
    anonymised_demo_open,
    document_sop_gate_open,
    sop_demo_mode,
)
from src.backend.core.ratelimit import reset_rate_limits
from src.backend.modules.sop.api.schemas import (
    GenerateRequest,
    ReviseRequest,
    StudentProfile,
    UniversityTarget,
)
from src.backend.modules.sop.domain.models import (
    StudentAnswers,
    UniversityInsights,
    UniversityTarget as DomainTarget,
)
from src.backend.modules.sop.services.fallback import generate_sop_fallback
from src.backend.modules.sop.services.fallback.expansion import (
    expand_from_answers,
)
from src.backend.modules.sop.services.rules import (
    clamp_demo_word_target,
    missing_substance_fields,
)

NAME = "Zztest Fictionalperson"

RICH_ANSWERS = {
    "full_name": NAME,
    "current_education": (
        "BSc Computer Science at a fictional university, graduated 2024 "
        "with first-class honours and a final-year average of 78 percent"),
    "academic_achievements": (
        "Ranked in the top 10 of 240 students in databases; won a "
        "departmental prize for a data visualisation project in 2023"),
    "why_this_field": (
        "I want to work on reliable data systems after watching a campus "
        "helpdesk queue fail because records were duplicated across three "
        "spreadsheets and staff could not tell which entry was current."),
    "why_this_university": (
        "The programme's database systems and distributed computing "
        "modules match the exact problems I hit in my project, and the "
        "dissertation lets me test a design with real users rather than "
        "only in coursework."),
    "work_experience": (
        "Interned for 12 weeks at a fictional logistics firm where I "
        "cleaned 40,000 delivery records, wrote validation checks in "
        "Python and SQL, and reduced duplicate entries by 62 percent "
        "over one month."),
    "research_or_projects": (
        "Built a helpdesk triage tool for 300 students that deduplicated "
        "tickets with fuzzy matching, cut median first response from 9 "
        "hours to 4 hours, and was tested with 18 support staff over "
        "six weeks."),
    "knowledge_gap": (
        "I have not yet studied distributed consensus, formal query "
        "optimisation, or evaluation design at the depth needed to build "
        "systems that stay correct when several services write at once."),
    "contribution": (
        "I ran peer debugging sessions for 25 first-year students and "
        "can bring careful code review and documentation habits to group "
        "projects and lab work."),
    "extracurriculars": (
        "Organised a coding society workshop series attended by 80 "
        "students across two terms."),
    "unique_strengths": (
        "I keep a decision log on every project, so choices, failed "
        "attempts and measured results can be checked later instead of "
        "reconstructed from memory."),
    "career_goals_short_term": (
        "Work as a data engineer building reliable ingestion pipelines "
        "for public-sector or health data teams in the first three "
        "years after graduating."),
    "career_goals_long_term": (
        "Lead a small team that designs auditable data platforms and "
        "mentors early-career engineers into careful testing practice."),
    "challenges_overcome": (
        "When our first deduplication rule merged distinct students "
        "with similar names, I added a review queue and measured "
        "precision on 500 labelled pairs before relaunching."),
    "anything_else": (
        "I have maintained the helpdesk tool documentation since "
        "graduating so new volunteers can run it without me."),
}

TARGET = {
    "university_name": "Example University",
    "course_name": "MSc Data Science",
    "country": "United Kingdom",
}

BLACKLIST = [
    "passionate about", "dream university", "since childhood",
    "ever since i was young", "bridge the gap", "delve", "tapestry",
    "transformative", "holistic", "cutting-edge", "world-class",
    "prestigious", "esteemed", "renowned", "leverage", "showcase",
    "underscore", "pivotal", "realm", "embark", "testament to",
    "make a difference", "enhance my skills", "broaden my horizons",
    "in today's fast-paced world", "ever-evolving",
    "innovative solutions", "highly motivated", "team player",
    "strong foundation", "i am confident that", "firmly believe",
    "furthermore", "additionally", "moreover", "in conclusion",
    "valuable exposure", "tremendous opportunity", "unlock my potential",
]

VERSIONS_DIR = Path("storage/data/sops")


def _versions_snapshot():
    if not VERSIONS_DIR.exists():
        return {}
    return {
        p.name: (p.stat().st_size, p.stat().st_mtime_ns)
        for p in VERSIONS_DIR.iterdir() if p.is_file()
    }


@pytest.fixture()
def demo_client(monkeypatch):
    """Real gate off, demo at its code default (on), no API key needed."""
    monkeypatch.delenv("UNIQ_ENABLE_DOCUMENT_UPLOAD_SOP", raising=False)
    monkeypatch.delenv("UNIQ_SOP_ANONYMISED_DEMO", raising=False)
    monkeypatch.delenv("UNIQ_API_KEY", raising=False)
    monkeypatch.delenv("SOP_API_KEY", raising=False)
    reset_rate_limits()
    from src.backend.api.routes import app
    with TestClient(app) as client:
        yield client
    reset_rate_limits()


def _generate(client, answers=None, target=None):
    return client.post("/api/v1/sop/generate", json={
        "answers": answers if answers is not None else dict(RICH_ANSWERS),
        "target": target if target is not None else dict(TARGET),
        "options": {"research": False, "allow_ai": False},
    })


# ── Gate state ───────────────────────────────────────────────────────────

def test_demo_defaults_on_and_real_gate_defaults_off(monkeypatch):
    monkeypatch.delenv("UNIQ_ENABLE_DOCUMENT_UPLOAD_SOP", raising=False)
    monkeypatch.delenv("UNIQ_SOP_ANONYMISED_DEMO", raising=False)
    assert anonymised_demo_open() is True
    assert document_sop_gate_open() is False
    assert sop_demo_mode() is True
    monkeypatch.setenv("UNIQ_SOP_ANONYMISED_DEMO", "false")
    assert anonymised_demo_open() is False
    assert sop_demo_mode() is False
    monkeypatch.setenv("UNIQ_SOP_ANONYMISED_DEMO", "nonsense")
    assert anonymised_demo_open() is False  # unrecognised fails closed
    monkeypatch.setenv("UNIQ_ENABLE_DOCUMENT_UPLOAD_SOP", "true")
    monkeypatch.setenv("UNIQ_SOP_ANONYMISED_DEMO", "true")
    assert sop_demo_mode() is False  # real mode, not demo mode


def test_production_failsafe_unchanged_by_demo(monkeypatch):
    from src.backend.config.settings import settings
    monkeypatch.setenv("ENVIRONMENT", "production")
    monkeypatch.setenv("SECRET_KEY", "x" * 48)
    monkeypatch.setenv("UNIQ_API_KEY", "test-service-key")
    monkeypatch.setenv("DEBUG", "false")
    monkeypatch.setenv("ENABLE_RATE_LIMITING", "true")
    monkeypatch.delenv("UNIQ_SOP_ANONYMISED_DEMO", raising=False)
    # Demo on + real gate off: production boot is fine.
    monkeypatch.delenv("UNIQ_ENABLE_DOCUMENT_UPLOAD_SOP", raising=False)
    settings.validate_production()
    # Real gate on without auth/storage/consent: still refuses, demo
    # or no demo.
    monkeypatch.setenv("UNIQ_ENABLE_DOCUMENT_UPLOAD_SOP", "true")
    for name in ("UNIQ_JWKS_URL", "UNIQ_JWT_AUDIENCE", "UNIQ_JWT_ISSUER",
                 "SUPABASE_URL", "SUPABASE_SERVICE_ROLE_KEY",
                 "UNIQ_CONSENT_NOTICE_VERSION"):
        monkeypatch.delenv(name, raising=False)
    with pytest.raises(RuntimeError):
        settings.validate_production()


# ── Demo generate: anonymised, unsaved, >=700 words, no blacklist ───────

def test_demo_generate_anonymised_unsaved_and_long_enough(demo_client):
    before = _versions_snapshot()
    r = _generate(demo_client)
    assert r.status_code == 200, r.text
    assert r.headers.get("cache-control") == "no-store"
    body = r.json()
    assert NAME not in r.text
    assert "Zztest" not in r.text
    assert body["saved_version"] is None
    assert _versions_snapshot() == before  # no version file written
    assert body["word_count"] >= 700
    assert body["word_target"] == 850  # demo default
    low = body["sop_text"].lower()
    hits = [phrase for phrase in BLACKLIST if phrase in low]
    assert hits == [], hits


def test_demo_word_target_clamped(demo_client):
    assert clamp_demo_word_target(None) == 850
    assert clamp_demo_word_target(200) == 700
    assert clamp_demo_word_target(5000) == 1000
    assert clamp_demo_word_target(850) == 850
    r = _generate(demo_client, target={**TARGET, "target_word_count": 200})
    assert r.status_code == 200, r.text
    assert r.json()["word_target"] == 700
    assert r.json()["word_count"] >= 700
    r = _generate(demo_client, target={**TARGET, "target_word_count": 5000})
    assert r.status_code == 200, r.text
    assert r.json()["word_target"] == 1000
    assert r.json()["word_count"] >= 700


def test_demo_thin_answers_generate_with_gap_warnings(demo_client):
    # Maninder phone test 25 Dec: 422 dead-ended draft generation.
    # Thin answers must still produce a draft, gaps flagged honestly.
    thin = {"full_name": NAME, "why_this_field": "I like data",
            "career_goals_short_term": "Data job"}
    r = _generate(demo_client, answers=thin)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["sop_text"].strip()
    warnings = " ".join(body.get("warnings") or [])
    assert "why_this_field" in warnings
    assert "why_this_university" in warnings
    assert NAME not in body["sop_text"]
    # Unit level: rich fictional profile passes, one-of-pair suffices.
    assert missing_substance_fields(StudentAnswers(**RICH_ANSWERS)) == []
    one_of_pair = dict(RICH_ANSWERS, research_or_projects="short")
    assert missing_substance_fields(StudentAnswers(**one_of_pair)) == []


def test_demo_interview_requirements_revise_anonymised(demo_client):
    before = _versions_snapshot()
    r = demo_client.post("/api/v1/sop/requirements", json={
        "answers": dict(RICH_ANSWERS), "target": dict(TARGET)})
    assert r.status_code == 200, r.text
    assert r.headers.get("cache-control") == "no-store"
    assert NAME not in r.text

    r = demo_client.post("/api/v1/sop/interview/start", json={
        "answers": dict(RICH_ANSWERS), "target": dict(TARGET)})
    assert r.status_code == 200, r.text
    assert r.headers.get("cache-control") == "no-store"
    assert NAME not in r.text
    known_keys = {k["key"] for k in r.json().get("known", [])}
    assert "full_name" not in known_keys

    r = demo_client.post("/api/v1/sop/interview/followup", json={
        "answers": dict(RICH_ANSWERS), "key": "full_name", "answer": NAME})
    assert r.status_code == 200, r.text
    assert r.json() == {"follow_up": None}
    assert NAME not in r.text

    draft = " ".join(["I built a data tool and measured the result."] * 8)
    r = demo_client.post("/api/v1/sop/revise", json={
        "sop_text": draft,
        "key_points": [],
        "feedback": "Make the opening more specific.",
        "target": dict(TARGET),
        "options": {"research": False, "allow_ai": False},
        "student_name": NAME,
        "answers": dict(RICH_ANSWERS),
    })
    assert r.status_code == 200, r.text
    assert r.headers.get("cache-control") == "no-store"
    assert NAME not in r.text
    assert r.json()["saved_version"] is None
    assert _versions_snapshot() == before


# ── Real-gate routes stay closed in demo mode ────────────────────────────

def test_verify_apply_readiness_still_gated_in_demo(demo_client):
    assert demo_client.get("/api/v1/verify/applications").status_code == 403
    assert demo_client.get("/api/v1/apply/applications").status_code == 403
    r = demo_client.post("/api/v1/readiness", json={"profile": {}})
    assert r.status_code == 403
    r = demo_client.get(
        "/api/v1/sop/versions",
        params={"student_name": "x", "university_name": "y",
                "course_name": "z"})
    assert r.status_code == 403
    r = demo_client.post("/api/v1/sop/evidence", json={
        "answers": dict(RICH_ANSWERS)})
    assert r.status_code == 403


def test_demo_disabled_closes_sop_routes(demo_client, monkeypatch):
    monkeypatch.setenv("UNIQ_SOP_ANONYMISED_DEMO", "false")
    assert _generate(demo_client).status_code == 403
    r = demo_client.post("/api/v1/sop/requirements", json={
        "answers": dict(RICH_ANSWERS), "target": dict(TARGET)})
    assert r.status_code == 403
    r = demo_client.post("/api/v1/sop/interview/start", json={
        "answers": dict(RICH_ANSWERS), "target": dict(TARGET)})
    assert r.status_code == 403
    r = demo_client.post("/api/v1/sop/revise", json={
        "sop_text": "A draft.", "key_points": [],
        "feedback": "Shorter please."})
    assert r.status_code == 403


# ── Schema hardening ─────────────────────────────────────────────────────

def test_schema_length_caps_and_extra_forbid():
    with pytest.raises(ValidationError):
        StudentProfile(why_this_field="x" * 4001)
    StudentProfile(why_this_field="x" * 4000)  # at cap: fine
    with pytest.raises(ValidationError):
        StudentProfile(unknown_field="x")
    with pytest.raises(ValidationError):
        UniversityTarget(university_name="x" * 201, course_name="MSc")
    with pytest.raises(ValidationError):
        UniversityTarget(university_name="U", course_name="x" * 201)
    with pytest.raises(ValidationError):
        UniversityTarget(university_name="U", course_name="MSc",
                         specific_prompt="x" * 2001)
    with pytest.raises(ValidationError):
        ReviseRequest(sop_text="x" * 60001, feedback="shorter")
    with pytest.raises(ValidationError):
        ReviseRequest(sop_text="draft", feedback="shorter",
                      key_points=["x"] * 51)
    with pytest.raises(ValidationError):
        ReviseRequest(sop_text="draft", feedback="shorter",
                      key_points=["x" * 1001])
    with pytest.raises(ValidationError):
        GenerateRequest(
            target={"university_name": "U", "course_name": "MSc"},
            answers={}, surprise=True)


# ── Word floor, template path ────────────────────────────────────────────

def test_template_rich_profile_clears_700_at_700_target():
    answers = StudentAnswers(**{**RICH_ANSWERS, "full_name": None})
    target = DomainTarget(
        university_name="Example University",
        course_name="MSc Data Science",
        country="United Kingdom", target_word_count=700)
    out = generate_sop_fallback(target, answers, UniversityInsights())
    assert len(out["sop_text"].split()) >= 700
    low = out["sop_text"].lower()
    assert [p for p in BLACKLIST if p in low] == []


def test_expand_from_answers_rich_and_thin_clear_floor():
    rich = StudentAnswers(**{**RICH_ANSWERS, "full_name": None})
    target = DomainTarget(university_name="Example University",
                          course_name="MSc Data Science")
    short_draft = "\n\n".join(
        ["I built a helpdesk tool for 300 students and measured it."] * 6)
    expanded = expand_from_answers(short_draft, rich, target,
                                   floor_words=700)
    assert len(expanded.split()) >= 700
    low = expanded.lower()
    assert [p for p in BLACKLIST if p in low] == []

    thin = StudentAnswers(why_this_field="I like data")
    # Complete-draft rule (25 Dec): thin answers still reach full
    # length via honest reflection, never a stub. No invented facts.
    completed = expand_from_answers(short_draft, thin, target,
                                    floor_words=700)
    assert len(completed.split()) >= 700
    assert "Waterloo" not in completed


def test_knowledge_gap_and_contribution_round_trip():
    """Regression: these two fixture fields must survive schema (extra=forbid
    would 422 if absent), the domain adapter, and the completeness registry,
    each capped at 4000 chars like every other narrative field."""
    from src.backend.modules.sop.api.adapters import (
        to_domain_student_profile,
    )
    from src.backend.modules.sop.services.completeness import FIELDS_BY_KEY
    from src.backend.modules.sop.services.evidence import extract_evidence

    profile = StudentProfile(
        knowledge_gap=RICH_ANSWERS["knowledge_gap"],
        contribution=RICH_ANSWERS["contribution"])
    answers = to_domain_student_profile(profile)
    assert answers.knowledge_gap == RICH_ANSWERS["knowledge_gap"]
    assert answers.contribution == RICH_ANSWERS["contribution"]
    assert "knowledge_gap" in FIELDS_BY_KEY
    assert "contribution" in FIELDS_BY_KEY
    themes = extract_evidence(answers).themes
    assert "Knowledge Gap" in themes and "Contribution" in themes
    for field in ("knowledge_gap", "contribution"):
        StudentProfile(**{field: "x" * 4000})  # at cap: fine
        with pytest.raises(ValidationError):
            StudentProfile(**{field: "x" * 4001})


def test_transcribe_without_groq_key_plain_503(demo_client, monkeypatch):
    monkeypatch.delenv("GROQ_API_KEY", raising=False)
    r = demo_client.post(
        "/api/v1/sop/transcribe",
        files={"file": ("voice.m4a", b"fake-audio", "audio/mp4")})
    assert r.status_code == 503, r.text
    assert "keyboard" in r.json()["detail"]
