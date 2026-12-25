"""Claude SOP input: overlap, unsupported claims, blind reader."""
from src.backend.modules.sop.domain.models import StudentAnswers, UniversityTarget
from src.backend.modules.sop.prompts.generation import (
    GENERATION_PROMPT_VERSION, SYSTEM_PROMPT)
from src.backend.modules.sop.services.blueprint import build_blueprint
from src.backend.modules.sop.services.reader_checks import (
    blind_reader_score, overlap_check, unsupported_claims)

TARGET = UniversityTarget("University of Melbourne",
                          "Master of Data Science", "Australia", "Master's")
ANSWERS = StudentAnswers(
    current_education="BCA, CGPA 7.98/10",
    research_or_projects="Hostel mess app serving 1200 students; "
                         "feedback response rose from 18% to 41%",
    knowledge_gap="distributed systems and statistical learning")


def test_overlap_catches_6_to_8_word_verbatim_run():
    corpus = ["My project failed when the database locked under load "
              "and every request timed out badly."]
    draft = "It broke: the database locked under load and every request. Mine."
    out = overlap_check(draft, corpus)
    assert not out["clean"] and out["hits"][0]["words"] >= 6
    assert out["checked_against"] == 1


def test_overlap_clean_and_empty_corpus():
    assert overlap_check("Completely fresh wording here today now.",
                         ["Nothing alike in this reference text at all."])["clean"]
    assert overlap_check("Any draft text goes here.", []) == {
        "hits": [], "checked_against": 0, "clean": True}


def test_unsupported_claims_listed():
    draft = ("I studied at the University of Melbourne and won the "
             "National Robotics Championship with my team.")
    claims = unsupported_claims(draft, ANSWERS, TARGET)
    assert claims and all(c["type"] in ("unverifiable", "contradiction")
                          for c in claims)


def test_blind_reader_scores_and_faculty_background_link():
    connected = (
        "The mess app served 1200 students. Feedback rose from 18% to 41%. "
        "That failure raised the question I still cannot answer about "
        "distributed systems at scale.\n\n"
        "At the University of Melbourne, the Master of Data Science fits. "
        "Professor Smith works on distributed systems, the gap my mess app "
        "exposed when feedback data outgrew one server.")
    out = blind_reader_score(connected, ANSWERS, TARGET)
    assert out["fit"] >= 80 and out["faculty_mentions"] == 1
    assert out["theme_markers"] >= 1
    assert 0 <= out["specificity"] <= 100
    assert 0 <= out["truthfulness"] <= 100


def test_blind_reader_penalises_date_chronology_and_namedropping():
    chrono = (
        "In 2021 I started college. In 2022 I joined a club. "
        "In 2023 I did a course. Then I applied. After that I waited. "
        "University of Melbourne. Professor Jones is famous.")
    out = blind_reader_score(chrono, ANSWERS, TARGET)
    assert out["date_markers"] >= 4 and out["theme_markers"] == 0
    assert any("date, not theme" in n for n in out["notes"])


def test_prompt_and_blueprint_carry_claude_rules():
    assert GENERATION_PROMPT_VERSION == "4.5.0"
    assert "Theme-linked, not date-linked" in SYSTEM_PROMPT
    assert "no shared run of 6 or more" in SYSTEM_PROMPT
    bp = build_blueprint(TARGET, ANSWERS, None, 700)
    assert any("Theme-linked" in n for n in bp.notes)
    assert any("connect in the same paragraph" in n for n in bp.notes)
