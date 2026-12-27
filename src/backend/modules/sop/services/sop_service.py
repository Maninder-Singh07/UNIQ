"""
SOPService -- the single entry point for SOP generation and revision.

This is the seam the University Agent integrates against. Everything above it
(FastAPI routers, DTOs) is transport; everything below it (research, LLM,
fallback engine) is implementation detail. A future worker, CLI, or gRPC layer
should call this class and nothing deeper.

Orchestration is deliberately simple and always terminates in a usable result:

    research (optional, best-effort)
        -> try AI generation
        -> on failure or no key, template generation
        -> attach quality report + completeness report

The service is stateless. It stores nothing and owns no database: the
University Agent is the system of record for student profiles and saved SOPs.
"""

from __future__ import annotations

import time
from concurrent.futures import ThreadPoolExecutor, TimeoutError as FutureTimeout
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, List, Optional

if TYPE_CHECKING:  # pragma: no cover
    # Imported for type hints only. Keeping this out of runtime imports means
    # the whole services package stays importable with the stdlib alone --
    # SOPService just needs an object with the right attributes (duck typing),
    # which is also what makes it unit-testable without pydantic installed.
    from ..config.settings import Settings

from ..domain.models import SOPDraft, StudentAnswers, UniversityInsights, UniversityTarget
from ..utils.logging import get_logger
from ..utils.text import split_paragraphs, word_count
from . import ai_policy as ai_policy_service
from . import completeness as completeness_service
from . import faculty_papers as faculty_service
from . import voice_profile as voice_service
from . import critic as critic_service
from . import evidence as evidence_service
from . import factcheck as factcheck_service
from . import interview as interview_service
from . import ledger as ledger_service
from . import knowledge
from . import quality as quality_service
from . import research as research_service
from .blueprint import Blueprint, build_blueprint
from .completeness import CompletenessReport
from .fallback import generate_sop_fallback, revise_sop_fallback
from .fallback.expansion import (
    expand_from_answers,
    expand_paragraphs,
    trim_to_word_budget,
)
from .llm import (
    FailoverLLMClient,
    LLMClient,
    draft_floor_words,
    fix_unsupported_claims_with_llm,
    generate_sop_with_llm,
    llm_deadline,
    revise_sop_with_llm,
)
from .quality import QualityReport
from .rules import (
    DISCLAIMER,
    clamp_demo_word_target,
    effective_word_target,
    missing_substance_fields,
)
from .versions import VersionStore

logger = get_logger(__name__)


@dataclass
class GenerationOptions:
    """Per-request switches. Defaults come from settings when not overridden."""

    research: Optional[bool] = None
    allow_ai: bool = True
    # Opt-in enrichment (free, keyless; off by default so existing callers
    # see no latency/behaviour change):
    faculty_enrichment: bool = False
    # Student's own writing sample for voice matching. Aggregated into
    # stylometric targets only -- never stored or sent to the LLM raw.
    writing_sample: Optional[str] = None
    # Anonymised demo mode (real gate closed, demo gate on): identity
    # stripped, word target clamped 700-1000, core-answer substance
    # required, and nothing is ever saved to disk. Set by the router
    # from the gate state; never accepted from the client.
    anonymised_demo: bool = False
    # Student-approved outline + tone from the outline step. Validated
    # against allow-lists at the API edge; wired into the generation
    # prompt (previously sent inside `insights` and silently dropped,
    # which also disabled live research).
    tone: Optional[str] = None
    outline_sections: Optional[List[str]] = None
    # Injectable for tests/offline; production uses the stdlib transport.
    faculty_transport: object = None

    def research_enabled(self, settings: "Settings") -> bool:
        if self.research is None:
            return settings.research_enabled
        return self.research and settings.research_enabled


@dataclass
class SOPOutcome:
    """Everything a caller needs after a generate or revise call."""

    draft: SOPDraft
    disclaimer: str
    insights: UniversityInsights
    quality: QualityReport
    completeness: Optional[CompletenessReport] = None
    word_target: Optional[int] = None
    model: Optional[str] = None
    provider: Optional[str] = None
    warnings: List[str] = field(default_factory=list)
    # Structured research state for the UI -- students see a clean verification
    # tag keyed off this, never the raw failure reason.
    research_status: str = "not_run"
    # Agent-2 intelligence layer:
    blueprint: Optional[Blueprint] = None
    critic_report: Optional[critic_service.CriticReport] = None
    fact_check: Optional[factcheck_service.FactCheckReport] = None
    evidence_ledger: Optional[dict] = None
    saved_version: Optional[dict] = None
    # Elevation layer (all optional/additive):
    faculty_fit: Optional[dict] = None
    voice_profile: Optional[dict] = None
    voice_match: Optional[dict] = None
    ai_policy: Optional[dict] = None
    # Developer diagnostics; populated only when settings.debug is on.
    debug_diagnostics: Optional[dict] = None


class SOPService:
    """Stateless orchestrator. Safe to construct per request or share."""

    def __init__(self, settings: "Settings", llm_client: Optional[LLMClient] = None) -> None:
        self._settings = settings
        # getattr: settings is duck-typed (tests pass a SimpleNamespace
        # stub without the failover fields; absence means single-provider).
        providers = getattr(settings, "llm_providers", None) or []
        if llm_client is not None:
            self._llm = llm_client
        elif len(providers) >= 2:
            # Several keys configured: fail over across providers, first
            # working one wins; template only after all of them fail.
            # SDK retries off per provider -- failover is the retry.
            attempt_timeout = getattr(
                settings, "llm_attempt_timeout_seconds", 10.0)
            self._llm = FailoverLLMClient(
                providers=[
                    (p.name, LLMClient(
                        api_key=p.api_key,
                        model=p.model,
                        base_url=p.base_url,
                        timeout=attempt_timeout,
                        max_retries=0,
                    ))
                    for p in providers
                ],
                attempt_timeout_seconds=attempt_timeout,
                total_budget_seconds=getattr(
                    settings, "llm_request_budget_seconds", 24.0),
                max_attempts=getattr(
                    settings, "llm_max_provider_attempts", 4),
                cooldown_seconds=getattr(
                    settings, "llm_provider_cooldown_seconds", 90.0),
            )
        else:
            # Zero or one provider: exactly the pre-failover behaviour.
            self._llm = LLMClient(
                api_key=settings.llm_provider[0],
                model=settings.llm_provider[2],
                base_url=settings.llm_provider[1],
                timeout=settings.llm_timeout_seconds,
                max_retries=settings.llm_max_retries,
            )

    # ------------------------------------------------------------------
    # Read-only helpers
    # ------------------------------------------------------------------
    def check_completeness(
        self,
        answers: StudentAnswers,
        target: Optional[UniversityTarget] = None,
        include_optional_questions: bool = False,
    ) -> CompletenessReport:
        """Fast, dependency-free: no research, no LLM, no network."""
        return completeness_service.analyze(
            answers, target, include_optional_questions=include_optional_questions
        )

    def assess_quality(
        self, sop_text: str, target_word_count: Optional[int] = None
    ) -> QualityReport:
        """Re-checks any draft, including one the student hand-edited."""
        return quality_service.assess(sop_text, target_word_count)

    def research(
        self, target: UniversityTarget, enabled: bool = True
    ) -> UniversityInsights:
        settings = self._settings
        return research_service.research_university(
            target,
            max_pages=settings.research_max_pages,
            page_timeout=settings.research_page_timeout_seconds,
            max_results_per_query=settings.research_max_results_per_query,
            enabled=enabled,
        )

    # ------------------------------------------------------------------
    # Generation
    # ------------------------------------------------------------------
    def generate(
        self,
        target: UniversityTarget,
        answers: StudentAnswers,
        options: Optional[GenerationOptions] = None,
        insights: Optional[UniversityInsights] = None,
    ) -> SOPOutcome:
        # One LLM deadline spans generation + critic revisions + fact-fix
        # so failover attempts across all passes stay inside the
        # frontend's 120s limit. No-op for a single provider, whose
        # timeout/retries are unchanged.
        with llm_deadline(getattr(self._settings, "llm_request_budget_seconds", 24.0)):
            return self._generate(target, answers, options, insights)

    def _generate(
        self,
        target: UniversityTarget,
        answers: StudentAnswers,
        options: Optional[GenerationOptions] = None,
        insights: Optional[UniversityInsights] = None,
    ) -> SOPOutcome:
        """
        Produces a complete SOP.

        `insights` may be supplied to skip live research entirely -- useful when
        the University Agent already holds researched data about the university
        from its own recommendation pipeline.
        """
        options = options or GenerationOptions()
        settings = self._settings
        warnings: List[str] = []

        if options.anonymised_demo:
            # Defence in depth behind the router: demo generation is
            # anonymised, substance-gated and length-clamped even if a
            # future caller forgets to enforce it at the edge.
            answers.full_name = None
            options.writing_sample = None
            target.target_word_count = clamp_demo_word_target(
                target.target_word_count)
            missing = missing_substance_fields(answers)
            if missing:
                warnings.append(
                    "Thin answers (" + ", ".join(missing) + "): draft "
                    "built only from given facts; strengthen those "
                    "answers and regenerate.")

        # Hard shared latency budget: live research + faculty enrichment run
        # in parallel and are abandoned after 4s total (draft still ships).
        # Slow scraping must never hang the request / kill the proxy socket.
        _deadline = time.monotonic() + 4.0
        _faculty_future = None
        _pool = ThreadPoolExecutor(max_workers=2)
        if options.faculty_enrichment:
            _faculty_future = _pool.submit(
                faculty_service.lookup_faculty,
                target.university_name, target.course_name,
                student_texts=[answers.knowledge_gap,
                               answers.research_or_projects,
                               answers.why_this_field,
                               answers.why_this_university],
                transport=options.faculty_transport,
            )
        if insights is None:
            if options.research_enabled(settings):
                _rf = _pool.submit(self.research, target, True)
                try:
                    insights = _rf.result(
                        timeout=max(0.1, _deadline - time.monotonic()))
                except Exception:
                    insights = UniversityInsights()
                    insights.research_status = "timeout"
                    insights.research_notes = "Research exceeded 4s budget; skipped."
            else:
                insights = self.research(target, enabled=False)
        # Research failure is a normal, handled state: the SOP continues with
        # what is already known. The raw reason stays in logs; the UI gets
        # `research_status` and renders its own clean message.
        if not insights.used_live_research:
            logger.info(
                "sop_generated_without_live_research",
                extra={"status": insights.research_status, "university": target.university_name},
            )

        word_target = effective_word_target(
            target, insights, default=settings.default_word_target
        )

        # Agent-2 pipeline: strategy + evidence BEFORE writing.
        blueprint = build_blueprint(target, answers, insights, word_target)
        evidence = evidence_service.extract_evidence(answers)

        # Elevation layer: verified faculty-paper fit + voice profile.
        # Both opt-in, best-effort, and never fatal to generation.
        extra_blocks: List[str] = []
        faculty_result = None
        if options.faculty_enrichment and _faculty_future is not None:
            try:
                faculty_result = _faculty_future.result(
                    timeout=max(0.1, _deadline - time.monotonic()))
            except Exception:
                faculty_result = None
                warnings.append("Faculty lookup timed out; draft generated without it.")
        _pool.shutdown(wait=False)
        if faculty_result is not None:
            faculty_service.enrich_insights(insights, faculty_result)
            block = faculty_service.format_fit_context(faculty_result)
            if block:
                extra_blocks.append(block)
            elif faculty_result.notes:
                warnings.append(faculty_result.notes)
        voice = voice_service.extract_voice_profile(options.writing_sample)
        voice_block = voice_service.format_voice_context(voice)
        if voice_block:
            extra_blocks.append(voice_block)
        elif options.writing_sample:
            warnings.append(
                "Your writing sample was too short to measure your voice "
                "(add 200+ words of your own writing for voice matching).")
        # AI-use policy: many universities prohibit AI-drafted statements
        # or require disclosure -- say so before the student submits.
        policy = ai_policy_service.policy_for(target.university_name)
        warnings.append(ai_policy_service.policy_warning(
            target.university_name))

        draft = self._generate_draft(
            target, answers, insights, options, warnings,
            blueprint=blueprint, evidence=evidence,
            word_target=word_target, extra_context_blocks=extra_blocks,
        )

        # Critic -> targeted revision loop (AI mode only; template drafts get
        # a critique so the student still sees weaknesses).
        critic_report = self._critique_and_improve(
            draft, target, answers, evidence, options,
            word_target=word_target,
        )

        # Word floor: a 700+ target must not ship a stub. One expand
        # pass -- AI revise when available, else template expansion
        # anchored to the student's own answers (never invented facts).
        self._expand_to_word_floor(
            draft, target, answers, options, word_target, warnings)

        # Language QA (stage 2): deterministic scan catches grammar red flags
        # and AI filler the model may have introduced despite the prompt rules
        # (stage 1). Warnings are student-safe by construction.
        warnings.extend(quality_service.language_scan(draft.sop_text))

        # Word-limit gate: deterministic last-resort compression when the
        # draft badly overshoots the resolved target.
        if word_count(draft.sop_text) > max(int(word_target * 1.15), 100):
            trimmed = "\n\n".join(
                trim_to_word_budget(split_paragraphs(draft.sop_text), word_target)
            )
            if trimmed and len(trimmed.split()) < word_count(draft.sop_text):
                draft.sop_text = trimmed
                warnings.append(
                    f"The draft was automatically compressed to ~{word_target} words "
                    "to respect the length requirement -- review the ending for flow."
                )

        if word_count(draft.sop_text) < word_target * 0.6:
            warnings.append(
                f"This draft is {word_count(draft.sop_text)} words against a "
                f"~{word_target}-word target for this destination. It is built "
                "only from what you provided -- add specific projects, numbers "
                "and program details in your answers to reach the target "
                "without padding."
            )

        fact_report = factcheck_service.check_facts(
            draft.sop_text, answers, target,
            verified_entities=set(insights.verified_entities),
        )
        # D3 fact pass: unsupported claims are stripped by a targeted rewrite
        # when AI is available; otherwise they are simply excluded from the
        # student UI and kept in the internal report (and debug diagnostics).
        if fact_report.issues and options.allow_ai:
            fixed = self._strip_unsupported_claims(
                draft, answers, target, fact_report,
                min_words=draft_floor_words(word_target),
            )
            if fixed is not None:
                draft = fixed
                fact_report = factcheck_service.check_facts(
                    draft.sop_text, answers, target,
                    verified_entities=set(insights.verified_entities),
                )
        if fact_report.issues:
            logger.info(
                "sop_factcheck_issues",
                extra={
                    "count": len(fact_report.issues),
                    "types": sorted({i.type for i in fact_report.issues}),
                },
            )

        # Complete-draft guarantee: invented names are stripped
        # deterministically (not just warned about), fragment
        # paragraphs are cleaned into prose, and a draft still under
        # the floor is replaced by a full-length template SOP built
        # from the student's answers. A stub never ships as the draft.
        draft = self._ensure_complete_draft(
            draft, target, answers, insights, word_target, warnings)
        # Connected paragraphs even when grounding passes first time
        # (AI drafts with 10+ short paragraphs, placeholder punctuation).
        draft.sop_text = factcheck_service.clean_fragment_paragraphs(
            draft.sop_text)
        fact_report = factcheck_service.check_facts(
            draft.sop_text, answers, target,
            verified_entities=set(insights.verified_entities),
        )
        # Evidence ledger: every final sentence traced to a defendable
        # source; unsupported material claims flagged, never hidden.
        # Grounding enforcement (not warning-only): unsupported
        # sentences -- invented projects, conflicting percentages --
        # are removed deterministically, the draft is topped up only
        # from the student's own answers, and if it still fails or
        # falls under the floor the grounded template replaces it.
        # A draft that fails the ledger never ships as-is.
        draft, ledger = self._enforce_grounding(
            draft, target, answers, insights, word_target, warnings)

        saved_version = None
        completeness_now = self.check_completeness(answers, target)
        # Never persist a placeholder shell: blocked target, or required
        # answers missing (empty profile -> bracketed placeholders only).
        store = (
            self._version_store()
            if completeness_now.can_generate
            and not completeness_now.missing_required
            and not options.anonymised_demo
            else None
        )
        if store is not None:
            try:
                meta = store.save(
                    student_name=answers.full_name,
                    university_name=target.university_name,
                    course_name=target.course_name,
                    sop_text=draft.sop_text,
                    key_points=draft.key_points,
                    instruction=None,
                    overall_score=critic_report.overall if critic_report else None,
                    generated_with_ai=draft.generated_with_ai,
                )
                saved_version = meta.to_dict()
            except Exception as exc:  # noqa: BLE001 - storage must never break output
                logger.warning("sop_version_save_failed", extra={"error": str(exc)})

        logger.info(
            "sop_generated",
            extra={
                "university": target.university_name,
                "course": target.course_name,
                "generated_with_ai": draft.generated_with_ai,
                "word_count": draft.word_count,
                "word_target": word_target,
                "used_live_research": insights.used_live_research,
                "critic_overall": critic_report.overall if critic_report else None,
                "fact_check_passed": fact_report.passed,
            },
        )

        return SOPOutcome(
            draft=draft,
            disclaimer=DISCLAIMER,
            insights=insights,
            quality=quality_service.assess(draft.sop_text, target.target_word_count),
            completeness=completeness_now,
            word_target=word_target,
            research_status=insights.research_status,
            model=draft.model,
            provider=draft.provider,
            warnings=warnings,
            blueprint=blueprint,
            critic_report=critic_report,
            fact_check=fact_report,
            evidence_ledger=ledger.to_dict(),
            saved_version=saved_version,
            faculty_fit=(faculty_result.to_dict()
                         if faculty_result is not None else None),
            voice_profile=(voice.to_dict()
                           if options.writing_sample else None),
            voice_match=(voice_service.style_match(voice, draft.sop_text)
                         if voice_block else None),
            ai_policy=policy,
            debug_diagnostics=(
                {
                    "research_notes": insights.research_notes,
                    "source_urls": list(insights.source_urls),
                    "verified_entities": list(insights.verified_entities),
                }
                if settings.debug and not insights.used_live_research
                else None
            ),
        )

    def _enforce_grounding(
        self,
        draft: SOPDraft,
        target: UniversityTarget,
        answers: StudentAnswers,
        insights: UniversityInsights,
        word_target: int,
        warnings: List[str],
    ):
        """Return (draft, ledger) with ledger.passed, or template draft."""
        verified = set(insights.verified_entities) if insights else set()
        ledger = ledger_service.build_ledger(
            draft.sop_text, answers, target, verified_entities=verified)
        if ledger.passed:
            return draft, ledger
        removed_total: List[str] = []
        for _ in range(2):
            clean, removed = ledger_service.strip_unsupported_sentences(
                draft.sop_text, answers, target,
                verified_entities=verified)
            if not removed:
                break
            removed_total.extend(removed)
            draft.sop_text = clean
            draft.sop_text = factcheck_service.clean_fragment_paragraphs(
                draft.sop_text)
            if word_count(draft.sop_text) < draft_floor_words(word_target):
                aim = max(draft_floor_words(word_target),
                          min(word_target, 850)) if word_target >= 700 \
                    else word_target
                draft.sop_text = expand_from_answers(
                    draft.sop_text, answers, target, floor_words=aim)
            ledger = ledger_service.build_ledger(
                draft.sop_text, answers, target,
                verified_entities=verified)
            if ledger.passed and word_count(draft.sop_text) >= \
                    draft_floor_words(word_target):
                break
        if removed_total:
            warnings.append(
                f"Removed {len(removed_total)} sentence(s) that did not "
                "trace to your answers (invented or conflicting detail) "
                "so every claim left is one you can defend.")
            logger.info("sop_grounding_enforced",
                        extra={"removed": len(removed_total)})
        if ledger.passed and word_count(draft.sop_text) >= \
                draft_floor_words(word_target):
            return draft, ledger
        # Still failing or now a stub: grounded template, expanded
        # only from answers, then stripped once more for safety.
        fallback = generate_sop_fallback(target, answers, insights)
        text = str(fallback["sop_text"])
        aim = max(draft_floor_words(word_target),
                  min(word_target, 850)) if word_target >= 700 \
            else word_target
        text = expand_from_answers(text, answers, target, floor_words=aim)
        text, _r = ledger_service.strip_unsupported_sentences(
            text, answers, target, verified_entities=verified)
        text = factcheck_service.clean_fragment_paragraphs(text)
        warnings.append(
            "The first draft contained detail that was not in your "
            "answers, so this draft was rebuilt only from what you gave.")
        template_draft = SOPDraft(
            sop_text=text,
            key_points=list(fallback["key_points"]),  # type: ignore[arg-type]
            generated_with_ai=False,
            provider="template",
            model=None,
            change_note="Rebuilt from your answers for accuracy.",
        )
        ledger = ledger_service.build_ledger(
            text, answers, target, verified_entities=verified)
        return template_draft, ledger

    def _expand_to_word_floor(
        self,
        draft: SOPDraft,
        target: UniversityTarget,
        answers: StudentAnswers,
        options: GenerationOptions,
        word_target: int,
        warnings: List[str],
    ) -> None:
        """One expand pass toward the 700-1000 band.

        Trigger is not just the 700 floor: a 709-word draft against an
        850 target is inside the band but well under what the student
        asked for, so expand while under (target - 80), capped so a
        700 target still only triggers under 700.
        """
        trigger = max(700, min(word_target, 1000) - 80)
        if word_target < 700 or word_count(draft.sop_text) >= trigger:
            return
        before = word_count(draft.sop_text)
        if options.allow_ai and self._llm.is_configured:
            instruction = (
                f"Expand this draft from {before} words to about "
                f"{word_target} words. Develop the existing evidence: "
                "problem, your contribution, measured outcome, and what "
                "it taught you, for each experience already named. Use "
                "only facts already in the draft or supplied answers. "
                "Never invent grades, numbers, modules, professors, "
                "employers or outcomes. Keep six paragraphs, vary "
                "sentence length, and avoid stock phrases such as "
                "'passionate about', 'dream university', 'bridge the "
                "gap', 'delve' and 'transformative'."
            )
            data, error = revise_sop_with_llm(
                client=self._llm,
                current_sop_text=draft.sop_text,
                current_key_points=draft.key_points,
                feedback=instruction,
                temperature=self._settings.revision_temperature,
                min_words=draft_floor_words(word_target),
            )
            if data and word_count(data["sop_text"]) > before:
                draft.sop_text = data["sop_text"]
                draft.key_points = data["key_points"]
                draft.generated_with_ai = True
            elif error:
                logger.warning("word_floor_expand_failed",
                               extra={"error": str(error)})
        if word_count(draft.sop_text) < trigger:
            # Template top-up from the student's own answers. Rich
            # answers clear the floor; thin answers stay short and
            # keep the short-draft warning below.
            aim = max(700, min(word_target, 850))
            draft.sop_text = expand_from_answers(
                draft.sop_text, answers, target, floor_words=aim)
        if word_count(draft.sop_text) > before:
            warnings.append(
                "This draft was expanded toward the length target using "
                "only the details you provided -- replace framing "
                "sentences with concrete detail of your own where you can."
            )

    def _strip_unsupported_claims(
        self,
        draft: SOPDraft,
        answers: StudentAnswers,
        target: UniversityTarget,
        fact_report: factcheck_service.FactCheckReport,
        min_words: int = 0,
    ) -> Optional[SOPDraft]:
        """
        D3 fact pass: one targeted AI rewrite that removes or generalizes the
        claims the fact-checker could not support from the student's profile or
        verified external sources. Best-effort: on any failure the original
        draft stands and the issues stay in the internal report only.
        """
        claims = [i.claim for i in fact_report.issues if i.type != "name_error"]
        data, _err = fix_unsupported_claims_with_llm(
            client=self._llm, sop_text=draft.sop_text, issue_claims=claims,
            min_words=min_words,
        )
        if data is None:
            return None
        return SOPDraft(
            sop_text=data["sop_text"],
            key_points=draft.key_points,
            generated_with_ai=True,
            provider=getattr(self._llm, "last_provider", None)
            or draft.provider,
            model=getattr(self._llm, "last_model", None) or draft.model,
            change_note="Removed details we couldn't verify.",
        )

    def _ensure_complete_draft(
        self,
        draft: SOPDraft,
        target: UniversityTarget,
        answers: StudentAnswers,
        insights: UniversityInsights,
        word_target: int,
        warnings: List[str],
    ) -> SOPDraft:
        floor = draft_floor_words(word_target)
        text, removed = factcheck_service.strip_unsupported_entities(
            draft.sop_text, answers, target,
            verified_entities=set(insights.verified_entities))
        if removed:
            warnings.append(
                "Removed details that were not in your profile ("
                + ", ".join(removed[:3])
                + ") so the draft only states what you gave us.")
            draft.sop_text = text
        draft.sop_text = factcheck_service.clean_fragment_paragraphs(
            draft.sop_text)
        if word_count(draft.sop_text) >= floor:
            return draft
        # Stub/short draft: rebuild full-length from the student's own
        # answers with the template engine + honest reflection, aimed
        # inside the 700-1000 band for standard targets.
        aim = max(floor, min(word_target, 850)) if word_target >= 700 \
            else word_target
        fallback = generate_sop_fallback(target, answers, insights)
        text = expand_from_answers(
            str(fallback["sop_text"]), answers, target, floor_words=aim)
        if word_count(text) < aim:
            paras, _hit = expand_paragraphs(
                split_paragraphs(text), target_words=aim, target=target)
            text = "\n\n".join(paras)
        text, _removed = factcheck_service.strip_unsupported_entities(
            text, answers, target,
            verified_entities=set(insights.verified_entities))
        text = factcheck_service.clean_fragment_paragraphs(text)
        logger.warning(
            "sop_stub_replaced_with_template",
            extra={"stub_words": word_count(draft.sop_text),
                   "template_words": word_count(text), "floor": floor})
        return SOPDraft(
            sop_text=text,
            key_points=list(fallback["key_points"]),  # type: ignore[arg-type]
            generated_with_ai=False,
            provider="template",
            model=None,
            change_note="Complete draft built from your answers.",
        )

    def _generate_draft(
        self,
        target: UniversityTarget,
        answers: StudentAnswers,
        insights: UniversityInsights,
        options: GenerationOptions,
        warnings: List[str],
        blueprint: Optional[Blueprint] = None,
        evidence: Optional[evidence_service.EvidenceProfile] = None,
        word_target: Optional[int] = None,
        extra_context_blocks: Optional[List[str]] = None,
    ) -> SOPDraft:
        """AI first when allowed; template otherwise. Never raises."""
        ai_error: Optional[str] = None

        if options.allow_ai:
            data, ai_error = generate_sop_with_llm(
                client=self._llm,
                target=target,
                answers=answers,
                insights=insights,
                temperature=self._settings.generation_temperature,
                default_word_target=self._settings.default_word_target,
                blueprint_dict=blueprint.to_dict() if blueprint else None,
                evidence_dict=evidence.to_dict() if evidence else None,
                guidance_text=knowledge.guidance_digest(_context_tags(target)),
                extra_context_blocks=extra_context_blocks,
                tone=options.tone,
                outline_sections=options.outline_sections,
            )
            if data is not None:
                return SOPDraft(
                    sop_text=data["sop_text"],
                    key_points=data["key_points"],
                    generated_with_ai=True,
                    provider=getattr(self._llm, "last_provider", None) or "ai",
                    model=getattr(self._llm, "last_model", None)
                    or getattr(self._llm, "model", None),
                )
            # AI was attempted and failed: the reason is logged server-side (in
            # the engine). Never surface it to the student -- the response must
            # not carry developer diagnostics.

        fallback = generate_sop_fallback(target, answers, insights)
        return SOPDraft(
            sop_text=str(fallback["sop_text"]),
            key_points=list(fallback["key_points"]),  # type: ignore[arg-type]
            generated_with_ai=False,
            provider="template",
            model=None,
            ai_error=ai_error,
        )

    def _critique_and_improve(
        self,
        draft: SOPDraft,
        target: UniversityTarget,
        answers: StudentAnswers,
        evidence: evidence_service.EvidenceProfile,
        options: GenerationOptions,
        word_target: int = 850,
    ) -> Optional[critic_service.CriticReport]:
        """
        Critic -> targeted revision loop. AI mode: up to
        `critic_max_iterations` targeted rewrites while the score is below the
        threshold and each pass actually improves it. Template mode: critique
        only (the rule engine can't act on abstract instructions).
        """
        coverage = evidence_service.evidence_coverage(evidence, draft.sop_text)
        report = critic_service.assess(
            draft.sop_text, target,
            answers=answers,
            evidence_coverage_ratio=coverage,
            placeholder_count=quality_service.count_placeholders(draft.sop_text),
        )
        if not options.allow_ai or not self._llm.is_configured:
            return report

        best_text = draft.sop_text
        best_score = report.overall
        best_key_points = draft.key_points
        for _ in range(max(0, self._settings.critic_max_iterations)):
            instruction = critic_service.revision_instruction(report)
            if not instruction or best_score >= self._settings.critic_threshold:
                break
            floor = draft_floor_words(word_target)
            data, error = revise_sop_with_llm(
                client=self._llm,
                current_sop_text=best_text,
                current_key_points=best_key_points,
                feedback=instruction,
                temperature=self._settings.revision_temperature,
                min_words=floor if word_count(best_text) >= floor else 0,
            )
            if not data:
                logger.warning("critic_revision_failed", extra={"error": str(error)})
                break
            candidate = data["sop_text"]
            next_coverage = evidence_service.evidence_coverage(evidence, candidate)
            next_report = critic_service.assess(
                candidate, target,
                answers=answers,
                evidence_coverage_ratio=next_coverage,
                placeholder_count=quality_service.count_placeholders(candidate),
            )
            if next_report.overall <= best_score:
                break  # No improvement -> keep the previous draft.
            best_text = candidate
            best_key_points = data["key_points"]
            best_score = next_report.overall
            report = next_report

        draft.sop_text = best_text
        draft.key_points = best_key_points
        return report

    def _version_store(self) -> Optional[VersionStore]:
        try:
            return VersionStore(self._settings.versions_dir)
        except Exception:  # pragma: no cover - defensive
            return None

    # ------------------------------------------------------------------
    # Agent-2 intelligence API
    # ------------------------------------------------------------------
    def plan_interview(
        self,
        answers: StudentAnswers,
        target: Optional[UniversityTarget] = None,
        include_optional: bool = False,
    ) -> dict:
        """Adaptive question plan; deterministic, no LLM."""
        return interview_service.plan_interview(answers, target, include_optional)

    def suggest_followup(self, key: str, answer: str, answers: StudentAnswers) -> Optional[dict]:
        return interview_service.suggest_followup(key, answer, answers)

    def faculty_fit(self, target: UniversityTarget,
                    answers: Optional[StudentAnswers] = None,
                    transport=None) -> dict:
        """Verified faculty-paper candidates for program fit (opt-in)."""
        texts = ([answers.knowledge_gap, answers.research_or_projects,
                  answers.why_this_field] if answers else [])
        return faculty_service.lookup_faculty(
            target.university_name, target.course_name,
            student_texts=texts, transport=transport).to_dict()

    def voice_profile(self, writing_sample: Optional[str],
                      draft_text: Optional[str] = None) -> dict:
        profile = voice_service.extract_voice_profile(writing_sample)
        out = {"profile": profile.to_dict()}
        if draft_text:
            out["match"] = voice_service.style_match(profile, draft_text)
        return out

    def ai_policy(self, university_name: str) -> dict:
        return ai_policy_service.policy_for(university_name)

    def extract_evidence(self, answers: StudentAnswers) -> dict:
        return evidence_service.extract_evidence(answers).to_dict()

    def critique(
        self,
        sop_text: str,
        target: UniversityTarget,
        answers: Optional[StudentAnswers] = None,
    ) -> dict:
        coverage = None
        if answers is not None:
            evidence = evidence_service.extract_evidence(answers)
            coverage = evidence_service.evidence_coverage(evidence, sop_text)
        report = critic_service.assess(
            sop_text, target,
            answers=answers,
            evidence_coverage_ratio=coverage,
            placeholder_count=quality_service.count_placeholders(sop_text),
        )
        return report.to_dict()

    def check_facts(
        self,
        sop_text: str,
        answers: StudentAnswers,
        target: UniversityTarget,
    ) -> dict:
        return factcheck_service.check_facts(sop_text, answers, target).to_dict()

    def list_versions(
        self, student_name: Optional[str], university_name: str, course_name: str
    ) -> List[dict]:
        store = self._version_store()
        if store is None:
            return []
        try:
            return store.list(student_name, university_name, course_name)
        except Exception:  # noqa: BLE001 - unreadable storage must not 500
            logger.warning("sop_version_list_failed")
            return []

    def get_version(
        self, student_name: Optional[str], university_name: str,
        course_name: str, version_id: int,
    ) -> Optional[dict]:
        store = self._version_store()
        if store is None:
            return None
        try:
            return store.get(student_name, university_name, course_name, version_id)
        except Exception:  # noqa: BLE001
            logger.warning("sop_version_get_failed")
            return None

    # ------------------------------------------------------------------
    # Revision
    # ------------------------------------------------------------------
    def revise(
        self,
        sop_text: str,
        key_points: List[str],
        feedback: str,
        target: Optional[UniversityTarget] = None,
        insights: Optional[UniversityInsights] = None,
        options: Optional[GenerationOptions] = None,
        student_name: Optional[str] = None,
        answers: Optional[StudentAnswers] = None,
    ) -> SOPOutcome:
        # Same whole-request LLM deadline as generate() (see there).
        with llm_deadline(getattr(self._settings, "llm_request_budget_seconds", 24.0)):
            return self._revise(
                sop_text, key_points, feedback, target, insights,
                options, student_name, answers,
            )

    def _revise(
        self,
        sop_text: str,
        key_points: List[str],
        feedback: str,
        target: Optional[UniversityTarget] = None,
        insights: Optional[UniversityInsights] = None,
        options: Optional[GenerationOptions] = None,
        student_name: Optional[str] = None,
        answers: Optional[StudentAnswers] = None,
    ) -> SOPOutcome:
        """
        Applies student feedback to an existing draft.

        No research is performed -- revision reshapes existing text. `target` is
        used only so offline expansion can personalize any added paragraphs with
        the real university/course names.

        Revision safety pipeline: when `answers` is supplied the revised draft is
        fact-checked against the student's own profile, and every revised draft
        passes a deterministic language QA scan -- so a revision can never
        silently introduce factual contradictions or degrade the English quality.
        """
        options = options or GenerationOptions()
        warnings: List[str] = []
        ai_error: Optional[str] = None
        if options.anonymised_demo:
            student_name = None
            options.writing_sample = None
            if answers is not None:
                answers.full_name = None
            if target is not None:
                target.target_word_count = clamp_demo_word_target(
                    target.target_word_count)
        draft: Optional[SOPDraft] = None

        # A revision must never collapse a complete SOP into a stub.
        # Explicit "shorter" requests may go lower, never under 400.
        _orig_words = word_count(sop_text)
        _revise_floor = 0
        if _orig_words >= 600:
            _revise_floor = 400 if "shorter" in feedback.lower() else 600
        if options.allow_ai:
            data, ai_error = revise_sop_with_llm(
                client=self._llm,
                current_sop_text=sop_text,
                current_key_points=key_points,
                feedback=feedback,
                temperature=self._settings.revision_temperature,
                min_words=_revise_floor,
            )
            if data is not None:
                draft = SOPDraft(
                    sop_text=data["sop_text"],
                    key_points=data["key_points"],
                    generated_with_ai=True,
                    provider=getattr(self._llm, "last_provider", None) or "ai",
                    model=getattr(self._llm, "last_model", None)
                    or getattr(self._llm, "model", None),
                )
            # On AI failure the rule-based edit applies below; the failure
            # reason is logged server-side and never shown to the student.

        if draft is None:
            fallback = revise_sop_fallback(sop_text, key_points, feedback, target=target)
            draft = SOPDraft(
                sop_text=str(fallback["sop_text"]),
                key_points=list(fallback["key_points"]),  # type: ignore[arg-type]
                generated_with_ai=False,
                provider="template",
                ai_error=ai_error,
                change_note=str(fallback.get("change_note") or "") or None,
            )

        # ── Revision safety pipeline ──────────────────────────────────────
        # 0. Invented names stripped deterministically; fragments cleaned.
        if answers is not None and target is not None:
            _clean, _removed = factcheck_service.strip_unsupported_entities(
                draft.sop_text, answers, target,
                verified_entities=set(insights.verified_entities)
                if insights else None)
            if _removed and word_count(_clean) >= max(200, _revise_floor):
                draft.sop_text = _clean
                warnings.append(
                    "Removed details that were not in your profile ("
                    + ", ".join(_removed[:3]) + ").")
        draft.sop_text = factcheck_service.clean_fragment_paragraphs(
            draft.sop_text)
        # 1. Language QA (stage 2): deterministic scan for grammar red flags
        #    and AI-filler phrases the model may reintroduce despite the
        #    prompt rules. Issues become student-safe warnings.
        warnings.extend(quality_service.language_scan(draft.sop_text))

        # 2. Fact consistency: with the student's profile available, verify
        #    the revision didn't invent or contradict their facts.
        fact_report: Optional[factcheck_service.FactCheckReport] = None
        if answers is not None and target is not None:
            fact_report = factcheck_service.check_facts(
                draft.sop_text, answers, target,
                verified_entities=set(insights.verified_entities) if insights else None,
            )
            if fact_report.issues:
                logger.info(
                    "sop_revision_factcheck_issues",
                    extra={
                        "count": len(fact_report.issues),
                        "types": sorted({i.type for i in fact_report.issues}),
                    },
                )
                if any(i.type == "contradiction" for i in fact_report.issues):
                    warnings.append(
                        "This revision may have shifted one of your facts -- please "
                        "double-check grades, numbers, and dates before submitting."
                    )
                elif fact_report.issues:
                    claims = ", ".join(i.claim for i in fact_report.issues[:3])
                    warnings.append(
                        f"This draft mentions details not in your profile ({claims}) "
                        "-- verify them before submitting."
                    )

        # Grounding enforcement on revise too: a revision must not
        # reintroduce invented claims the generate gate removed.
        if answers is not None and target is not None:
            _verified = set(insights.verified_entities) if insights else set()
            _clean, _removed = ledger_service.strip_unsupported_sentences(
                draft.sop_text, answers, target,
                verified_entities=_verified)
            if _removed and word_count(_clean) >= 200:
                draft.sop_text = factcheck_service.clean_fragment_paragraphs(
                    _clean)
                if _revise_floor and word_count(draft.sop_text) < _revise_floor:
                    draft.sop_text = expand_from_answers(
                        draft.sop_text, answers, target,
                        floor_words=_revise_floor)
                warnings.append(
                    f"Removed {len(_removed)} sentence(s) that did not "
                    "trace to your answers.")
        target_word_count = target.target_word_count if target else None

        # Version real revisions so an approved draft is never destroyed.
        # Unchanged no-ops and garbage-length drafts are not versions --
        # saving them spams history and can bury the approved draft.
        saved_version = None
        store = (
            self._version_store()
            if draft.sop_text.strip() != sop_text.strip()
            and len(draft.sop_text.split()) >= 20
            and not options.anonymised_demo
            else None
        )
        if store is not None:
            try:
                meta = store.save(
                    student_name=student_name,
                    university_name=target.university_name if target else "Unknown University",
                    course_name=target.course_name if target else "Unknown Course",
                    sop_text=draft.sop_text,
                    key_points=draft.key_points,
                    instruction=feedback,
                    overall_score=None,
                    generated_with_ai=draft.generated_with_ai,
                )
                saved_version = meta.to_dict()
            except Exception as exc:  # noqa: BLE001
                logger.warning("sop_version_save_failed", extra={"error": str(exc)})

        critic_report = None
        if target is not None:
            critic_report = critic_service.assess(
                draft.sop_text, target,
                placeholder_count=quality_service.count_placeholders(draft.sop_text),
            )

        logger.info(
            "sop_revised",
            extra={
                "generated_with_ai": draft.generated_with_ai,
                "words_before": len(sop_text.split()),
                "words_after": draft.word_count,
            },
        )

        return SOPOutcome(
            draft=draft,
            disclaimer=DISCLAIMER,
            insights=insights or UniversityInsights(),
            quality=quality_service.assess(draft.sop_text, target_word_count),
            completeness=None,  # revision doesn't re-evaluate the questionnaire
            word_target=target_word_count,
            model=draft.model,
            provider=draft.provider,
            warnings=warnings,
            critic_report=critic_report,
            fact_check=fact_report,
            evidence_ledger=(
                ledger_service.build_ledger(
                    draft.sop_text, answers, target,
                    verified_entities=set(
                        (insights or UniversityInsights()).verified_entities),
                ).to_dict()
                if answers is not None else None
            ),
            saved_version=saved_version,
        )



# ---------------------------------------------------------------------------
# Agent-2 public intelligence API (interview / evidence / critique /
# fact-check / versions). Thin wrappers so routers never reach past the
# service layer.
# ---------------------------------------------------------------------------

def _context_tags(target: UniversityTarget) -> List[str]:
    """Tags that select knowledge-base guidance for this application."""
    from .blueprint import detect_document_type, field_tag

    tags = ["structure", "evidence", "fit", "goals", "authenticity", "patterns"]
    tag = field_tag(target.course_name)
    if tag:
        tags.append(tag)
    tags.append(detect_document_type(target))
    return tags
