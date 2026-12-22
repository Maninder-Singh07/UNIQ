"""Regression tests for the SOP agent reconstruction (22 Dec 2026)."""
from src.backend.agents._sop_adapters import (
    _to_student_answers,
    _to_university_insights,
    _to_university_target,
)
from src.backend.modules.sop.domain.models import (
    StudentAnswers,
    UniversityInsights,
    UniversityTarget,
)
from src.backend.modules.sop.services import completeness
from src.backend.modules.sop.services.critic import assess
from src.backend.modules.sop.services.factcheck import check_facts
from src.backend.modules.sop.services.fallback import generate_sop_fallback
from src.backend.modules.sop.services.fallback.revision_intelligence import (
    apply_semantic_revision,
    parse_instruction,
)
from src.backend.modules.sop.services.research import _is_fetchable_url

TARGET = UniversityTarget("University of Melbourne", "Master of Data Science",
                          "Australia", "Master's")


def test_dict_adapters_do_not_crash():
    assert _to_student_answers({"full_name": "Asha", "bogus": 1}).full_name == "Asha"
    assert _to_university_target(
        {"university_name": "U", "course_name": "C"}).university_name == "U"


def test_client_insights_cannot_spoof_verification():
    ins = _to_university_insights(
        {"verified_entities": ["Fake Lab"], "used_live_research": True,
         "source_urls": ["https://evil.example"]})
    assert ins.verified_entities == [] and ins.used_live_research is False
    assert ins.source_urls == [] and ins.research_status == "client_supplied"


def test_cgpa_decimal_not_truncated_and_period_kept():
    out = apply_semantic_revision(
        "My CGPA is 8. I will be ready.", "Change my CGPA from 8 to 9.5")
    assert "9.5." in out.sop_text and "is 9 " not in out.sop_text


def test_dont_mention_is_removal_not_addition():
    assert parse_instruction("don't mention my backlog").intent == "remove"


def test_degree_variant_never_rewrites_verb_be():
    out = apply_semantic_revision(
        "I did B.E in CS. I want to be an engineer.", "change B.E to BCA")
    assert "want to be an engineer" in out.sop_text and "BCA in CS" in out.sop_text


def test_ssrf_hosts_blocked():
    assert not _is_fetchable_url("http://169.254.169.254/latest/meta-data/")
    assert not _is_fetchable_url("http://127.0.0.1:8000/docs")
    assert not _is_fetchable_url("http://10.0.0.1/admin")
    assert not _is_fetchable_url("file:///etc/passwd")


def test_critic_empty_scores_zero():
    assert assess("", TARGET).overall == 0


def test_factcheck_cap_never_hides_contradiction():
    answers = StudentAnswers(current_education="B.Tech, CGPA 8.7/10")
    years = " ".join(f"In {y} I did things at Someplace{y}." for y in range(2001, 2020))
    report = check_facts(f"My CGPA is 9.9. {years}", answers, TARGET)
    assert report.passed is False
    assert any(i.type == "contradiction" for i in report.issues)


def test_weak_answers_not_ready():
    answers = StudentAnswers(
        current_education="BCA", why_this_field="I like it",
        career_goals_short_term="job", why_this_university="good uni",
        research_or_projects="app", work_experience="intern",
        academic_achievements="none really", unique_strengths="hard work",
        career_goals_long_term="big role", knowledge_gap="theory")
    report = completeness.analyze(answers, TARGET)
    assert report.is_ready is False and report.weak_fields


def test_template_no_filler_no_raw_select_options():
    answers = StudentAnswers(
        current_education="B.Tech Computer Science, VIT Vellore, 2025, CGPA 8.7/10",
        why_this_field="I became interested through a project I built",
        research_or_projects="I built an app used by 1,200 students; feedback rose from 18% to 41%.",
        why_this_university="The statistical machine learning sequence fills my theory gap.",
        career_goals_short_term="Data science / ML role in industry",
        career_goals_long_term="lead analytics for public-health programmes")
    text = generate_sop_fallback(TARGET, answers, UniversityInsights())["sop_text"]
    assert "My name is" not in text
    assert "elaborate on this further" not in text
    assert "In the short term, Data science" not in text
    assert "my goal is to work in a data science" in text
    assert "B.Tech Computer Science" in text


def test_template_usa_draft_expands_toward_target_without_inventing():
    """Regression: a full profile used to yield ~283/900 words + warning."""
    from src.backend.modules.sop.services.quality import (
        detect_cliches, language_scan)
    target = UniversityTarget("Northgate State University",
                              "MS Computer Science", "United States",
                              "Master's")
    answers = StudentAnswers(
        current_education="B.Tech Computer Science, VIT Vellore, 2025, CGPA 8.7/10",
        academic_achievements="Graduated in the top 10% of my class and won a departmental award for my final-year project.",
        why_this_field="I became interested through a project I built",
        why_this_university="The statistical machine learning sequence and the systems lab fill my theory gap.",
        research_or_projects="I built an app used by 1,200 students; feedback rose from 18% to 41%.",
        work_experience="I interned as a backend developer for six months, where I built REST APIs in Python.",
        knowledge_gap="I have practical building skills but limited formal training in statistical learning theory.",
        challenges_overcome="I balanced coursework with a part-time job and still maintained my grades.",
        unique_strengths="I am persistent when debugging and document my work carefully.",
        contribution="I can contribute peer mentoring and experience building student-facing tools.",
        extracurriculars="I led the coding club and organised hackathons.",
        career_goals_short_term="Data science / ML role in industry",
        career_goals_long_term="lead analytics for public-health programmes")
    out = generate_sop_fallback(target, answers, UniversityInsights())
    text = out["sop_text"]
    assert 700 <= len(text.split()) <= 900
    assert len(text.split("\n\n")) >= 6
    assert not any("against a ~900-word target" in p
                   for p in out["key_points"])
    # Student facts survive verbatim; nothing numeric is invented.
    for fact in ("VIT Vellore", "1,200 students", "18% to 41%",
                 "Northgate State University"):
        assert fact in text
    assert detect_cliches(text) == [] and language_scan(text) == []
    assert "elaborate on this further" not in text


def test_template_thin_profile_stays_short_and_warns():
    """Expansion must not pad a sparse profile up to target."""
    target = UniversityTarget("Northgate State University",
                              "MS Computer Science", "United States",
                              "Master's")
    answers = StudentAnswers(current_education="BCA",
                             why_this_field="I like it",
                             career_goals_short_term="job")
    out = generate_sop_fallback(target, answers, UniversityInsights())
    assert len(out["sop_text"].split()) < 450
    assert any("against a ~900-word target" in p
               for p in out["key_points"])
