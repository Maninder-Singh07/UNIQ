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

import hashlib
import re
from typing import Dict, List, Optional

from ...domain.models import StudentAnswers, UniversityInsights, UniversityTarget
from ...utils.text import (
    break_i_runs, ensure_period, join_sentences, split_sentences,
    starts_with_acronym, word_count)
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


# Notes-to-self that students (or whoever prepared the intake) leave inside
# answer fields. They talk about the document, not the applicant, and must
# never reach the draft: "the statement must keep that credit split
# honest", "verify before use", "specific fit to name ...", funding/admin
# labels, word-count instructions. First-person claims ("I do not claim
# it as one") are the applicant's own words and are kept.
_META_PATTERNS = [re.compile(p, re.I) for p in (
    r"\b(?:the|this) (?:statement|essay|letter|draft|application) "
    r"(?:must|should|needs to|has to|ought to)\b",
    r"^\s*verify\b",
    r"\bverify\b[^.;]*\bbefore (?:use|using|naming)\b",
    r"\b(?:specific fit to name|to name and verify)\b",
    r"^\s*(?:do not|don't|avoid)\s+(?:force|copy|claim|promise|mention|"
    r"invent|include|state|name|use|write|say|present)\b",
    r"\bdo not copy (?:this|the) (?:paragraph|statement|text)\b",
    r"\bbelongs? in the (?:study plan|visa letter|cover letter)\b",
    r"\bmust match this story\b",
    r"\bmust be stated\b",
    r"^\s*for the [^,;]*\bstudy plan\b",
    r"\bfunding and ties\b",
    r"\bnot be invented\b",
    r"\bstate only what is documented\b",
    r"\bthis fixture\b",
    r"^\s*[A-Za-z]+-specific\s*:",
    r"\b(?:statement|letter|essay)\b[^.;]*\b~?[\d,]+\s*"
    r"(?:-\s*[\d,]+\s*)?words\b",
    r"\bno scholarship claim\b",
    r"\bno claim of a scholarship\b",
    r"\bnamed early\b",
    r"\bno childhood story\b",
    r"^\s*(?:funding|note|notes|todo|reminder)\s*:",
)]
_META_PREFIX = re.compile(
    r"^[^:]{0,80}?\b(?:specific fit to name(?: and verify)?|"
    r"to name and verify|verify before use)\b[^:]*:\s*", re.I)


def _is_meta_clause(clause: str) -> bool:
    return any(p.search(clause) for p in _META_PATTERNS)


def _strip_meta_instructions(value: str) -> str:
    """Remove note-to-self sentences/clauses from an answer field.

    Clause-level where possible: "I wrote the sync layer; a teammate
    built the interface, and the statement must keep that credit split
    honest" keeps the facts and drops only the instruction.
    """
    if not value:
        return value
    # Preserve blank-line structure: select-option answers carry their
    # detail after a blank line and callers split on it.
    chunks = [_strip_meta_chunk(c) for c in value.split("\n\n")]
    return "\n\n".join(c for c in chunks if c)


def _strip_meta_chunk(value: str) -> str:
    kept_sentences: List[str] = []
    for sentence in split_sentences(value):
        sentence = _META_PREFIX.sub("", sentence).strip()
        if not sentence:
            continue
        if sentence[0].islower():
            sentence = sentence[0].upper() + sentence[1:]
        kept_parts: List[str] = []
        for part in sentence.rstrip(".!?").split(";"):
            part = part.strip()
            if not part:
                continue
            if not _is_meta_clause(part):
                kept_parts.append(part)
                continue
            # Keep any non-meta sub-clause ("..., and the statement
            # should say so" drops only the second half).
            sub = [s.strip() for s in re.split(r",\s+(?:and|but)\s+", part)]
            kept_parts.extend(s for s in sub if s and not _is_meta_clause(s))
        if kept_parts:
            kept_sentences.append(ensure_period("; ".join(kept_parts)))
    return " ".join(kept_sentences)


def _clean_answer(value: Optional[str]) -> str:
    return _strip_meta_instructions(_clean(value))


def _variant(seed: str, salt: str, options: List[str]) -> str:
    """Deterministic transition variant: same applicant + university
    always gets the same wording; different applicants do not share
    identical template lines."""
    digest = hashlib.sha256(f"{salt}|{seed}".encode("utf-8")).hexdigest()
    return options[int(digest[:8], 16) % len(options)]


def _sentence(value: str) -> str:
    text = value.strip()
    if not text:
        return ""
    if text[0].islower():
        text = text[0].upper() + text[1:]
    return ensure_period(text)


_DEGREE_CASING = {
    "btech": "BTech", "mtech": "MTech", "bsc": "BSc", "msc": "MSc",
    "beng": "BEng", "meng": "MEng", "bcom": "BCom", "mcom": "MCom",
    "phd": "PhD", "mbbs": "MBBS", "bds": "BDS", "bba": "BBA",
    "mba": "MBA", "bca": "BCA", "mca": "MCA", "ba": "BA", "ma": "MA",
}


def _lower_first(text: str) -> str:
    """Lowercase the first letter unless it is "I" or an acronym/degree
    (BTech, BSc, PhD) whose casing carries meaning."""
    if not text:
        return text
    if text[0] == "I" and (len(text) == 1 or text[1] in " '"):
        return text
    if starts_with_acronym(text):
        return text
    return text[0].lower() + text[1:]


def _fragment(value: str) -> str:
    text = value.strip().rstrip(".")
    if not text:
        return ""
    first = re.split(r"[\s,;:()]+", text, maxsplit=1)[0]
    canonical = _DEGREE_CASING.get(first.lower().strip("."))
    if canonical:
        return canonical + text[len(first):]
    if re.match(r"^(I\b|[A-Z]{2,}\b|[A-Z]\.|[A-Z][a-z]+ [A-Z])", text):
        return text
    if starts_with_acronym(text):
        return text
    if first in {"University", "College", "Institute", "School"}:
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
    sections, join remaining as one flowing sentence. Multi-sentence
    prose passes through unchanged -- a semicolon inside real sentences
    is punctuation, not a list separator, and list-joining it mangles
    the student's sentences into one run-on."""
    if len(split_sentences(raw)) > 1:
        return "" if _is_dup(raw, seen) else _sentence(raw)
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


_GOAL_VERBS = (
    "work|build|lead|join|found|become|pursue|continue|return|develop|"
    "teach|hold|run|head|move|take|start|practise|practice|specialise|"
    "specialize|grow|set up")
_TIME_LEAD = re.compile(
    r"^((?:in|within|over)\s+[^:]{3,60}?|after graduating|longer term|"
    r"in the long term|in the short term)(?:\s*:\s*|,\s+|\s+-\s+)(.+)$",
    re.I)


def _goal_clause(rest: str) -> str:
    """A goal fragment as a clause: verb -> "I aim to ...", noun phrase
    -> "my goal is ...", first-person kept as written."""
    rest = rest.strip().rstrip(".")
    if re.match(r"^i\b", rest, re.I):
        return rest[0].upper() + rest[1:] if rest[0] == "i" else rest
    if re.match(r"^my\b", rest, re.I):
        return _lower_first(rest)
    if re.match(rf"^(?:{_GOAL_VERBS})\b", rest, re.I):
        return f"I aim to {_fragment(rest)}"
    return f"my goal is {_fragment(rest)}"


def _goal_sentences(raw: str, *, longer_term: bool = False) -> List[str]:
    """Career-goal answer -> closing sentences.

    Handles select options, verb/noun fragments, time-led goals ("In
    7-10 years: lead ...", "Within 2-3 years of graduating: a research
    engineer role ...") and multi-sentence answers, where only the
    first sentence is reframed and the rest stay the student's own.
    """
    head, _, detail = raw.partition("\n\n")
    mapped = _GOAL_PROSE.get(head.strip().lower().rstrip("."))
    prefix = "Longer term" if longer_term else "After graduating"
    if mapped:
        sentences = [f"{prefix}, my goal is to {mapped}."]
    else:
        parts = split_sentences(head.strip())
        if not parts:
            return []
        first = parts[0].rstrip(".")
        lead = _TIME_LEAD.match(first)
        if lead and (any(ch.isdigit() for ch in lead.group(1))
                     or "term" in lead.group(1).lower()
                     or "first" in lead.group(1).lower()
                     or "graduating" in lead.group(1).lower()):
            horizon = lead.group(1).strip()
            horizon = horizon[0].upper() + horizon[1:]
            sentences = [f"{horizon}, {_goal_clause(lead.group(2))}."]
        elif re.match(r"^(i|my)\b", first, re.I):
            sentences = [f"{prefix}, {_lower_first(first)}."]
        else:
            sentences = [f"{prefix}, {_goal_clause(first)}."]
        sentences.extend(_sentence(p) for p in parts[1:])
    if detail.strip():
        sentences.append(_sentence(detail))
    return [s for s in sentences if s]


# --- Dedupe: education and achievements routinely repeat the same grade
# ("CGPA 8.74/10" in both, "78.4% overall" + dissertation mark, "First
# Class Honours, CWA 74.8%"). The first mention stays; later mentions of
# the same fact are removed at clause level so the new information in
# that sentence (rank, trend, cohort) survives.
_GRADE_FACT = re.compile(
    r"\b(CGPA|SGPA|GPA|CWA)\s*(?:was|is|of|:|=)?\s*(\d+(?:\.\d+)?)"
    r"(?:\s*/\s*(\d+(?:\.\d+)?))?", re.I)
_PCT_FACT = re.compile(r"\b(\d+(?:\.\d+)?)\s*%")
_HONOURS_FACTS = ("first class honours", "first-class honours",
                  "first division", "summa cum laude",
                  "magna cum laude", "cum laude")


def _prep_facts(sentence: str) -> Dict[tuple, "re.Pattern[str]"]:
    """Fact key -> regex that removes that fact's mention."""
    facts: Dict[tuple, "re.Pattern[str]"] = {}
    for m in _GRADE_FACT.finditer(sentence):
        label, value, denom = m.group(1), m.group(2), m.group(3)
        facts[("grade", label.upper(), value)] = re.compile(
            rf"\b{label}\s*(?:was|is|of|:|=)?\s*{re.escape(value)}"
            + (rf"(?:\s*/\s*{re.escape(denom)})?" if denom else "")
            + r"\b", re.I)
    for m in _PCT_FACT.finditer(sentence):
        value = m.group(1)
        facts[("pct", value)] = re.compile(
            rf"\b{re.escape(value)}\s*%(?:\s+overall)?\b", re.I)
    lowered = sentence.lower()
    for phrase in _HONOURS_FACTS:
        if phrase in lowered:
            facts[("honours", phrase)] = re.compile(
                re.escape(phrase), re.I)
    return facts


def _content_tokens(text: str) -> set:
    return {w for w in re.findall(r"[a-z]+", text.lower())
            if len(w) >= 3 and w not in _STOP}


def _remove_duplicate_facts(sentence: str,
                            seen: Dict[tuple, List[set]]) -> str:
    """`seen` maps fact key -> token sets of sentences that stated it.
    A repeated percentage only counts as the same fact when it is a
    distinctive decimal (78.4%) or shares context words with the first
    mention ("Dissertation 81%") -- 82% as a paper mark and 82% as a
    final-year average are different facts."""
    facts = _prep_facts(sentence)
    if not any(k in seen for k in facts):
        return sentence
    clauses = re.split(r"\s*[,;]\s*", sentence.rstrip(".!?"))
    kept: List[str] = []
    for clause in clauses:
        clause_facts = _prep_facts(clause)
        clause_tokens = _content_tokens(clause)
        dup_here = []
        for key in clause_facts:
            if key not in seen:
                continue
            if key[0] == "pct" and "." not in str(key[1]) and not any(
                    clause_tokens & prev for prev in seen[key]):
                continue
            dup_here.append(key)
        duplicates = facts
        if not dup_here:
            if clause.strip():
                kept.append(clause.strip())
            continue
        if len(clause.split()) <= 6:
            continue  # short clause carrying only the repeated fact
        cleaned = clause
        for key in dup_here:
            cleaned = duplicates[key].sub("", cleaned)  # type: ignore[union-attr]
        cleaned = re.sub(r"\s{2,}", " ", cleaned).strip(" ,;")
        cleaned = re.sub(r"^and\s+", "", cleaned, flags=re.I)
        if len(cleaned.split()) >= 4:
            kept.append(cleaned)
    if not kept:
        return ""
    result = ", ".join(kept)
    if result and result[0].islower() and not starts_with_acronym(result):
        result = result[0].upper() + result[1:]
    return ensure_period(result)


def _dedupe_sections(sections: List[Dict[str, object]]) -> None:
    """In-place: split entries to sentences, drop exact duplicate
    sentences anywhere, and remove repeated grade/%/honours facts
    inside the preparation paragraph."""
    seen_sentences = set()
    seen_prep_facts: Dict[tuple, List[set]] = {}
    for section in sections:
        sentences: List[str] = []
        for entry in section["sentences"]:  # type: ignore[union-attr]
            sentences.extend(split_sentences(str(entry)))
        kept: List[str] = []
        for sentence in sentences:
            if section["key"] == "prep":
                sentence = _remove_duplicate_facts(sentence, seen_prep_facts)
                if not sentence:
                    continue
                for key in _prep_facts(sentence):
                    seen_prep_facts.setdefault(key, []).append(
                        _content_tokens(sentence))
            normalised = re.sub(r"[^a-z0-9 ]", "",
                                sentence.lower()).strip()
            if len(normalised.split()) >= 5:
                if normalised in seen_sentences:
                    continue
                seen_sentences.add(normalised)
            kept.append(sentence)
        section["sentences"] = kept


def generate_sop_fallback(
    target: UniversityTarget,
    answers: StudentAnswers,
    insights: UniversityInsights,
) -> Dict[str, object]:
    """Builds a complete SOP. Returns {"sop_text", "key_points"}."""
    uni = target.university_name
    course = target.course_name
    education = _clean_answer(answers.current_education)
    achievements = _clean_answer(answers.academic_achievements)
    why_field = _clean_answer(answers.why_this_field)
    why_uni = _clean_answer(answers.why_this_university)
    projects = _clean_answer(answers.research_or_projects)
    work = _clean_answer(answers.work_experience)
    if work.lower().rstrip(".") in {"none", "no", "n/a"}:
        work = ""
    gap = _clean_answer(answers.knowledge_gap)
    gap_expl = _clean_answer(answers.gap_explanation)
    challenge = _clean_answer(answers.challenges_overcome)
    strengths = _clean_answer(answers.unique_strengths)
    contribution = _clean_answer(answers.contribution)
    extracurriculars = _clean_answer(answers.extracurriculars)
    goals_short = _clean_answer(answers.career_goals_short_term)
    goals_long = _clean_answer(answers.career_goals_long_term)
    anything_else = _clean_answer(answers.anything_else)

    # Deterministic per-applicant seed for transition variants, so two
    # applicants to the same university do not share identical template
    # lines, while a re-run for the same applicant is stable.
    seed = "|".join([uni, course, education, why_field, projects, work,
                     goals_short, goals_long])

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
            f"{course} your direction, not a general claim of passion]"
        )
    opening.append(_variant(seed, "opening", [
        f"That is why I am applying to the {course} programme at {uni}.",
        f"The {course} programme at {uni} is where I want to pursue "
        "it properly.",
        f"Applying to {course} at {uni} is the deliberate next step "
        "that follows from it.",
        f"That direction is what the {course} programme at {uni} "
        "would let me pursue properly.",
    ]))
    add("opening", opening, tail=True)

    prep = []
    if education:
        prep.append(f"My background is {_fragment(education)}.")
    else:
        prep.append("[Your degree, institution, year, and grade, the factual spine]")
    if achievements:
        a=_prose_items(achievements,[projects,work])
        if a: prep.append(a)
    if gap_expl:
        prep.append(_sentence(gap_expl))
    add("prep", prep, tail=bool(gap_expl))

    evidence_intro = _variant(seed, "evidence", [
        "The work itself is the clearest evidence I can offer.",
        "What I have built and measured says more than any summary of it.",
        "That preparation is best judged by the work it produced.",
        "The record that follows is where those claims have to stand up.",
    ])
    if projects:
        add("projects", [evidence_intro, _sentence(projects)])
    if work:
        add("work", ([evidence_intro] if not projects else [])
            + [_sentence(work)])
    if not projects and not work:
        add("evidence", [
            "[Describe your strongest project, research, or internship, including the "
            "problem, what you personally built or decided, what failed, and "
            "the measurable result, because this paragraph carries the application]"
        ])

    if challenge:
        if sections and sections[-1]["key"] in ("projects","work"):
            sections[-1]["sentences"].append(_sentence(challenge))  # type: ignore[attr-defined]
        else:
            add("challenge", [_sentence(challenge)])

    if gap:
        add("gap", [
            _variant(seed, "gap-intro", [
                "The same work also showed me where my training runs out.",
                "There is a clear limit to what that experience taught me.",
                "What I cannot yet do is just as specific.",
                "That record has a boundary, and I have reached it.",
            ]),
            _sentence(gap),
            _variant(seed, "gap-tail", [
                "Self-study has taken me this far. It will not take me "
                "further without structured depth, which is why I am "
                "applying now.",
                "Reading alone will not close that gap. Structured "
                "training, feedback and sequence are what I need next.",
                "That is a training problem, not a reading problem. A "
                "structured programme is the honest remedy, and it is "
                "why I am applying now.",
            ]),
        ])

    fit = []
    if why_uni:
        fit.append(_sentence(why_uni))
    else:
        fit.append(
            f"[Name 2-3 specific modules, labs, faculty, or program features "
            f"at {uni} and the gap each fills for you, and rewrite this paragraph "
            f"if it could be sent to another university unchanged]"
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
        closing.extend(_goal_sentences(goals_short))
    else:
        closing.append("[Your exact first role and sector after graduating]")
    if goals_long:
        closing.extend(_goal_sentences(goals_long, longer_term=True))
    closing.append(_variant(seed, "closing", [
        f"The {course} programme at {uni} is where that plan starts.",
        f"That plan is the reason for applying to {course} at {uni}, "
        "and the standard I will hold the degree to.",
        f"{uni}'s {course} programme is the step that makes the rest "
        "of that plan credible.",
        f"Everything before this point leads to that application: "
        f"{course} at {uni}.",
    ]))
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
    _dedupe_sections(sections)
    expanded_by = _expand_sections(sections, target, facts, word_target)

    sop_text = "\n\n".join(break_i_runs([
        join_sentences(*section["sentences"])  # type: ignore[arg-type]
        for section in sections
    ]))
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
    Grows the draft toward ~92% of the word target (e.g. ~780 of an
    850-word target, inside the 700-1000 band), one anchored sentence
    at a time, round-robin
    across sections so every paragraph develops rather than one bloating.

    The aim scales with how much the student actually supplied: a profile
    with few or one-line answers gets proportionally less expansion and
    keeps its short-draft warning instead of being padded to length.
    Returns how many words were added.
    """
    filled = [v for v in facts.values() if v]
    student_words = sum(word_count(v) for v in filled)
    factor = min(1.0, len(filled) / 8, student_words / 100)
    desired = min(950, int(word_target * 0.92 * factor))
    # Word floor: a rich profile (factor 1) aiming at a 700+ target
    # must clear 700 words, not stop below the band.
    if factor >= 1.0 and word_target >= 700:
        desired = max(desired, 700)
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
    if not _clean_answer(answers.why_this_university):
        points.append(
            "You have not named anything specific about this university yet — "
            "that is the single highest-impact fix. Check the program page for "
            "modules/labs/faculty and say what you will do with each."
        )
    if not _clean_answer(answers.research_or_projects) and not _clean_answer(answers.work_experience):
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
