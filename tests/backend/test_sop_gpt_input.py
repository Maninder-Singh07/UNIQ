"""GPT SOP input (22 Dec 2026): banned phrases, narrative architectures,
understated confidence, every-paragraph-new-information check."""
from src.backend.modules.sop.domain.models import StudentAnswers, UniversityTarget
from src.backend.modules.sop.prompts.generation import GENERATION_PROMPT_VERSION, SYSTEM_PROMPT
from src.backend.modules.sop.services.blueprint import (
    NARRATIVE_ARCHITECTURES, build_blueprint, choose_architecture)
from src.backend.modules.sop.services.humanlike import analyze
from src.backend.modules.sop.services.quality import language_scan

BASE = ("I built a queue system for the hostel mess in my third year. "
        "It failed on the first Monday. Orders doubled and the kitchen "
        "display froze. I rewrote the polling loop that night. "
        "Feedback rose from 18 percent to 41 percent in six weeks. "
        "The remaining problem is prediction, which I cannot yet model well. ")


def test_banned_phrases_flagged():
    text = BASE + ("This sits at the intersection of systems and people. "
                   "I firmly believe it created meaningful impact at a "
                   "prestigious institution, not only for students but "
                   "also for staff.")
    r = analyze(text)
    for phrase in ("at the intersection of", "firmly believe",
                   "meaningful impact", "prestigious institution",
                   "not only ... but also"):
        assert phrase in r.ai_phrase_hits, phrase
    assert language_scan(text)


def test_understated_confidence():
    r = analyze(BASE + "I am confident I am the perfect fit and an "
                       "ideal candidate, undoubtedly.")
    assert "i am confident" in r.overconfident_hits
    assert any("understated" in n for n in r.notes)


def test_redundant_paragraph_flagged_new_info_passes():
    para = ("The queue system reduced waiting time for hostel students "
            "during lunch hours because orders reached the kitchen display "
            "earlier and staff prepared meals in batches instead of single "
            "plates every few minutes throughout the busy afternoon period.")
    dup = analyze(BASE + "\n\n" + para + "\n\n" + para)
    assert dup.redundant_paragraphs == [3]
    fresh = analyze(BASE + "\n\n" + para + "\n\n"
                    "Next I want to study forecasting models for demand "
                    "spikes during examinations, festivals, and admission "
                    "weeks, using historical order logs, weather records, "
                    "timetable changes, and menu pricing experiments from "
                    "three campus canteens across two academic semesters.")
    assert fresh.redundant_paragraphs == []


def test_multiple_architectures_chosen_by_record():
    assert len(NARRATIVE_ARCHITECTURES) >= 5
    assert choose_architecture("phd_research", StudentAnswers()) == "research_question_arc"
    assert choose_architecture("masters_sop", StudentAnswers(
        work_experience="2 years support engineer",
        career_goals_short_term="ML engineer")) == "career_pivot_arc"
    assert choose_architecture("masters_sop", StudentAnswers(
        research_or_projects="built X")) == "project_arc"
    assert choose_architecture("masters_sop", StudentAnswers(
        contribution="runs coding club")) == "contribution_arc"
    target = UniversityTarget(university_name="U", course_name="MS CS")
    bp = build_blueprint(target, StudentAnswers(research_or_projects="built X"), None, 700)
    assert bp.architecture == "project_arc"
    assert bp.to_dict()["architecture"] == "project_arc"
    assert any("architecture" in n for n in bp.notes)


def test_prompt_carries_rules():
    assert GENERATION_PROMPT_VERSION == "4.4.0"
    for needle in ("at the intersection of", "not only ... but also",
                   "firmly believe", "meaningful impact",
                   "prestigious institution", "Understated confidence",
                   "Every paragraph must add new information",
                   "narrative architecture"):
        assert needle in SYSTEM_PROMPT, needle
