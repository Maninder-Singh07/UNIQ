"""
Deterministic, template-based SOP generation -- the no-API-key path.

Reconstructed around admissions evidence (Cornell/Berkeley SOP guidance):
the SOP is one argument -- focused direction, proven preparation, specific
programme fit, credible plan -- not an autobiography or CV in prose.

Structure (5-7 paragraphs):
  1. Opening: specific problem/moment from the student's own record +
     intended direction. Never "My name is...", never childhood clichés.
  2. Academic preparation: education + achievements, interpreted.
  3. Evidence: projects/research/work in the student's own words.
  4. Knowledge gap / why now (+ brief honest gap explanation if given).
  5. University fit: student's specific reasons; verified research signals
     only when live research actually ran. Swap-test safe.
  6. Goals + contribution + closing.

Hard rules:
  - Never invent a fact. Blank -> [bracketed placeholder] or omission.
  - Length comes from structured elaboration, not padding: each section
    may add argument sentences anchored to a fact the student actually
    supplied in that section (what it shows, why it matters for this
    programme, how it links to the stated gap/goals). No new achievements,
    numbers, institutions, or experiences are introduced, and a thin
    profile is expanded proportionally less -- it stays short and keeps
    its short-draft warning rather than being padded to target.
  - Select-option answers are mapped to grammatical prose, never pasted raw.
"""

from __future__ import annotations

import re
from typing import Dict, List, Optional

from ...domain.models import StudentAnswers, UniversityInsights, UniversityTarget
from ...utils.text import ensure_period, join_sentences, word_count
from ..rules import effective_word_target

_WHY_FIELD_PROSE = {
    "i enjoy solving technical problems":
        "I like problems that resist a first attempt. Breaking one into parts I can test, watching it fail, and fixing the part that broke -- that loop is the work I keep coming back to.",
    "i became interested through a project i built":
        "A project I built made this concrete for me. Theory stopped being exam material and started deciding whether the thing worked or not.",
    "i became interested through research":
        "Research changed how I think. Framing a question precisely enough that evidence can answer it is harder than it sounds, and I want to get good at it.",
    "a professional/internship experience influenced me":
        "Work showed me the gap. Classroom exercises end; real systems keep breaking in ways nobody planned for, and closing that gap is what I want to train for.",
    "a personal experience influenced me":
        "This stopped being theoretical for me after a personal experience I could not ignore. I have pursued it deliberately since.",
    "career opportunities attracted me":
        "Career scope drew me in first, honestly. The work itself is why I stayed.",
}

_GOAL_PROSE = {
    "software engineering role in industry":
        "work as a software engineer in industry",
    "data science / ml role in industry":
        "work in a data science / machine-learning role in industry",
    "continue to a phd": "continue to a PhD",
    "join or found a startup": "join or found a startup",
    "return to my current employer in a stronger role":
        "return to my current employer in a stronger role",
}


def _clean(value: Optional[str]) -> str:
    return (value or "").strip()


def _sentence(value: str) -> str:
    text = value.strip()
    if not text:
        return ""
    if text[0].islower():
        text = text[0].upper() + text[1:]
    return ensure_period(text)


def _fragment(value: str) -> str:
    text = value.strip().rstrip(".")
    if not text:
        return ""
    if re.match(r"^(I\b|[A-Z]{2,}\b|[A-Z]\.|[A-Z][a-z]+ [A-Z])", text):
        return text
    return text[0].lower() + text[1:]


_STOP={"the","a","an","and","of","for","my","i","in","to","as","with","is","am","are","was","were","on","at","by","from","that","this","it","its","me","we","our"}
def _tokens(t): return {w for w in re.findall(r"[a-z0-9]+",t.lower()) if w not in _STOP and len(w)>2}
def _is_dup(item, seen):
    it=_tokens(item)
    if not it: return True
    for prev in seen:
        pt=_tokens(prev)
        if pt and len(it & pt)/min(len(it),len(pt))>=0.55: return True
    return False
def _prose_items(raw, seen):
    """Resume-list -> prose. Split ';' items, drop duplicates of earlier
    sections, join remaining as one flowing sentence. Full sentences
    (with subject) pass through unchanged."""
    items=[i.strip().rstrip(".") for i in raw.split(";") if i.strip()]
    if len(items)<=1:
        return "" if _is_dup(raw,seen) else _sentence(raw)
    kept=[]
    for it in items:
        if _is_dup(it,seen+kept): continue
        kept.append(it)
    if not kept: return ""
    frags=[_fragment(k) for k in kept]
    if len(frags)==1: joined=frags[0]
    else: joined=", ".join(frags[:-1])+" and "+frags[-1]
    return _sentence("Alongside my coursework, I have "+joined) if re.match(r"^(built|completed|led|head|developed|designed|presented|won|earned|served|worked|created|founded|organised|organized)\b",frags[0],re.I) else _sentence("My record also includes "+joined)

def _why_field_prose(raw: str) -> str:
    head, _, detail = raw.partition("\n\n")
    mapped = _WHY_FIELD_PROSE.get(head.strip().lower().rstrip("."))
    parts = [mapped or _sentence(head)]
    if detail.strip():
        parts.append(_sentence(detail))
    return join_sentences(*parts)


def _goal_prose(raw: str) -> str:
    head, _, detail = raw.partition("\n\n")
    mapped = _GOAL_PROSE.get(head.strip().lower().rstrip("."))
    if mapped:
        base = f"my goal is to {mapped}"
    elif re.match(r"^(i|my)\b", head.strip(), re.IGNORECASE):
        base = _fragment(head)
    elif re.match(r"^(work|build|lead|join|found|become|pursue|continue|return|develop|research|teach)\b", head.strip(), re.I):
        base = f"my goal is to {_fragment(head)}"
    else:
        base = f"my goal is {_fragment(head)}"
    if detail.strip():
        base += f" — {_fragment(detail)}"
    return base


def generate_sop_fallback(
    target: UniversityTarget,
    answers: StudentAnswers,
    insights: UniversityInsights,
) -> Dict[str, object]:
    """Builds a complete SOP. Returns {"sop_text", "key_points"}."""
    uni = target.university_name
    course = target.course_name
    education = _clean(answers.current_education)
    achievements = _clean(answers.academic_achievements)
    why_field = _clean(answers.why_this_field)
    why_uni = _clean(answers.why_this_university)
    projects = _clean(answers.research_or_projects)
    work = _clean(answers.work_experience)
    if work.lower().rstrip(".") in {"none", "no", "n/a"}:
        work = ""
    gap = _clean(answers.knowledge_gap)
    gap_expl = _clean(answers.gap_explanation)
    challenge = _clean(answers.challenges_overcome)
    strengths = _clean(answers.unique_strengths)
    contribution = _clean(answers.contribution)
    extracurriculars = _clean(answers.extracurriculars)
    goals_short = _clean(answers.career_goals_short_term)
    goals_long = _clean(answers.career_goals_long_term)
    anything_else = _clean(answers.anything_else)

    # Each section is one paragraph. ``tail`` marks a closing sentence that
    # elaboration must be inserted before, so expansion never buries the
    # section's final line.
    sections: List[Dict[str, object]] = []

    def add(key: str, sentences: List[str], tail: bool = False) -> None:
        sections.append({"key": key, "sentences": list(sentences),
                         "tail": tail})

    opening = []
    if target.specific_prompt:
        opening.append(
            f'This statement responds to the prompt: "{ensure_period(target.specific_prompt)}"'
        )
    if why_field:
        opening.append(_why_field_prose(why_field))
    else:
        opening.append(
            f"[Open with the specific problem, project, or moment that made "
            f"{course} your direction — not a general claim of passion.]"
        )
    opening.append(
        f"I am applying to the {course} programme at {uni} to pursue it properly."
    )
    add("opening", opening, tail=True)

    prep = []
    if education:
        prep.append(f"My background is {_fragment(education)}.")
    else:
        prep.append("[Your degree, institution, year, and grade — the factual spine.]")
    if achievements:
        a=_prose_items(achievements,[projects,work])
        if a: prep.append(a)
    if gap_expl:
        prep.append(_sentence(gap_expl))
    add("prep", prep, tail=bool(gap_expl))

    if projects:
        add("projects", ["The work is the clearest evidence I have.",
                         _sentence(projects)])
    if work:
        add("work", [_sentence(work)])
    if not projects and not work:
        add("evidence", [
            "[Describe your strongest project, research, or internship: the "
            "problem, what you personally built or decided, what failed, and "
            "the measurable result. This paragraph carries the application.]"
        ])

    if challenge:
        if sections and sections[-1]["key"] in ("projects","work"):
            sections[-1]["sentences"].append(_sentence(challenge))  # type: ignore[attr-defined]
        else:
            add("challenge", [_sentence(challenge)])

    if gap:
        add("gap", [
            "It also showed me where my training runs out.",
            _sentence(gap),
            "Self-study has taken me this far. It will not take me further "
            "without structured depth, which is why I am applying now.",
        ])

    fit = []
    if why_uni:
        fit.append(_sentence(why_uni))
    else:
        fit.append(
            f"[Name 2-3 specific modules, labs, faculty, or program features "
            f"at {uni} and the gap each fills for you. If this paragraph "
            f"could be sent to another university unchanged, rewrite it.]"
        )
    if insights.used_live_research and (
        insights.values_and_mission or insights.admission_criteria
    ):
        signals = (insights.values_and_mission[:2]
                   or insights.admission_criteria[:2])
        fit.append(
            f"That matches {uni}'s emphasis on "
            f"{', '.join(s.lower() for s in signals)}, which matches how I "
            f"want to develop during the programme."
        )
    if insights.used_live_research and insights.notable_programs_or_faculty:
        named = ", ".join(insights.notable_programs_or_faculty[:2])
        fit.append(f"I am particularly interested in {named}.")
    add("fit", fit)

    suit = []
    if strengths:
        suit.append(_sentence(strengths))
    if contribution:
        suit.append(_sentence(contribution))
    if extracurriculars:
        e=_prose_items(extracurriculars,[achievements,work,projects,contribution])
        if e: suit.append(e)
    if anything_else and not re.match(r"^i am applying\b",anything_else,re.I):
        suit.append(_sentence(anything_else))
    if suit:
        add("suit", suit)

    closing = []
    if goals_short:
        closing.append(f"After graduating, {_goal_prose(goals_short)}.")
    else:
        closing.append("[Your exact first role and sector after graduating.]")
    if goals_long:
        gl=re.sub(r"^longer term,?\s*(i aim to\s*)?","",goals_long,flags=re.I)
        if re.match(r"^(i|my)\b", gl, re.IGNORECASE):
            closing.append(_sentence("Longer term, "+gl[0].lower()+gl[1:]))
        elif gl!=goals_long:
            closing.append(f"Longer term, I aim to {_fragment(gl)}.")
        elif gl==goals_long:
            closing.append(f"Longer term, I aim to {_fragment(goals_long)}.")
    closing.append(
        f"The {course} programme at {uni} is where that plan starts."
    )
    add("closing", closing, tail=True)

    word_target = effective_word_target(target, insights)
    facts = {
        "education": education, "achievements": achievements,
        "why_field": why_field, "why_uni": why_uni, "projects": projects,
        "work": work, "gap": gap, "gap_expl": gap_expl,
        "challenge": challenge, "strengths": strengths,
        "contribution": contribution, "extracurriculars": extracurriculars,
        "goals_short": goals_short, "goals_long": goals_long,
        "anything_else": anything_else,
    }
    expanded_by = _expand_sections(sections, target, facts, word_target)

    sop_text = "\n\n".join(
        join_sentences(*section["sentences"])  # type: ignore[arg-type]
        for section in sections
    )
    key_points = _build_key_points(
        target, insights, answers, word_count(sop_text), word_target
    )
    if expanded_by:
        key_points.insert(
            1,
            "The structure was expanded toward the word target using only "
            "your answers -- each added sentence argues from a fact you "
            "supplied. Where you can, replace that framing with concrete "
            "detail of your own (numbers, named modules, outcomes).",
        )
    return {"sop_text": sop_text, "key_points": key_points}


def _expand_sections(
    sections: List[Dict[str, object]],
    target: UniversityTarget,
    facts: Dict[str, str],
    word_target: int,
) -> int:
    """
    Grows the draft toward ~82% of the word target (e.g. ~740 of a
    900-word USA target), one anchored sentence at a time, round-robin
    across sections so every paragraph develops rather than one bloating.

    The aim scales with how much the student actually supplied: a profile
    with few or one-line answers gets proportionally less expansion and
    keeps its short-draft warning instead of being padded to length.
    Returns how many words were added.
    """
    filled = [v for v in facts.values() if v]
    student_words = sum(word_count(v) for v in filled)
    factor = min(1.0, len(filled) / 8, student_words / 100)
    desired = int(word_target * 0.82 * factor)
    if desired <= 0:
        return 0

    def total() -> int:
        return sum(
            word_count(join_sentences(*s["sentences"]))  # type: ignore[arg-type]
            for s in sections
        )

    start = total()
    if start >= desired:
        return 0

    pool = _elaboration_pool(target, facts)
    added = 0
    while total() < desired:
        progressed = False
        for section in sections:
            if total() >= desired:
                break
            queue = pool.get(str(section["key"]), [])
            if not queue:
                continue
            sentence = queue.pop(0)
            sentences = section["sentences"]  # type: ignore[assignment]
            if section["tail"] and len(sentences) > 1:
                sentences.insert(len(sentences) - 1, sentence)
            else:
                sentences.append(sentence)
            added += word_count(sentence)
            progressed = True
        if not progressed:
            break
    return added


def _elaboration_pool(
    target: UniversityTarget, facts: Dict[str, str]
) -> Dict[str, List[str]]:
    """
    Argument sentences per section, each gated on the student fact it
    argues from. They interpret, link, or state intent about supplied
    facts -- they never assert a new achievement, number, institution,
    or experience, and they avoid stock SOP clichés.
    """
    uni = target.university_name
    course = target.course_name
    pool: Dict[str, List[str]] = {}

    if facts["why_field"]:
        opening = [
            "That is the direction I want to train in seriously, rather "
            "than keep approaching from the side of other work.",
        ]
        if facts["projects"] or facts["work"]:
            opening.append(
                "What follows is the evidence I can stand behind: my "
                "preparation, the work I have already done, and the "
                f"specific training I still need from {course}."
            )
        opening.append(
            "I am not looking for a general credential. I am looking for "
            "the depth that turns the experience described below into "
            "reliable, independent work."
        )
        pool["opening"] = opening

    prep: List[str] = []
    if facts["education"]:
        prep.append(
            "That background gives me the foundation this programme "
            "assumes, and it also defines what I do not need to repeat."
        )
    if facts["achievements"]:
        prep.append(
            "I mention that record because it is checkable evidence, not "
            "because a grade or an award settles the question on its own."
        )
        prep.append(
            "Read plainly, it shows I have already worked at the level my "
            "previous institution set, and met it."
        )
    if facts["education"]:
        prep.append(
            "The step I am proposing now is a step up in depth, not a "
            "change of direction made on impulse."
        )
    if facts["gap_expl"]:
        prep.append(
            "I have stated that plainly because an admissions reader "
            "will see it anyway, and I would rather explain it than "
            "leave it to guesswork."
        )
    if prep:
        pool["prep"] = prep

    if facts["projects"]:
        projects = [
            "Work that has to survive contact with real use is a stricter "
            "test than an exercise with a known answer, and that is the "
            "standard I want to be held to.",
        ]
        if any(ch.isdigit() for ch in facts["projects"]):
            projects.append(
                "Where I have given numbers, they are there so the claim "
                "can be checked rather than taken on trust."
            )
        if facts["gap"]:
            projects.append(
                "It also showed me where my current methods stop being "
                "enough, which is the honest reason this application exists."
            )
        else:
            projects.append(
                "It also shaped the questions I now want to study at a "
                "level my current training does not reach."
            )
        projects.append(
            "I would rather be judged on that record, including its "
            "limits, than on adjectives about enthusiasm."
        )
        pool["projects"] = projects

    if facts["work"]:
        pool["work"] = [
            "Working to deadlines and standards set by other people "
            "changed what I count as finished.",
            "That discipline is part of what I will bring into graduate "
            "study, where nobody checks each step for you.",
            "It also separated the parts of the field I enjoy in theory "
            "from the parts I want to practise every day.",
        ]

    if facts["challenge"]:
        pool["challenge"] = [
            "I include that because graduate study will test the same "
            "capacity under a heavier load, and I have some evidence of "
            "how I respond.",
            "It was not a detour from my preparation. It is part of why "
            "I trust my own follow-through when a term gets difficult.",
        ]

    if facts["gap"]:
        pool["gap"] = [
            "That gap is specific enough to name, which is why a "
            "structured programme is the right remedy rather than more "
            "unstructured reading.",
            "I need sequence, feedback, and problems set by people who "
            "know where the subject goes next; those are hard to give "
            "yourself.",
            "Closing that gap is the academic centre of this "
            f"application, and it is how I will judge whether my time "
            f"in {course} has worked.",
        ]

    if facts["why_uni"]:
        fit = [
            "Each of those reasons answers a need I have already "
            "identified in my own training, which is why I have named "
            "them specifically.",
            "My plan is to use them in that spirit: take the training "
            "that closes my gap first, then build outward toward the "
            "work I describe below.",
            "A programme I could swap for any other without changing "
            "this paragraph would not be worth applying to, and that is "
            "not the case here.",
        ]
        if facts["goals_short"]:
            fit.append(
                f"That sequence is deliberate, because the training has "
                f"to be usable in the first role I take after {uni}, "
                "not only interesting while I am studying it."
            )
        pool["fit"] = fit

    suit: List[str] = []
    if facts["strengths"]:
        suit.append(
            "I state that as a working habit rather than a personality "
            "claim, because habits are what a cohort and a supervisor "
            "actually experience."
        )
    if facts["contribution"]:
        suit.append(
            "Contribution, to me, is not a promise to be impressive; it "
            "is showing up with something usable for the people working "
            "alongside me."
        )
    if facts["extracurriculars"]:
        suit.append(
            "That activity sits outside my coursework, but it is not "
            "separate from how I work with other people or how I "
            "organise my time."
        )
    if suit:
        suit.append(
            "None of that replaces academic preparation. It is the part "
            "of the record that shows how I will function once I am in "
            "the room."
        )
        pool["suit"] = suit

    closing: List[str] = []
    if facts["goals_short"]:
        closing.append(
            "That first step matters because it is where the training "
            "has to prove itself outside a classroom, on problems with "
            "real constraints."
        )
    if facts["goals_long"]:
        closing.append(
            "The longer aim gives the first step its direction, so the "
            "choices I make during the programme have a test to pass."
        )
    if closing:
        closing.append(
            f"If I am admitted, I will treat {uni} as a place to be "
            "corrected as much as taught, and I will measure the degree "
            "by what I can do at the end that I cannot do now."
        )
        closing.append(
            "That is the application I am making, and the standard I "
            "am asking to be judged against."
        )
        pool["closing"] = closing

    return pool


def _build_key_points(
    target: UniversityTarget,
    insights: UniversityInsights,
    answers: StudentAnswers,
    words: int,
    word_target: int,
) -> List[str]:
    points: List[str] = [
        "Replace every [bracketed placeholder] with your real details before submitting.",
        f"Swap test: if the {target.university_name} paragraph could be sent to another university unchanged, rewrite it with specific modules/labs/faculty.",
        "Every major claim needs evidence: a number, a named project, or a concrete outcome. Delete adjectives you cannot prove.",
    ]
    if words < word_target * 0.75:
        points.append(
            f"This draft is {words} words against a ~{word_target}-word target. "
            "Your answers do not yet carry enough detail to reach it honestly "
            "-- add real detail: project outcomes with numbers, relevant "
            "coursework, and specific program fit."
        )
    if not _clean(answers.why_this_university):
        points.append(
            "You have not named anything specific about this university yet — "
            "that is the single highest-impact fix. Check the program page for "
            "modules/labs/faculty and say what you will do with each."
        )
    if not _clean(answers.research_or_projects) and not _clean(answers.work_experience):
        points.append(
            "No project/work evidence was supplied. One experience explained "
            "deeply (problem, your role, outcome) beats a list of achievements."
        )
    if insights.detected_word_limit and insights.used_live_research:
        points.append(
            f"Research detected a possible official limit of about "
            f"{insights.detected_word_limit} words — verify it on the official page."
        )
    if insights.used_live_research and insights.admission_criteria:
        points.append(
            "This university appears to weigh: "
            + ", ".join(insights.admission_criteria)
            + " — make sure the draft visibly speaks to each that applies."
        )
    points.append(
        "Read it aloud and check you could defend every sentence in an interview."
    )
    return points
