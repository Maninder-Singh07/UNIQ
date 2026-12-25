"""Regression tests for the SOP template fix-loop (25 Dec 2026 QA).

Defects covered: career-goals closing compressed out, degree casing
mangled (bTech/bSc), duplicated grade/%/honours facts, meta-instruction
leaks from answer fields, shared template fingerprints, and runs of
consecutive "I" sentence starts.
"""
import re

from src.backend.modules.sop.domain.models import (
    StudentAnswers, UniversityInsights, UniversityTarget)
from src.backend.modules.sop.services.fallback import generate_sop_fallback
from src.backend.modules.sop.services.fallback.expansion import (
    trim_to_word_budget)
from src.backend.modules.sop.services.fallback.generator import (
    _strip_meta_instructions)
from src.backend.modules.sop.services.fallback.reviser import (
    revise_sop_fallback)
from src.backend.modules.sop.utils.text import split_sentences

TARGET = UniversityTarget("University of Edinburgh", "MSc Data Science",
                          "United Kingdom", "Master's", 850)


def _rich_answers(**overrides):
    answers = dict(
        current_education=(
            "BSc (Hons) Statistics, University of Delhi, graduated 2023, "
            "78.4% overall. Dissertation on missing-data methods, "
            "marked 81%."),
        academic_achievements=(
            "78.4% overall with a clear upward trend: 71% in year 1, "
            "82% in final year. Dissertation 81%, second-highest mark "
            "in a cohort of 54."),
        why_this_field=(
            "My churn model scored 0.89 AUC in validation and then "
            "flagged the wrong customers in production because the "
            "training data excluded retention-called customers."),
        why_this_university=(
            "The Bayesian inference options connect directly to my "
            "dissertation on missing data."),
        research_or_projects=(
            "I rebuilt the churn model with propensity weighting; "
            "precision at the top decile rose from 31% to 47%. "
            "Specific fit to name and verify before use: the "
            "statistical methodology module."),
        work_experience=(
            "Data analyst for 2.4 years supporting 1.8 million "
            "subscribers. I own the weekly churn reporting in SQL "
            "and Python."),
        knowledge_gap=(
            "Bayesian inference beyond applied use and statistical "
            "learning theory."),
        unique_strengths=(
            "I ask where the data came from before I model it. "
            "I communicate uncertainty in plain language. "
            "I check readouts before they reach leadership. "
            "I document limitations without being asked."),
        career_goals_short_term=(
            "In the first 2-3 years after the MSc: a data scientist "
            "role working on experimentation. I want senior "
            "statisticians to learn from."),
        career_goals_long_term=(
            "In 7-10 years: lead data science for a public-interest "
            "organisation."),
        anything_else=(
            "UK-specific: one tailored statement, about 800 words. "
            "IELTS 7.5. Funding: savings; no scholarship claim. "
            "Do not force a return-to-India promise; the statement "
            "should not promise either as certain."),
    )
    answers.update(overrides)
    return StudentAnswers(**answers)


def _generate(answers=None, target=TARGET):
    return generate_sop_fallback(
        target, answers or _rich_answers(), UniversityInsights())["sop_text"]


# --- 1. Compression protects the career/close ending -------------------

def test_trim_keeps_closing_and_cuts_middle():
    body = [" ".join(f"Middle{i} sentence {j} with several plain words "
                      f"in it here." for j in range(12))
            for i in range(6)]
    closing = ("In the first 2-3 years after the MSc, my goal is a data "
               "scientist role. In 7-10 years, I aim to lead data "
               "science. That plan is the reason for applying.")
    trimmed = trim_to_word_budget(body + [closing], 220)
    text = "\n\n".join(trimmed)
    assert len(text.split()) <= 220
    assert trimmed[-1] == closing  # career paragraph kept whole
    assert "data scientist role" in text and "lead data science" in text
    assert len(trimmed) >= 4  # sections represented, not front-fill only


def test_trim_tiny_budget_keeps_opening_and_close():
    paras = ["Opening hook sentence with a specific problem in it. "
             "Second opening sentence follows here."] + [
        " ".join("Filler sentence number %d with words." % j
                 for j in range(10)) for _ in range(4)] + [
        "After graduating, my goal is a research role. Longer term, "
        "I aim to lead a team. The programme is where that plan starts."]
    trimmed = trim_to_word_budget(paras, 60)
    text = "\n\n".join(trimmed)
    assert len(text.split()) <= 60
    assert "my goal is a research role" in text
    assert "Opening hook" in text


def test_reviser_shorten_without_target_keeps_closing():
    sop = "\n\n".join(
        [f"Paragraph {i} about my preparation and work." for i in range(5)]
        + ["After graduating, my goal is a research role."])
    out = revise_sop_fallback(sop, [], "Make it shorter please")
    assert "my goal is a research role" in out["sop_text"]


def test_career_goals_present_and_grammatical_in_closing():
    text = _generate()
    closing = text.split("\n\n")[-1]
    assert "my goal is a data scientist role" in closing
    assert "I aim to lead data science" in closing
    assert "my goal is in the first" not in text
    assert "I aim to in" not in text


# --- 2. Degree casing ----------------------------------------------------

def test_degree_casing_preserved():
    text = _generate()
    assert "BSc (Hons) Statistics" in text
    assert "bSc" not in text
    text = _generate(_rich_answers(
        current_education="BTech in Computer Science, VIT Vellore, "
                          "graduated 2025 with CGPA 8.74/10."))
    assert "BTech in Computer Science" in text
    assert "bTech" not in text


# --- 3. Duplicated facts -------------------------------------------------

def test_duplicate_grade_facts_deduped_new_info_kept():
    text = _generate()
    assert text.count("78.4%") == 1
    assert text.count("81%") == 1
    # The new information riding in those sentences survives.
    assert "82% in final year" in text
    assert "econd-highest mark" in text


def test_duplicate_cgpa_and_honours_deduped():
    text = _generate(_rich_answers(
        current_education=(
            "BSc Computer Science, KNUST, graduated 2024, First Class "
            "Honours, CWA 74.8%."),
        academic_achievements=(
            "First Class Honours, CWA 74.8%, ranked 9th of 212 in "
            "Computer Science. CGPA 8.74/10, top 12% of the cohort. "
            "My CGPA was 8.74/10 overall.")))
    assert text.count("First Class Honours") == 1
    assert text.count("74.8%") == 1
    assert text.count("8.74") == 1
    assert "anked 9th of 212" in text
    assert "top 12%" in text


# --- 4. Meta-instruction leaks ------------------------------------------

def test_meta_instructions_stripped_clause_level():
    assert _strip_meta_instructions(
        "I wrote the sync layer; a teammate built the interface, and "
        "the statement must keep that credit split honest."
    ) == "I wrote the sync layer; a teammate built the interface."
    assert _strip_meta_instructions(
        "Specific fit to name and verify before use: graduate courses "
        "in distributed systems. Verify current lab names before "
        "naming any individual. I chose a thesis-based MSc."
    ) == ("Graduate courses in distributed systems. "
          "I chose a thesis-based MSc.")
    assert _strip_meta_instructions(
        "Whether I stay will follow the work. For the Canadian study "
        "plan, funding and ties must be stated separately; do not copy "
        "this paragraph into the visa letter unchanged."
    ) == "Whether I stay will follow the work."
    # First-person claims are the applicant's words, not instructions.
    assert "I do not claim it as one" in _strip_meta_instructions(
        "Presented at a workshop; not a ranked venue and I do not "
        "claim it as one.")


def test_no_meta_leaks_in_generated_draft():
    text = _generate()
    for leak in ("the statement must", "the statement should",
                 "verify before", "Specific fit to name",
                 "UK-specific", "about 800 words", "Funding:",
                 "Do not force", "no scholarship claim"):
        assert leak.lower() not in text.lower(), leak
    # Legitimate content behind the meta prefix is kept.
    assert "statistical methodology module" in text


# --- 5. Template fingerprints vary per applicant ------------------------

def test_transition_variants_differ_across_applicants():
    evidence_lines = set()
    closing_lines = set()
    for i in range(10):
        text = _generate(_rich_answers(
            why_this_field=f"Problem number {i} in my work showed me "
                           f"a specific failure mode {i} times.",
            research_or_projects=f"I built system {i} and measured "
                                 f"a {i + 3}% improvement."))
        paras = text.split("\n\n")
        evidence_lines.add(split_sentences(paras[2])[0])
        closing_lines.add(split_sentences(paras[-1])[-1])
    assert len(evidence_lines) >= 3
    assert len(closing_lines) >= 3


def test_generation_is_deterministic_for_same_applicant():
    assert _generate() == _generate()


# --- 6. Consecutive "I" starts -------------------------------------------

def test_max_two_consecutive_i_starts():
    text = _generate()
    run = max_run = 0
    for sentence in split_sentences(text.replace("\n\n", " ")):
        run = run + 1 if sentence.startswith(("I ", "I'")) else 0
        max_run = max(max_run, run)
    assert max_run <= 2
    assert not re.search(r"\bi (?:want|aim|have)\b", text)
