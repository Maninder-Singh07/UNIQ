"""
Length adjustment for the offline engine: growing a thin draft toward a word
target, and trimming an over-long one.

The governing constraint is the project's core promise: **never fabricate a
fact about the student.** So "make it longer" cannot invent a new internship.
What it can honestly do is elaborate reflectively on what the student already
said, and -- if that isn't enough -- add whole paragraphs of honest, generic
reflection that make no specific factual claim at all.

All sentence/paragraph content below is reproduced verbatim from the original
implementation, since it is user-visible prose that was deliberately written.
"""

from __future__ import annotations

from typing import List, Optional, Tuple

from ...domain.models import UniversityTarget
from ...utils.text import (
    break_i_runs, split_sentences, truncate_at_sentence, word_count)

#: Tier-1 growth: at most one appended per existing paragraph, never repeating
#: a sentence already present in the draft.
ELABORATION_SENTENCES: List[str] = [
    "The reasoning behind that choice matters as much as the outcome, because it shows how I judge whether work is ready.",
    "A useful test for me is whether a claim can be checked by someone else, not whether it sounds impressive.",
    "That distinction between a surface claim and a defensible one is central to how I want to study next.",
    "It also sets a clear standard for the training I am asking for: method first, then judgement about when to use it.",
    "I want that standard applied to my own work, including where the honest answer is that I do not know yet.",
    "The point is not to present a finished record, but to show a direction that further training can genuinely deepen.",
    "That is why the next step needs structure and feedback, rather than more unstructured effort in the same direction.",
    "A reader should be able to see what I have done, what it does not yet prove, and what this programme would add.",
    "Keeping those three things separate is how I have tried to make this application honest.",
    "It leaves a specific question for graduate study to answer, instead of a general wish to improve.",
    "That question is worth stating plainly, because a vague gap rarely leads to the right training.",
    "The value of the example is in the decision it forces next, not in decorating the record.",
    "I would rather name the limit clearly than hide it behind broad language about enthusiasm.",
    "That limit is also what makes the choice of programme a practical decision rather than a preference.",
    "Specific evidence, honestly bounded, is the basis on which I am asking to be judged.",
    "That is the approach I intend to keep when the work becomes harder and the feedback more direct.",
    "It is a modest claim, but it is one I can defend, and that matters more than a larger claim I cannot.",
]

#: Tier-2 growth when the university/course names aren't available.
GENERIC_REFLECTION_PARAGRAPHS: List[str] = [
    (
        "I want to be upfront that a Statement of Purpose is meant to do more than list "
        "achievements -- it is meant to show how those achievements connect into something "
        "coherent. For me, that throughline has been a consistent pull toward problems that "
        "reward patience, rigor, and genuine curiosity in roughly equal measure. I do not "
        "think that pull is something I can fully capture in a résumé, which is part of why "
        "I am glad to have the space here to explain it directly."
    ),
    (
        "I also want to be transparent about where I am in this journey. I do not consider "
        "myself a finished product, and I do not think anyone applying to a program like this "
        "one should. What I can offer with confidence is genuine curiosity, a willingness to "
        "follow through on hard things even when they are not easy, and a clear, "
        "considered sense of why this particular next step matters to me right now -- not as "
        "an abstract idea, but as a decision I have thought through carefully."
    ),
    (
        "The more I reflect on this decision, the more convinced I become that it is the "
        "right next step. It is not simply about earning a further qualification -- it is "
        "about developing the depth of thinking, and the practical fluency, that a program "
        "like this is specifically built to provide. I say this having thought honestly about "
        "what will be expected of me, and having asked myself candidly whether I am ready to "
        "meet that expectation. I believe I am, and I would welcome the chance to prove it."
    ),
]

#: Below this allocation, a middle paragraph isn't worth keeping when
#: trimming -- it is cut entirely and its share goes to the others.
_MIN_TAIL_WORDS = 18


def reflection_paragraphs(target: Optional[UniversityTarget]) -> List[str]:
    """
    Tier-2 growth, personalized with the real university/course names when
    known. These never claim a new specific fact, achievement, or experience --
    they add honest reflection, which is what can legitimately close a large
    word-count gap.
    """
    if target is None:
        return list(GENERIC_REFLECTION_PARAGRAPHS)

    uni = target.university_name
    course = target.course_name
    return [
        (
            f"I want to be upfront that a Statement of Purpose is meant to do more than list "
            f"achievements -- it is meant to show how those achievements connect into something "
            f"coherent. For me, that throughline has been a consistent pull toward the kind of "
            f"problems {course} is built around: ones that reward patience, rigor, and genuine "
            f"curiosity in roughly equal measure. I do not think that pull is something I can "
            f"fully capture in a résumé, which is part of why I am glad to have the space here "
            f"to explain it directly."
        ),
        (
            f"I also want to be transparent about where I am in this journey. I do not consider "
            f"myself a finished product, and I do not think anyone applying to a program like "
            f"{course} at {uni} should. What I can offer with confidence is genuine curiosity, "
            f"a willingness to follow through on hard things even when they are not easy, "
            f"and a clear, considered sense of why this particular next step matters to me right "
            f"now -- not as an abstract idea, but as a decision I am making deliberately."
        ),
        (
            f"The more I think about this program, the more convinced I become that it is the "
            f"right next step. It is not simply about earning a further qualification -- it is "
            f"about developing the depth of thinking, and the practical fluency, that a program "
            f"like this is specifically built to provide. I say this having considered "
            f"what {course} at {uni} is meant to teach, and having asked myself honestly whether I am "
            f"ready to meet that expectation. I believe I am, and I would welcome the chance to "
            f"prove it."
        ),
        (
            "What I am asking for, plainly, is training that makes my judgement "
            "more reliable. Working hard on a problem in front of me is only part of it. "
            "The harder skill is choosing which problem is worth solving, "
            "recognising when an approach is failing early enough to change it, "
            "and explaining that decision to other people with evidence rather "
            "than confidence alone. Those are habits a serious programme can "
            "teach, and they are the habits I most want to leave with."
        ),
        (
            f"I have thought about timing as well as fit. Applying now, rather "
            f"than waiting, is deliberate: I want structured training while "
            f"the questions from my studies so far are still clear, and I "
            f"know where my understanding stops. {course} is the structured way to close that gap instead "
            f"of collecting disconnected short courses and hoping they add up "
            f"to the same depth. A coherent curriculum, assessed properly, is "
            f"what this stage of my education needs."
        ),
        (
            "I also know how I intend to work in a classroom. I will prepare before I "
            "arrive, ask questions when I do not understand, and write "
            "down decisions so that other people can check them later. None of "
            "that is glamorous, but group work and laboratory work depend on "
            "exactly those habits. Shared problems should be debugged together "
            "rather than left for someone else, and I intend to work that way."
        ),
        (
            f"There is a practical side to this decision too. The workload, the move, "
            f"and the cost of studying at {uni} all need ordinary scrutiny, "
            f"not just enthusiasm, because a decision this size should survive "
            f"that scrutiny. Treating those questions seriously is part of "
            f"committing to the programme fully, so that attention during the "
            f"degree can stay on the work itself."
        ),
        (
            "If I am admitted, my measure of success will not be a grade "
            "alone. It will be whether I can take an unfamiliar problem, "
            "break it into parts I can test, and produce a result another "
            "person can rely on and reproduce. That standard is stricter "
            "than passing, and it is the standard I want applied to my own work. "
            "Graduate training should raise that standard further, and I am "
            "ready to be held to it."
        ),
        (
            f"For these reasons, {course} at {uni} is not one option among "
            f"many for me. It is the specific next step that connects what I "
            f"have done so far with what I intend to do next, and I have "
            f"tried to explain that connection honestly rather than decorate "
            f"it. I would be grateful for the opportunity to study there, "
            f"and I will do the work that opportunity deserves."
        ),
    ]


def expand_paragraphs(
    paragraphs: List[str],
    target_words: Optional[int] = None,
    target: Optional[UniversityTarget] = None,
) -> Tuple[List[str], bool]:
    """
    Grows the draft toward `target_words` in two tiers, stopping as soon as the
    target is reached:

      1. At most one elaboration sentence appended per existing paragraph
         (never repeating a sentence already in the document).
      2. If that isn't enough, whole additional reflective paragraphs.

    Returns (paragraphs, hit_target). `hit_target=False` is not a bug -- it's
    the honest signal that the requested length can't be reached without
    inventing facts, and callers surface that to the student.
    """
    paragraphs = list(paragraphs)
    combined_text = " ".join(paragraphs)

    def current() -> int:
        return word_count(" ".join(paragraphs))

    # Tier 1: sentence-level elaboration on the student's own paragraphs.
    pool = [s for s in ELABORATION_SENTENCES if s not in combined_text]
    for i in range(len(paragraphs)):
        if not pool:
            break
        if target_words and current() >= target_words:
            return paragraphs, True
        paragraphs[i] = paragraphs[i] + " " + pool.pop(0)

    if not target_words:
        return paragraphs, True
    if current() >= target_words:
        return paragraphs, True

    # Tier 2: whole reflective paragraphs -- what makes a large jump (e.g.
    # ~150 words to 800+) achievable without fabricating anything.
    combined_text = " ".join(paragraphs)
    for extra in reflection_paragraphs(target):
        if current() >= target_words:
            return paragraphs, True
        if extra not in combined_text:
            # Insert before the closing paragraph: reflection appended
            # after the close buries the career ending and reads as
            # disconnected padding (thin-profile regression).
            if len(paragraphs) >= 2:
                paragraphs.insert(len(paragraphs) - 1, extra)
            else:
                paragraphs.append(extra)
            combined_text += " " + extra

    return paragraphs, current() >= target_words


def _trim_closing(paragraph: str, reserve: int) -> str:
    """Fit the closing paragraph into `reserve` words, keeping its first
    sentences (the career goals) and its final line."""
    if word_count(paragraph) <= reserve:
        return paragraph
    sentences = split_sentences(paragraph)
    if len(sentences) <= 1:
        return truncate_at_sentence(paragraph, reserve) or paragraph
    last = sentences[-1]
    kept: List[str] = []
    used = word_count(last)
    for sentence in sentences[:-1]:
        n = word_count(sentence)
        if used + n > reserve:
            break
        kept.append(sentence)
        used += n
    if not kept:
        return truncate_at_sentence(paragraph, reserve) or paragraph
    return " ".join(kept + [last])


def trim_to_word_budget(paragraphs: List[str], budget: int) -> List[str]:
    """
    Shortens the draft to at most `budget` words while preserving structure.

    The final paragraph (career goals + close) is reserved first and kept
    whole whenever it fits a sane share of the budget, and the opening
    paragraph is protected likewise; the middle is cut instead. Middle
    paragraphs share the remaining budget in proportion
    to their length, each cut at a sentence boundary, so every section
    stays represented rather than the draft simply stopping mid-way --
    the old front-to-back fill compressed the career-goals ending out
    entirely whenever a rich profile overshot the target.
    """
    if budget <= 0 or not paragraphs:
        return list(paragraphs)
    paras = [p.strip() for p in paragraphs if p and p.strip()]
    if not paras:
        return list(paragraphs)
    if word_count(" ".join(paras)) <= budget:
        return list(paragraphs)
    if len(paras) == 1:
        return [truncate_at_sentence(paras[0], budget) or paras[0]]

    closing = paras[-1]
    reserve = min(word_count(closing),
                  max(40, int(budget * 0.45)) if budget >= 80
                  else max(1, budget // 2))
    kept_closing = _trim_closing(closing, reserve)
    # The opening (hook + programme named) is protected too; only the
    # middle paragraphs share what is left.
    opening = paras[0]
    opening_cap = max(40, int(budget * 0.25)) if budget >= 80 else max(
        1, budget // 4)
    kept_opening = (opening if word_count(opening) <= opening_cap
                    else _trim_closing(opening, opening_cap))
    remaining = (budget - word_count(kept_closing)
                 - word_count(kept_opening))
    body = paras[1:-1]
    body_words = [word_count(p) for p in body]

    if not body or sum(body_words) <= remaining:
        kept_body = list(body) if remaining >= 0 else []
    elif remaining < 20 * len(body):
        # Too little room to represent every section: keep the opening
        # and the protected close, cut the middle entirely.
        kept_body = []
    else:
        total_body = sum(body_words)
        allocations = [int(remaining * n / total_body) for n in body_words]
        leftover = remaining - sum(allocations)
        order = sorted(range(len(body)),
                       key=lambda i: -(remaining * body_words[i] / total_body
                                       - allocations[i]))
        for i in order:
            if leftover <= 0:
                break
            if allocations[i] < body_words[i]:
                allocations[i] += 1
                leftover -= 1
        kept_map: dict = {}
        for i, (para, alloc) in enumerate(zip(body, allocations)):
            if alloc >= body_words[i]:
                kept_map[i] = para
            elif alloc >= _MIN_TAIL_WORDS or (i == 0 and alloc >= 15):
                partial = truncate_at_sentence(para, alloc)
                if partial:
                    kept_map[i] = partial
            # else: middle paragraph cut entirely.
        # Sentence-boundary cuts waste a few words per paragraph; add
        # back whole sentences that still fit, later sections first so
        # fit/suitability content is restored before early detail.
        unused = (budget - word_count(kept_closing)
                  - word_count(kept_opening)
                  - sum(word_count(p) for p in kept_map.values()))
        progressed = True
        while unused > 0 and progressed:
            progressed = False
            for i in range(len(body) - 1, -1, -1):
                if i not in kept_map:
                    continue
                for sentence in split_sentences(body[i]):
                    if sentence in kept_map[i]:
                        continue
                    n = word_count(sentence)
                    if n <= unused:
                        kept_map[i] = kept_map[i].rstrip() + " " + sentence
                        unused -= n
                        progressed = True
                        break
        kept_body = [kept_map[i] for i in sorted(kept_map)]

    return break_i_runs([kept_opening] + kept_body + [kept_closing])


def _answer_expansion_pool(answers, target) -> List[str]:
    """Argument sentences gated on facts the student actually supplied.

    Each sentence interprets or links a supplied answer; none asserts a
    new achievement, number, institution or experience, and none uses
    stock SOP/AI phrases. A thin profile therefore gets a small pool
    and stays short honestly; a rich profile gets enough to clear a
    700-word floor.
    """
    uni = target.university_name if target else "this university"
    course = target.course_name if target else "this programme"

    def has(key: str) -> bool:
        return bool((answers.get(key) or "").strip())

    pool: List[str] = []
    if has("why_this_field"):
        pool += [
            "That starting point still sets the test I apply to new work: "
            "does it solve a problem someone actually has, in a way that "
            "can be checked?",
            "It is also why I am choosing depth over breadth now. The "
            "questions I care about need method, not another survey of "
            "the field.",
        ]
    if has("current_education"):
        pool += [
            "My degree gave me the vocabulary for this subject. The "
            "projects and work since then taught me where that "
            "vocabulary stops being enough.",
            "I have tried to be exact about that boundary, because a "
            "programme chosen against a vague gap rarely closes it.",
        ]
    if has("academic_achievements"):
        pool.append(
            "Those results matter to me less as rankings than as proof "
            "that I can finish difficult assessed work to a deadline "
            "set by other people."
        )
    if has("research_or_projects"):
        pool += [
            "The part of that project I value most is where it can be "
            "checked against evidence, because measurement is a better "
            "test than assuming the design was right.",
            "It sets how I want to scope work next: a smaller first version, "
            "evidence early, and a number attached to any claim I make "
            "about improvement.",
            "I can explain each design choice in that work and what I "
            "would test differently now, which is the level of "
            "ownership I want to bring to graduate study.",
        ]
    if has("work_experience"):
        pool += [
            "Work is also where writing things down for the next person "
            "matters. A result nobody else can reproduce or maintain "
            "is only half finished.",
            "Documenting decisions while they are fresh is a habit I "
            "intend to keep in lab and group work on this programme.",
        ]
    if has("challenges_overcome"):
        pool.append(
            "I would rather show that setback and the fix than present "
            "a clean record, because the fix is where the learning "
            "actually happened."
        )
    if has("knowledge_gap"):
        pool += [
            "Naming that gap precisely took time. Earlier I would have "
            "asked for more of everything; now I know which training "
            "has to come first.",
            f"That order matters for how I will use {course}: core "
            "method first, then the applied work that depends on it.",
        ]
    if has("why_this_university"):
        pool += [
            f"Those details matter only where they answer my own gap, "
            f"rather than as features of {uni} collected because they "
            "sound impressive in a list.",
            "If a module or facility does not connect to work I have "
            "done or a goal I can state, it does not belong in this "
            "statement.",
        ]
    if has("unique_strengths"):
        pool.append(
            "That working style is unglamorous, but it is the reason "
            "other people can pick up my work and check it without "
            "starting again."
        )
    if has("contribution"):
        pool.append(
            "I expect to learn as much from the cohort as from the "
            "syllabus, and I intend to be useful in return in the "
            "same practical ways."
        )
    if has("extracurriculars"):
        pool.append(
            "Activities for other students also need planning around "
            "real attendance and real deadlines, not ideal ones."
        )
    if has("career_goals_short_term"):
        pool += [
            "That first role is deliberately specific. It is the "
            "setting where the training from this programme will be "
            "tested against real constraints soonest.",
            "I am not treating the degree as a pause before deciding. "
            "The decision is made; this programme is the preparation "
            "it requires.",
        ]
    if has("career_goals_long_term"):
        pool.append(
            "The longer aim may change shape as I learn more, and I "
            "am comfortable with that, provided the direction stays "
            "tied to work I can evidence."
        )
    if has("anything_else"):
        pool.append(
            "Keeping a commitment beyond assessed work would say more "
            "about follow-through than any single result on a transcript."
        )

    # Second ring: still gated per supplied field, so a rich profile
    # can clear the floor even from a very short first draft.
    if has("why_this_field"):
        pool.append(
            "Returning to that problem in different forms is how I will "
            "know the interest is in the work itself and not in a title."
        )
    if has("current_education"):
        pool.append(
            "That training is also the evidence I should use when planning "
            "module choices, rather than choosing by title alone."
        )
    if has("academic_achievements"):
        pool.append(
            "I do not rest the application on those marks. They show "
            "consistency; the project and work record shows direction."
        )
    if has("research_or_projects"):
        pool += [
            "Working on that project is the kind of evidence that changes "
            "how design choices should be judged, beyond reasoning "
            "alone at a desk.",
            "That experience sets the standard I want applied to my own "
            "claims: show the measurement, name the limit, and say "
            "what would change my mind.",
        ]
    if has("work_experience"):
        pool.append(
            "That kind of work rewards being slower to declare something "
            "finished and quicker to check the edge cases first."
        )
    if has("challenges_overcome"):
        pool.append(
            "Facing that challenge mattered, because a review process "
            "only helps if it changes how the next piece of work is "
            "designed, especially where other people's records are involved."
        )
    if has("knowledge_gap"):
        pool.append(
            "That gap is a training problem, not only a reading problem, "
            "which is why a taught programme is the right next step."
        )
    if has("why_this_university"):
        pool.append(
            "That match between my gap and this programme's "
            "structure is the whole basis of the application, and I "
            "have tried to state it without exaggeration."
        )
    if has("unique_strengths"):
        pool.append(
            "That is a strength I want to keep using, and I expect it "
            "to matter again in dissertation work."
        )
    if has("contribution"):
        pool.append(
            "Working with other people can also expose gaps in my own "
            "understanding faster than private study, and I value "
            "that correction."
        )
    if has("extracurriculars"):
        pool.append(
            "It also points to a skill worth practising: explaining "
            "technical ideas to people outside my own course, in "
            "plain language."
        )
    if has("career_goals_short_term"):
        pool.append(
            "I will judge the degree by whether it makes me "
            "trustworthy in that first role, on work where errors "
            "have a cost for real people."
        )
    if has("career_goals_long_term"):
        pool.append(
            "Leading work of that kind requires the deeper training "
            "first, which is why the order of these steps matters "
            "to me."
        )
    if has("anything_else"):
        pool.append(
            "Continuity matters here. Work that only exists for "
            "assessment rarely survives contact with real use, and "
            "I want mine to be judged by that stricter test."
        )
    return pool


def expand_from_answers(
    sop_text: str,
    answers,
    target: Optional[UniversityTarget] = None,
    floor_words: int = 700,
) -> str:
    """Grow a draft to at least ``floor_words`` using only supplied answers.

    Sentences are inserted round-robin into the middle paragraphs so
    the opening hook and the closing lines stay intact. Returns the
    text unchanged when the floor is already met or the answer pool
    runs out (thin profile: short and honest beats padded).
    """
    if word_count(sop_text) >= floor_words:
        return sop_text
    paragraphs = [p.strip() for p in sop_text.split("\n\n") if p.strip()]
    if not paragraphs:
        return sop_text
    pool = [s for s in _answer_expansion_pool(answers, target)
            if s not in sop_text]
    # Middle paragraphs only; a single-paragraph draft grows in place.
    slots = list(range(1, len(paragraphs) - 1)) or [len(paragraphs) - 1]
    idx = 0
    while pool and word_count("\n\n".join(paragraphs)) < floor_words:
        sentence = pool.pop(0)
        slot = slots[idx % len(slots)]
        paragraphs[slot] = paragraphs[slot].rstrip() + " " + sentence
        idx += 1
    if word_count("\n\n".join(paragraphs)) < floor_words:
        # Thin profile: honest reflection paragraphs (no invented facts)
        # close the gap. A complete SOP the student can edit beats a
        # stub every time; the thin-answer warning still tells them to
        # strengthen answers and regenerate.
        paragraphs, _hit = expand_paragraphs(
            paragraphs, target_words=floor_words, target=target)
    return "\n\n".join(paragraphs)
