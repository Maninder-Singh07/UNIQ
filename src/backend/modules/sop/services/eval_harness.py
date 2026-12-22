"""Offline SOP eval harness -- a measurable score, not a vibe.

Pattern borrowed from promptfoo (MIT) / DeepEval (Apache-2.0): a fixed
dataset of cases + deterministic assertions, run on every change.
Those frameworks were rejected as dependencies here (heavy install,
LLM-judge cost and flakiness); UniQ already has a deterministic critic
and fact-checker, so the harness scores with those plus hard rules.

Each case is scored out of 50:
  factcheck passes .................. 10
  no placeholders / meta filler ..... 5
  no banned cliches ................. 5
  university + course named ......... 5  (swap-test basics)
  specific evidence present ......... 5  (numbers / named projects)
  critic overall scaled ............. 10
  human-likeness (real-SOP calibrated) 10
Run:  python -m src.backend.modules.sop.services.eval_harness
"""
from __future__ import annotations

import re
from typing import Any, Dict, List

from ..domain.models import StudentAnswers, UniversityInsights, UniversityTarget
from .critic import assess
from .factcheck import check_facts
from .humanlike import analyze as humanlike_analyze
from .reader_checks import blind_reader_score
from .fallback import generate_sop_fallback

BANNED = (
    "since childhood", "from a very young age", "esteemed university",
    "dream university", "passion for technology", "in today's fast-paced",
    "i am writing to express my interest", "my name is",
)
PLACEHOLDER = re.compile(r"\[[^\]]{2,60}\]|lorem|todo|placeholder", re.I)


def score_sop(text: str, answers: StudentAnswers,
              target: UniversityTarget) -> Dict[str, Any]:
    text = text or ""
    low = text.lower()
    parts: Dict[str, float] = {}
    parts["factcheck"] = 10.0 if check_facts(text, answers, target).passed else 0.0
    parts["no_placeholders"] = 0.0 if PLACEHOLDER.search(text) else 5.0
    parts["no_cliches"] = 0.0 if any(b in low for b in BANNED) else 5.0
    named = (target.university_name.lower() in low) + \
            (target.course_name.lower() in low)
    parts["swap_test_named"] = 2.5 * named
    evidence_hits = len(re.findall(r"\b\d+(?:\.\d+)?\s*(?:%|students|users|ms|seconds|x)\b", low))
    parts["specific_evidence"] = min(5.0, 1.25 * evidence_hits)
    parts["critic"] = round(assess(text, target).overall / 10.0, 2) \
        if text.strip() else 0.0
    parts["human_likeness"] = round(humanlike_analyze(text).score / 10.0, 2) \
        if text.strip() else 0.0
    total = round(sum(parts.values()), 2)
    reader = blind_reader_score(text, answers, target) if text.strip() else {}
    return {"score": total, "out_of": 50, "parts": parts,
            "words": len(text.split()),
            "blind_reader": {k: reader.get(k) for k in
                             ("specificity", "truthfulness", "fit", "overall")},
            "unsupported_claims": reader.get("unsupported_claims", [])}


def _case(name: str, target: UniversityTarget,
          answers: StudentAnswers) -> Dict[str, Any]:
    out = generate_sop_fallback(target, answers, UniversityInsights())
    scored = score_sop(str(out.get("sop_text", "")), answers, target)
    return {"case": name, **scored}


def run_evals() -> Dict[str, Any]:
    """Fixed regression dataset. Template path only -- no LLM, no cost,
    deterministic, so a score drop always means a real regression."""
    rich = StudentAnswers(
        current_education="BCA, CGPA 7.98/10",
        academic_achievements="Built UniQ, a study-abroad platform used in "
                              "a pilot by 120 students",
        why_this_field="I became interested through a project I built",
        research_or_projects="Hostel mess app serving 1200 students; "
                             "feedback response rose from 18% to 41%",
        why_this_university="Its data systems lab matches my project work "
                            "on document verification pipelines",
        career_goals_short_term="Software engineering role in industry",
        knowledge_gap="I need formal training in distributed systems and "
                      "statistical learning to scale what I have built",
    )
    thin = StudentAnswers(current_education="BCA",
                          why_this_field="I like computers",
                          career_goals_short_term="job",
                          why_this_university="good university")
    cases = [
        _case("rich_melbourne",
              UniversityTarget("University of Melbourne",
                               "Master of Data Science", "Australia", "Master's"),
              rich),
        _case("rich_tum",
              UniversityTarget("Technical University of Munich",
                               "MSc Informatics", "Germany", "Master's"),
              rich),
        _case("thin_melbourne",
              UniversityTarget("University of Melbourne",
                               "Master of Data Science", "Australia", "Master's"),
              thin),
    ]
    mean = round(sum(c["score"] for c in cases) / len(cases), 2)
    return {"mean_score": mean, "out_of": 50, "cases": cases}


if __name__ == "__main__":
    import json
    print(json.dumps(run_evals(), indent=2))
