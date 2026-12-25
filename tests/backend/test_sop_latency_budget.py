"""Regression: live draft timeout + empty-backlogs (25 Dec 2026).

Draft died at ~38s through the Vercel rewrite proxy while the backend
LLM budget was 105s. The whole LLM budget must finish well under the
proxy limit, with template fallback shipping after it.
Empty backlogs must mean 0 in the frontend completeness gate.
"""
import pathlib
import time

ROOT = pathlib.Path(__file__).resolve().parents[2]


def test_llm_budget_under_proxy_limit():
    from src.backend.modules.sop.config.settings import Settings

    s = Settings()
    assert s.llm_attempt_timeout_seconds <= 10.0
    assert s.llm_request_budget_seconds <= 24.0
    assert s.llm_timeout_seconds <= 18.0
    assert s.llm_max_retries == 0
    # research cap (4s) + LLM budget must stay under ~38s proxy kill
    assert 4.0 + s.llm_request_budget_seconds < 32.0


def test_empty_backlogs_is_complete_frontend():
    src = (ROOT / "frontend/src/hooks/useProfile.tsx").read_text()
    assert 'p.backlogs.trim() === ""' in src
    wizard = (ROOT / "frontend/src/components/profile/ProfileWizard.tsx").read_text()
    assert 'update({ backlogs: "0" })' in wizard


def test_template_draft_fast_enough():
    """Template path (AI-down fallback) generates 700+ words quickly."""
    from src.backend.modules.sop.services.fallback import generate_sop_fallback
    from src.backend.modules.sop.domain.models import (
        StudentAnswers, UniversityInsights, UniversityTarget)

    answers = StudentAnswers(
        full_name=None,
        current_education="BTech Computer Science, VIT Vellore, CGPA 8.74, graduated 2025",
        academic_achievements="Top 12 percent of 640 student cohort, systems subjects strong",
        research_or_projects="Built 5 node Raft key value store in Go with fault injection, write timeouts fell from 41 percent to 6 percent under clock skew",
        work_experience="Backend intern Bengaluru logistics SaaS 11 months, Kafka ingestion 1.2 million GPS events daily, duplicates 3.1 to 0.04 percent",
        why_this_field="Distributed systems failures in my capstone showed I can build systems that mostly work but cannot prove why they fail",
        knowledge_gap="Formal verification, model checking and distributed algorithms theory beyond undergraduate lectures",
        why_this_university="Distributed systems and formal methods electives plus systems research groups and thesis structure match my capstone direction",
        career_goals_short_term="Research engineer in distributed storage within 3 years, later lead a small systems team setting reliability standards",
        extracurriculars="Ran systems reading group and fault injection labs for juniors",
    )
    target = UniversityTarget(
        "Technical University of Munich", "MSc Informatics",
        "Germany", "Master's", 850)
    start = time.monotonic()
    draft = generate_sop_fallback(target, answers, UniversityInsights())
    elapsed = time.monotonic() - start
    text = getattr(draft, "text", None) or str(draft)
    assert len(text.split()) >= 650, len(text.split())
    assert elapsed < 5.0, elapsed
