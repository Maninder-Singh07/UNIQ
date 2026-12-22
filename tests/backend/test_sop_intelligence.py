"""Agent-2 (SOP intelligence engine) upgrade tests.

Covers the new layers end-to-end at two levels:
  - unit: knowledge retrieval, adaptive interview, evidence extraction,
    blueprint adaptation, critic scoring, fact checking, version store;
  - integration: the real FastAPI app answering the new endpoints.
"""

import tempfile

import pytest
from fastapi.testclient import TestClient

from src.backend.main import app
from src.backend.modules.sop.config.settings import Settings
from src.backend.modules.sop.domain.models import StudentAnswers, UniversityTarget
from src.backend.modules.sop.services import (
    blueprint as blueprint_service,
)
from src.backend.modules.sop.services import (
    critic as critic_service,
)
from src.backend.modules.sop.services import (
    evidence as evidence_service,
)
from src.backend.modules.sop.services import (
    factcheck as factcheck_service,
)
from src.backend.modules.sop.services import (
    interview as interview_service,
)
from src.backend.modules.sop.services import (
    knowledge as knowledge_service,
)
from src.backend.modules.sop.services.sop_service import GenerationOptions, SOPService
from src.backend.modules.sop.services.versions import VersionStore
from src.backend.modules.sop.services.fallback.revision_intelligence import (
    ParsedInstruction,
    RevisionResult,
    apply_semantic_revision,
    parse_instruction,
)
from src.backend.modules.sop.services.fallback.reviser import revise_sop_fallback

TARGET = UniversityTarget(
    university_name="University of Toronto",
    course_name="MSc Computer Science",
    degree_level="masters",
)

RICH_ANSWERS = StudentAnswers(
    full_name="Asha Rao",
    current_education="B.Tech Computer Science, VIT Vellore, 2024, CGPA 8.9",
    academic_achievements="Top 5% of my batch; won the university hackathon in 2023",
    why_this_field="I became interested in AI after building a chatbot for my college helpdesk",
    why_this_university="The machine learning group's work on retrieval systems matches my project experience",
    work_experience=(
        "Software engineering intern at Zeta during summer 2023. The billing service "
        "often produced irrelevant notifications. I redesigned the event filtering logic "
        "and reduced false alerts by 40%. This taught me that data quality matters more "
        "than model complexity."
    ),
    research_or_projects=(
        "Built a retrieval-augmented chatbot for the campus helpdesk. Responses were often "
        "irrelevant because of poor context handling. I implemented a hybrid keyword-vector "
        "retrieval pipeline and improved answer relevance by 35% on our evaluation set."
    ),
    career_goals_short_term="ML engineer role in industry",
    career_goals_long_term="Lead applied ML teams building retrieval systems",
)


class TestKnowledgeBase:
    def test_retrieval_matches_tags(self):
        items = knowledge_service.retrieve_guidance(["structure", "evidence"])
        assert items, "no knowledge retrieved"
        assert all("guidance" in i for i in items)

    def test_digest_is_bounded_and_attributed(self):
        digest = knowledge_service.guidance_digest(["structure"])
        assert "[structure-four-questions]" in digest
        assert len(digest.splitlines()) <= 12


class TestAdaptiveInterview:
    def test_rich_profile_yields_few_questions(self):
        plan = interview_service.plan_interview(RICH_ANSWERS, TARGET)
        known_keys = {k["key"] for k in plan["known"]}
        assert "full_name" in known_keys and "research_or_projects" in known_keys
        asked = {q["key"] for q in plan["questions"]}
        assert "full_name" not in asked
        assert "current_education" not in asked
        assert len(plan["questions"]) < 8

    def test_blank_profile_yields_more_questions(self):
        plan = interview_service.plan_interview(StudentAnswers(), TARGET)
        assert len(plan["questions"]) >= 6
        required_first = plan["questions"][0]
        assert required_first["importance"] == "required"

    def test_questions_carry_ui_types_and_skip_flags(self):
        plan = interview_service.plan_interview(StudentAnswers(), TARGET)
        uis = {q["key"]: q["ui"] for q in plan["questions"]}
        if "why_this_field" in uis:
            assert uis["why_this_field"] == "single_select"
        for q in plan["questions"]:
            if q["importance"] != "required":
                assert q["skippable"] is True

    def test_followup_probes_project_mention(self):
        fu = interview_service.suggest_followup(
            "why_this_field",
            "I became interested in AI after I built a chatbot for my college helpdesk",
            RICH_ANSWERS,
        )
        assert fu is not None and "problem" in fu["question"].lower()

    def test_followup_catches_gerund_project_mentions(self):
        # Regression: "building/developing a ..." used to miss the cue list
        # (only exact "built" matched), so real student phrasings got no probe.
        for answer in (
            "I became interested in AI after building a chatbot for my fest",
            "Developing a small expense tracker made me love software",
        ):
            fu = interview_service.suggest_followup(
                "why_this_field", answer, RICH_ANSWERS
            )
            assert fu is not None and "problem" in fu["question"].lower(), answer

    def test_followup_asks_outcome_when_missing(self):
        fu = interview_service.suggest_followup(
            "work_experience", "I interned at a startup last year.", RICH_ANSWERS
        )
        assert fu is not None and "outcome" in fu["key"]

    def test_thin_answer_gets_detail_request(self):
        fu = interview_service.suggest_followup(
            "unique_strengths", "hard working", RICH_ANSWERS
        )
        assert fu is not None and fu["skippable"]


class TestEvidenceEngine:
    def test_extraction_fills_par_slots(self):
        profile = evidence_service.extract_evidence(RICH_ANSWERS)
        themes = [e.theme for e in profile.entries]
        assert "Internship / Work" in themes and "Project / Research" in themes
        work = next(e for e in profile.entries if e.theme == "Internship / Work")
        assert work.result and work.learning

    def test_coverage_detects_dropped_experiences(self):
        profile = evidence_service.extract_evidence(RICH_ANSWERS)
        full_text = RICH_ANSWERS.work_experience + " " + RICH_ANSWERS.research_or_projects
        assert evidence_service.evidence_coverage(profile, full_text) > 0.5
        assert evidence_service.evidence_coverage(
            profile, "A completely unrelated essay about nothing."
        ) < 0.6


class TestBlueprint:
    def _build(self, target, answers=RICH_ANSWERS):
        return blueprint_service.build_blueprint(target, answers, None, 1000)

    def test_masters_vs_phd_adapt(self):
        masters = self._build(TARGET)
        phd_target = UniversityTarget(
            university_name="MIT", course_name="PhD in Computer Science",
            degree_level="phd",
        )
        phd = self._build(phd_target)
        assert masters.document_type == "masters_sop"
        assert phd.document_type == "phd_research"
        phd_sections = {s.name for s in phd.sections}
        assert "Research agenda" in phd_sections
        assert "Research agenda" not in {s.name for s in masters.sections}

    def test_word_budgets_sum_to_target(self):
        bp = self._build(TARGET)
        total = sum(s.approx_words for s in bp.sections)
        assert abs(total - 1000) <= 60

    def test_scholarship_detection(self):
        t = UniversityTarget(
            university_name="Oxford", course_name="MSc Data Science",
            specific_prompt="Statement of purpose and scholarship essay",
        )
        assert blueprint_service.detect_document_type(t) == "scholarship_statement"


class TestCritic:
    def test_specific_draft_beats_generic_one(self):
        specific = (
            "My interest in retrieval systems started when the campus helpdesk chatbot "
            "kept returning irrelevant answers in 2023. At Zeta, I redesigned the event "
            "filtering logic and cut false alerts by 40%. The University of Toronto's "
            "machine learning group works on exactly these retrieval problems, and my "
            "goal is to build production retrieval systems after graduating."
        )
        generic = (
            "Ever since I was a child I have always been passionate about technology. "
            "It is worth noting that your world-class university would unlock my potential. "
            "I want to delve into cutting-edge research and broaden my horizons."
        )
        good = critic_service.assess(specific, TARGET, placeholder_count=0)
        bad = critic_service.assess(generic, TARGET, placeholder_count=2)
        assert good.overall > bad.overall
        assert len({d.name for d in bad.dimensions}) == 9  # +human_likeness (real-SOP calibrated)

    def test_overall_is_bounded_and_verdict_labeled(self):
        report = critic_service.assess(
            "Some text about goals and career plans after graduation.", TARGET
        )
        assert 0 <= report.overall <= 100
        assert report.verdict in {
            "Strong", "Good", "Needs work",
            "Weak draft -- regenerate with more student input",
        }

    def test_weaknesses_drive_a_revision_instruction(self):
        report = critic_service.assess(
            "I want to delve into cutting-edge research at your esteemed faculty.",
            TARGET,
        )
        instruction = critic_service.revision_instruction(report)
        assert "Improve only these specific problems" in instruction


class TestFactCheck:
    def test_invented_year_flagged(self):
        report = factcheck_service.check_facts(
            "In 1997 I first saw a computer. At University of Toronto I will study AI.",
            RICH_ANSWERS, TARGET,
        )
        claims = {i.claim for i in report.issues}
        assert any(c == "1997" for c in claims)

    def test_grade_contradiction_flagged(self):
        sop = ("My CGPA was 6.2 during my bachelor's. I look forward to studying at "
               "Toronto.")
        report = factcheck_service.check_facts(sop, RICH_ANSWERS, TARGET)
        assert not report.passed
        assert any(i.type == "contradiction" for i in report.issues)

    def test_clean_consistent_draft_passes(self):
        sop = (
            "During my B.Tech at VIT I maintained a CGPA of 8.9 while building a "
            "retrieval chatbot in 2023. My internship at Zeta taught me data quality. "
            "At the University of Toronto I want to deepen this work."
        )
        report = factcheck_service.check_facts(sop, RICH_ANSWERS, TARGET)
        assert report.passed

    def test_sentence_starters_and_titles_not_flagged(self):
        # Regression: 'What'/'Looking' open sentences, 'Statement' is the doc title.
        sop = (
            "Statement of Purpose\n\nWhat drives me is retrieval research. "
            "Looking back, my project at Zeta shaped this goal. "
            "I hope to join the University of Toronto."
        )
        claims = {i.claim for i in factcheck_service.check_facts(sop, RICH_ANSWERS, TARGET).issues}
        assert not any(c in {"What", "Looking", "Statement"} for c in claims)

    def test_generic_field_names_not_flagged(self):
        sop = "I want to study Artificial Intelligence and Machine Learning at Toronto after my B.Tech."
        claims = {i.claim for i in factcheck_service.check_facts(sop, RICH_ANSWERS, TARGET).issues}
        assert not any("Artificial" in c or "Machine" in c for c in claims)

    def test_target_university_words_not_flagged(self):
        # 'Karlsruhe Institute' comes straight from the target university name.
        target = UniversityTarget(
            university_name="Karlsruhe Institute of Technology",
            course_name="MSc Computer Science",
        )
        sop = "My goal is to pursue the MSc programme at Karlsruhe Institute of Technology."
        claims = {i.claim for i in factcheck_service.check_facts(sop, RICH_ANSWERS, target).issues}
        assert not any("Karlsruhe" in c for c in claims)

    def test_unknown_entity_still_flagged(self):
        sop = "I interned at Acme Corporation, where the Zephyr team built compilers."
        claims = {i.claim for i in factcheck_service.check_facts(sop, RICH_ANSWERS, TARGET).issues}
        assert any("Acme" in c or "Zephyr" in c for c in claims)


class TestVersionStore:
    def test_save_list_get_roundtrip(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = VersionStore(tmp)
            first = store.save(
                student_name="Asha Rao",
                university_name=TARGET.university_name,
                course_name=TARGET.course_name,
                sop_text="Draft one.",
                key_points=["kp1"],
                instruction=None,
                overall_score=61,
            )
            second = store.save(
                student_name="Asha Rao",
                university_name=TARGET.university_name,
                course_name=TARGET.course_name,
                sop_text="Draft two, improved.",
                key_points=[],
                instruction="make it stronger",
                overall_score=74,
            )
            listed = store.list("Asha Rao", TARGET.university_name, TARGET.course_name)
            assert [v["version_id"] for v in listed] == [
                first.version_id, second.version_id
            ]
            fetched = store.get("Asha Rao", TARGET.university_name,
                                TARGET.course_name, first.version_id)
            assert fetched["sop_text"] == "Draft one."

    def test_different_students_are_isolated(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = VersionStore(tmp)
            store.save("Alice", "U", "C", "alice draft", [])
            assert store.list("Bob", "U", "C") == []


def _service(tmp_root: str) -> SOPService:
    settings = Settings(OPENAI_API_KEY=None)  # template mode, deterministic
    settings.versions_dir = tmp_root
    return SOPService(settings)


class TestServiceIntegration:
    def test_generate_template_mode_attaches_intelligence(self, tmp_path):
        service = _service(str(tmp_path))
        outcome = service.generate(
            TARGET, RICH_ANSWERS,
            options=GenerationOptions(research=False),
            insights=None,
        )
        assert outcome.draft.generated_with_ai is False
        assert outcome.blueprint is not None
        assert outcome.blueprint.document_type == "masters_sop"
        assert outcome.critic_report is not None
        assert 0 <= outcome.critic_report.overall <= 100
        assert outcome.fact_check is not None
        assert outcome.saved_version is not None


class TestNewEndpointsOverHttp:
    def test_new_endpoints_answer_over_http(self):
        client = TestClient(app)

        resp = client.post("/api/v1/sop/interview/start", json={
            "answers": {"full_name": "Asha Rao"},
            "target": {"university_name": TARGET.university_name,
                       "course_name": TARGET.course_name},
        })
        assert resp.status_code == 200, resp.text
        body = resp.json()
        assert body["can_generate"] is True
        assert any(q["key"] != "full_name" for q in body["questions"])

        resp = client.post("/api/v1/sop/interview/followup", json={
            "answers": {},
            "key": "why_this_field",
            "answer": "I became interested in AI after I built a chatbot",
        })
        assert resp.status_code == 200
        assert resp.json()["follow_up"] is not None

        resp = client.post("/api/v1/sop/evidence", json={
            "answers": {"work_experience": RICH_ANSWERS.work_experience},
        })
        assert resp.status_code == 200
        assert resp.json()["entries"][0]["theme"] == "Internship / Work"

        resp = client.post("/api/v1/sop/critique", json={
            "sop_text": "Generic passionate essay about your esteemed institution.",
            "target": {"university_name": TARGET.university_name,
                       "course_name": TARGET.course_name},
            "answers": {"full_name": "Asha Rao"},
        })
        assert resp.status_code == 200
        assert 0 <= resp.json()["overall"] <= 100

        resp = client.get("/api/v1/sop/versions", params={
            "student_name": "Nobody Here",
            "university_name": TARGET.university_name,
            "course_name": TARGET.course_name,
        })
        assert resp.status_code == 200
        assert resp.json() == []


class TestResearchVerification:
    """Structured research statuses + verified-entity extraction (Part A)."""

    def _research_module(self):
        from src.backend.modules.sop.services import research as research_service
        return research_service

    def test_search_failure_yields_structured_status_without_raw_error(self, monkeypatch):
        rs = self._research_module()

        class BoomBackend:
            def __enter__(self):
                return self

            def __exit__(self, *args):
                return False

            def text(self, query, max_results):
                raise ConnectionError("error sending request for url http://example.com")

        monkeypatch.setattr(rs, "_load_search_backend", lambda: BoomBackend)
        insights = rs.research_university(TARGET, enabled=True)
        assert insights.research_status in {"failed", "timeout"}
        # The raw exception text must never land in any student-visible field.
        assert "error sending request" not in insights.research_notes
        assert not insights.used_live_research

    def test_disabled_and_skipped_statuses(self, monkeypatch):
        rs = self._research_module()
        disabled = rs.research_university(TARGET, enabled=False)
        assert disabled.research_status == "disabled"

        monkeypatch.setattr(rs, "_load_search_backend", lambda: None)
        skipped = rs.research_university(TARGET, enabled=True)
        assert skipped.research_status == "skipped"
        assert not skipped.used_live_research

    def test_extract_verified_entities(self):
        rs = self._research_module()
        page = (
            "Graduate students often join the Vector Institute during their degree. "
            "The department collaborates with the Stanford AI Lab on retrieval."
        )
        entities = rs.extract_verified_entities(page, TARGET)
        joined = " | ".join(entities)
        assert "Vector Institute" in joined
        assert "Stanford AI Lab" in joined

    def test_verified_entity_not_flagged_by_factcheck(self):
        sop = "I interned at Acme Corporation, where the Zephyr team built compilers."
        base = factcheck_service.check_facts(sop, RICH_ANSWERS, TARGET)
        assert any("Acme" in i.claim or "Zephyr" in i.claim for i in base.issues)
        clean = factcheck_service.check_facts(
            sop, RICH_ANSWERS, TARGET,
            verified_entities={"Acme Corporation", "Zephyr"},
        )
        assert not any("Acme" in i.claim or "Zephyr" in i.claim for i in clean.issues)

    # -- Phase 24: intentional-failure matrix --------------------------------

    def test_search_timeout_yields_timeout_status(self, monkeypatch):
        rs = self._research_module()

        class SlowBackend:
            def __enter__(self):
                return self

            def __exit__(self, *args):
                return False

            def text(self, query, max_results):
                raise TimeoutError("The read operation timed out")

        monkeypatch.setattr(rs, "_load_search_backend", lambda: SlowBackend)
        insights = rs.research_university(TARGET, enabled=True)
        assert insights.research_status == "timeout"
        assert not insights.used_live_research
        assert "timed out" not in insights.research_notes.lower()

    def test_empty_search_results_yields_no_results_status(self, monkeypatch):
        rs = self._research_module()

        class EmptyBackend:
            def __enter__(self):
                return self

            def __exit__(self, *args):
                return False

            def text(self, query, max_results):
                return iter(())

        monkeypatch.setattr(rs, "_load_search_backend", lambda: EmptyBackend)
        insights = rs.research_university(TARGET, enabled=True)
        assert insights.research_status == "no_results"
        assert not insights.used_live_research

    def test_fetch_page_text_rejects_non_http_schemes(self):
        rs = self._research_module()
        for bad in ("file:///etc/passwd", "ftp://example.com/x", "javascript:alert(1)"):
            with pytest.raises(ValueError):
                rs.fetch_page_text(bad)

    def test_fetch_page_text_returns_empty_for_non_html(self, monkeypatch):
        rs = self._research_module()
        import requests as requests_lib

        class FakeResponse:
            status_code = 200
            headers = {"Content-Type": "application/pdf"}
            text = "%PDF-1.4 binary"

            def raise_for_status(self):
                return None

        calls = []

        def fake_get(url, **kwargs):
            calls.append(url)
            return FakeResponse()

        monkeypatch.setattr(requests_lib, "get", fake_get)
        assert rs.fetch_page_text("https://university.edu/brochure.pdf") == ""
        assert len(calls) == 1  # no retry wasted on a deterministic non-error

    def test_fetch_page_text_does_not_retry_http_errors(self, monkeypatch):
        rs = self._research_module()
        import requests as requests_lib

        attempts = []

        def fake_get(url, **kwargs):
            attempts.append(url)
            resp = requests_lib.Response()
            resp.status_code = 404
            raise requests_lib.exceptions.HTTPError("404 Client Error")

        monkeypatch.setattr(requests_lib, "get", fake_get)
        with pytest.raises(requests_lib.exceptions.HTTPError):
            rs.fetch_page_text("https://university.edu/missing")
        assert len(attempts) == 1  # 4xx is deterministic: never retried


class TestWarningPolicy:
    """No internal tool failures or fact-check diagnostics reach students."""

    def test_generate_warnings_stay_student_safe(self, tmp_path):
        service = _service(str(tmp_path))
        outcome = service.generate(
            TARGET, RICH_ANSWERS,
            options=GenerationOptions(research=False),
        )
        banned = (
            "Web search",
            "error sending request",
            "Fact check (",
            "isn't in anything you told us",
            "Traceback",
            "Exception",
        )
        joined = "\n".join(outcome.warnings)
        for fragment in banned:
            assert fragment not in joined, f"leaked: {fragment}"
        assert outcome.research_status == "disabled"

    def test_research_status_reaches_the_api_response(self):
        client = TestClient(app)
        resp = client.post("/api/v1/sop/generate", json={
            "answers": {
                "full_name": "Asha Rao",
                "current_education": "B.Tech Computer Science, 2024",
                "why_this_field": "Built a chatbot and loved it",
                "career_goals_short_term": "ML engineer",
            },
            "target": {
                "university_name": TARGET.university_name,
                "course_name": TARGET.course_name,
            },
            "options": {"research": False},
        })
        assert resp.status_code == 200, resp.text
        body = resp.json()
        assert body["research_status"] == "disabled"
        assert body.get("debug_diagnostics") is None


class TestLanguageQualityScan:
    """Stage-2 language QA (Fix #2): deterministic grammar/voice safety net."""

    def test_clean_draft_produces_no_issues(self):
        from src.backend.modules.sop.services import quality as quality_service

        clean = (
            "I built a retrieval chatbot during my internship. It reduced false "
            "alerts by 40%. This taught me that data quality matters."
        )
        assert quality_service.language_scan(clean) == []

    def test_lowercase_pronoun_flagged(self):
        from src.backend.modules.sop.services import quality as quality_service

        issues = quality_service.language_scan("then i realized data quality matters.")
        assert any('pronoun "I"' in w for w in issues)

    def test_lowercase_pronoun_not_flagged_in_i_e(self):
        from src.backend.modules.sop.services import quality as quality_service

        issues = quality_service.language_scan(
            "The pipeline, i.e. the retrieval stage, improved recall."
        )
        assert not any('pronoun "I"' in w for w in issues)

    def test_repeated_word_flagged(self):
        from src.backend.modules.sop.services import quality as quality_service

        issues = quality_service.language_scan("The the project taught me rigor.")
        assert any("twice in a row" in w for w in issues)

    def test_ai_filler_flagged(self):
        from src.backend.modules.sop.services import quality as quality_service

        issues = quality_service.language_scan(
            "I seek to delve into cutting-edge research at this program."
        )
        assert any("AI-written" in w for w in issues)

    def test_empty_text_is_clean(self):
        from src.backend.modules.sop.services import quality as quality_service

        assert quality_service.language_scan("") == []
        assert quality_service.language_scan("   ") == []


class TestRevisionPromptUpgrade:
    """Fix #4: unrestricted natural-language revision instruction support."""

    def test_prompt_version_bumped_to_scope_inference_release(self):
        from src.backend.modules.sop.prompts.revision import (
            REVISION_PROMPT_VERSION,
            REVISION_SYSTEM_PROMPT,
        )

        assert REVISION_PROMPT_VERSION == "1.2.0"
        assert "Infer the scope" in REVISION_SYSTEM_PROMPT
        assert "LANGUAGE QUALITY" in REVISION_SYSTEM_PROMPT

    def test_user_prompt_accepts_multiple_instructions(self):
        from src.backend.modules.sop.prompts.revision import build_revision_user_prompt

        prompt = build_revision_user_prompt("draft text", ["point"], "fix the flow")
        assert "one or more natural-language editing instructions" in prompt
        assert '"student_feedback": "fix the flow"' in prompt


class TestRevisionSafetyPipeline:
    """Fix #5: fact-check + language QA run on every revision, never blocking."""

    def test_revise_fact_checks_against_student_answers(self, tmp_path):
        service = _service(str(tmp_path))
        sop = (
            "My internship at Zeta taught me that data quality matters. I want "
            "to study at the University of Toronto."
        )
        outcome = service.revise(
            sop_text=sop,
            key_points=[],
            feedback="make it more formal",
            target=TARGET,
            answers=RICH_ANSWERS,
        )
        assert outcome.fact_check is not None
        assert outcome.fact_check.passed

    def test_revise_flags_grade_contradiction_as_warning(self, tmp_path):
        service = _service(str(tmp_path))
        sop = (
            "During my B.Tech at VIT I maintained a CGPA of 6.2. I want to study "
            "at the University of Toronto."
        )
        outcome = service.revise(
            sop_text=sop,
            key_points=[],
            feedback="make it more formal",
            target=TARGET,
            answers=RICH_ANSWERS,
        )
        assert outcome.fact_check is not None
        assert not outcome.fact_check.passed
        assert any("double-check grades" in w for w in outcome.warnings)

    def test_revise_without_answers_keeps_fact_check_none(self, tmp_path):
        service = _service(str(tmp_path))
        outcome = service.revise(
            sop_text="A short draft about my goals at the University of Toronto.",
            key_points=[],
            feedback="make it more formal",
            target=TARGET,
        )
        assert outcome.fact_check is None

    def test_revise_language_scan_surfaces_warnings(self, tmp_path):
        service = _service(str(tmp_path))
        sop = (
            "I want to delve into research at the University of Toronto.  "
            "My project work prepared me well."
        )
        outcome = service.revise(
            sop_text=sop,
            key_points=[],
            feedback="make it more formal",
            target=TARGET,
            answers=RICH_ANSWERS,
        )
        assert any("AI-written" in w for w in outcome.warnings)

    def test_revise_warnings_stay_student_safe(self, tmp_path):
        service = _service(str(tmp_path))
        sop = (
            "My CGPA was 6.2 during my B.Tech at VIT. I want to study at the "
            "University of Toronto."
        )
        outcome = service.revise(
            sop_text=sop,
            key_points=[],
            feedback="make it more formal",
            target=TARGET,
            answers=RICH_ANSWERS,
        )
        banned = ("Traceback", "Exception", "API key", "factcheck", "error sending")
        joined = "\n".join(outcome.warnings)
        for fragment in banned:
            assert fragment not in joined, f"leaked: {fragment}"


class TestReviseApiContract:
    def test_revise_accepts_answers_and_returns_fact_check(self):
        client = TestClient(app)
        resp = client.post("/api/v1/sop/revise", json={
            "sop_text": (
                "My internship at Zeta taught me data quality. I want to study "
                "at the University of Toronto."
            ),
            "feedback": "make it more formal",
            "answers": {
                "full_name": "Asha Rao",
                "current_education": "B.Tech Computer Science, VIT Vellore, 2024, CGPA 8.9",
                "work_experience": "Software engineering intern at Zeta during summer 2023",
            },
            "target": {
                "university_name": TARGET.university_name,
                "course_name": TARGET.course_name,
            },
            "options": {"research": False},
        })
        assert resp.status_code == 200, resp.text
        assert resp.json().get("fact_check") is not None

    def test_revise_without_answers_still_works(self):
        client = TestClient(app)
        resp = client.post("/api/v1/sop/revise", json={
            "sop_text": "A short draft about my goals at the University of Toronto.",
            "feedback": "make it more formal",
            "target": {
                "university_name": TARGET.university_name,
                "course_name": TARGET.course_name,
            },
            "options": {"research": False},
        })

# ---------------------------------------------------------------------------
# Semantic Revision Engine tests
# ---------------------------------------------------------------------------

_SEMANTIC_SOP = (
    "I completed my undergraduate studies with a CGPA of 8.0. "
    "My academic experience developed my interest in artificial intelligence.\n\n"
    "During my B.Tech at VIT Vellore, I worked on several projects related to "
    "machine learning and data science. I graduated in 2024.\n\n"
    "I interned at Zeta during the summer of 2023, where I improved the event "
    "filtering logic and reduced false alerts by 40%.\n\n"
    "I am applying to this program because I want to deepen my expertise in "
    "retrieval-augmented systems and contribute to the research community."
)


class TestSemanticInstructionParsing:
    def test_change_from_to_pattern(self):
        p = parse_instruction("Change my CGPA from 8 to 9.")
        assert p.intent == "replace"
        assert p.entity_type == "cgpa"
        assert p.old_value == "8"
        assert p.new_value == "9"
        assert p.confidence >= 0.8

    def test_change_to_pattern(self):
        p = parse_instruction("Change my CGPA to 9.5")
        assert p.intent == "replace"
        assert p.entity_type == "cgpa"
        assert p.new_value == "9.5"

    def test_informal_lowercase(self):
        p = parse_instruction("change my cgpa 8 to 9")
        assert p.intent == "replace"
        assert p.entity_type == "cgpa"
        assert p.confidence >= 0.5

    def test_typo_tolerance(self):
        p = parse_instruction("Change my CGPA frm 8 to 9.")
        assert p.entity_type == "cgpa"
        assert p.confidence >= 0.5

    def test_degree_correction_pattern(self):
        p = parse_instruction("I studied BCA, not BTech. Fix it.")
        assert p.intent == "replace"
        assert p.entity_type == "degree"
        assert p.new_value == "BCA"
        assert p.old_value == "BTech"

    def test_meant_pattern(self):
        p = parse_instruction("I meant 2025, not 2024.")
        assert p.intent == "replace"
        assert p.old_value == "2024"
        assert p.new_value == "2025"

    def test_followup_make_it(self):
        p = parse_instruction("Actually make it 9.2.")
        assert p.intent == "replace_followup"
        assert p.new_value == "9.2"
        assert p.confidence >= 0.5

    def test_add_pattern(self):
        p = parse_instruction("Add that I completed an internship at Microsoft.")
        assert p.intent == "add"
        assert "internship at Microsoft" in p.content

    def test_remove_pattern(self):
        p = parse_instruction("Remove the paragraph about my internship.")
        assert p.intent == "remove"
        assert "internship" in p.topic

    def test_global_scope_detection(self):
        p = parse_instruction("Change BTech to BCA everywhere.")
        assert p.scope == "global"

    def test_local_scope_detection(self):
        p = parse_instruction("Only change my CGPA from 8 to 9. Don't change anything else.")
        assert p.scope == "local"

    def test_scope_word_stripping(self):
        p = parse_instruction("Change BTech to BCA everywhere.")
        assert p.new_value == "BCA"

    def test_generic_low_confidence(self):
        p = parse_instruction("hello world this is random")
        assert p.intent == "generic"
        assert p.confidence < 0.5







class TestSemanticRevisionApplication:
    def test_cgpa_exact_replacement(self):
        result = apply_semantic_revision(_SEMANTIC_SOP, "Change my CGPA from 8 to 9.")
        assert result is not None
        assert result.success
        assert "CGPA of 9" in result.sop_text
        assert "CGPA of 8" not in result.sop_text
        assert "VIT Vellore" in result.sop_text
        assert "Zeta" in result.sop_text

    def test_cgpa_informal_replacement(self):
        result = apply_semantic_revision(_SEMANTIC_SOP, "change my cgpa 8 to 9")
        assert result is not None
        assert result.success
        assert "CGPA of 9" in result.sop_text

    def test_cgpa_typo_instruction(self):
        result = apply_semantic_revision(_SEMANTIC_SOP, "Change my CGPA frm 8 to 9.")
        assert result is not None
        assert result.success
        assert "CGPA of 9" in result.sop_text

    def test_degree_replacement(self):
        result = apply_semantic_revision(_SEMANTIC_SOP, "I studied BCA, not BTech. Fix it.")
        assert result is not None
        assert result.success
        assert "BCA" in result.sop_text
        assert "B.Tech" not in result.sop_text

    def test_degree_global_replacement(self):
        result = apply_semantic_revision(_SEMANTIC_SOP, "Change BTech to BCA everywhere.")
        assert result is not None
        assert result.success
        assert "BCA" in result.sop_text
        assert "B.Tech" not in result.sop_text

    def test_year_correction(self):
        result = apply_semantic_revision(_SEMANTIC_SOP, "I meant 2025, not 2024.")
        assert result is not None
        assert result.success
        assert "2025" in result.sop_text
        assert "2024" not in result.sop_text

    def test_deletion(self):
        result = apply_semantic_revision(_SEMANTIC_SOP, "Remove the paragraph about my internship.")
        assert result is not None
        assert result.success
        assert "Zeta" not in result.sop_text
        assert "false alerts" not in result.sop_text
        assert "CGPA" in result.sop_text
        assert "VIT Vellore" in result.sop_text

    def test_addition(self):
        result = apply_semantic_revision(
            _SEMANTIC_SOP, "Add that I completed an internship at Microsoft."
        )
        assert result is not None
        assert result.success
        assert "Microsoft" in result.sop_text

    def test_followup_replacement(self):
        result = apply_semantic_revision(_SEMANTIC_SOP, "Actually make it 9.2.")
        assert result is not None
        assert result.success
        assert "9.2" in result.sop_text

    def test_minimal_edit_preserves_unrelated(self):
        result = apply_semantic_revision(
            _SEMANTIC_SOP, "Only change my CGPA from 8 to 9. Don't change anything else."
        )
        assert result is not None
        assert result.success
        assert "CGPA of 9" in result.sop_text
        assert "VIT Vellore" in result.sop_text
        assert "Zeta" in result.sop_text
        assert "2024" in result.sop_text
        assert "retrieval-augmented" in result.sop_text

    def test_multi_edit(self):
        feedback = (
            "Change my CGPA to 9, remove the paragraph about my internship, "
            "and add that I won a hackathon."
        )
        result = apply_semantic_revision(_SEMANTIC_SOP, feedback)
        assert result is not None
        assert result.success
        assert "CGPA of 9" in result.sop_text
        assert "Zeta" not in result.sop_text
        assert "hackathon" in result.sop_text

    def test_word_count_stability_on_value_edit(self):
        from src.backend.modules.sop.utils.text import word_count
        original_wc = word_count(_SEMANTIC_SOP)
        result = apply_semantic_revision(_SEMANTIC_SOP, "Change my CGPA from 8 to 9.")
        assert result is not None
        new_wc = word_count(result.sop_text)
        assert abs(new_wc - original_wc) <= 3

    def test_unhandled_instruction_returns_none(self):
        result = apply_semantic_revision(_SEMANTIC_SOP, "hello world random text")
        assert result is None



class TestSemanticRevisionViaReviser:
    """End-to-end tests through revise_sop_fallback (the production entry point)."""

    def test_cgpa_change_via_reviser(self):
        result = revise_sop_fallback(_SEMANTIC_SOP, ["Check CGPA"], "Change my CGPA from 8 to 9.")
        assert "CGPA of 9" in result["sop_text"]
        assert "CGPA of 8" not in result["sop_text"]
        assert result["change_note"]  # non-empty note confirms the edit was communicated

    def test_degree_change_via_reviser(self):
        result = revise_sop_fallback(_SEMANTIC_SOP, [], "I studied BCA, not BTech. Fix it.")
        assert "BCA" in result["sop_text"]
        assert "B.Tech" not in result["sop_text"]

    def test_deletion_via_reviser(self):
        result = revise_sop_fallback(_SEMANTIC_SOP, [], "Remove the paragraph about my internship.")
        assert "Zeta" not in result["sop_text"]

    def test_no_rigid_error_message(self):
        """The old 'check the exact wording' error must never appear."""
        result = revise_sop_fallback(_SEMANTIC_SOP, [], "Change my CGPA from 8 to 9.")
        assert "check the exact wording" not in result["change_note"].lower()
        assert "must match the draft" not in result["change_note"].lower()

    def test_change_note_is_student_friendly(self):
        result = revise_sop_fallback(_SEMANTIC_SOP, [], "Change my CGPA from 8 to 9.")
        note = result["change_note"]
        banned = ("Traceback", "Exception", "API key", "fallback", "regex")
        for fragment in banned:
            assert fragment not in note, f"leaked: {fragment}"

