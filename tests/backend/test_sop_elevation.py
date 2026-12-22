"""SOP elevation tests: faculty-paper grounding, voice profile, AI policy.

All network access is mocked through the injectable transport -- these
tests never call OpenAlex/Semantic Scholar and never read .env.
"""
from types import SimpleNamespace
from urllib.parse import parse_qs, urlparse

from src.backend.modules.sop.api.adapters import to_domain_generation_options
from src.backend.modules.sop.api.schemas import GenerationOptions as WireOptions
from src.backend.modules.sop.domain.models import (
    StudentAnswers, UniversityInsights, UniversityTarget)
from src.backend.modules.sop.prompts.generation import (
    build_generation_user_prompt)
from src.backend.modules.sop.services import ai_policy, faculty_papers, voice_profile
from src.backend.modules.sop.services.sop_service import (
    GenerationOptions, SOPService)

TARGET = UniversityTarget("University of Melbourne",
                          "Master of Data Science", "Australia", "Master's")
ANSWERS = StudentAnswers(
    full_name="Asha Rao",
    current_education="BCA, CGPA 7.98/10",
    research_or_projects="Document verification pipeline for 1200 students; "
                         "verification errors fell from 18% to 4%",
    knowledge_gap="I need formal training in statistical learning and "
                  "document verification to scale what I built",
    why_this_field="I became interested through a project I built",
    why_this_university="Its data systems research matches my verification work",
    career_goals_short_term="Software engineering role in industry",
)

SAMPLE = (
    "I built the first version in a weekend. It broke. The hostel office "
    "kept a paper register, and every evening someone copied names into a "
    "spreadsheet by hand, so I wrote a small form that checked entries "
    "against the mess list before saving them. That helped, but it wasn't "
    "enough. Students shared phones. Names were spelled three ways. I "
    "added a fuzzy match and watched the error rate for a week, and when "
    "it dropped I finally trusted the numbers. However, the hard part was "
    "never the code. It was getting people to change a habit they had "
    "followed for years, and I learned that slowly, one complaint at a "
    "time. I still keep the first notebook. The pages are full of crossed "
    "out queries. Some of them are embarrassing now. But they show me how "
    "I think when a system fails in front of real users, and that is the "
    "part I want to study properly, with better tools and harder problems. "
    "Later I rebuilt the same idea for the library desk. It took two days. "
    "The first version had taken two months, mostly because I kept guessing "
    "what people needed instead of watching them work, and that difference "
    "still shapes how I start any project now. I ask who will use it. I "
    "watch them struggle. Then I write the smallest thing that removes the "
    "struggle, and I measure whether it actually did."
)


def _openalex_transport(url, headers):
    parsed = urlparse(url)
    if parsed.path.endswith("/institutions"):
        return {"results": [
            {"id": "https://openalex.org/I111", "display_name": "Melbourne Polytechnic"},
            {"id": "https://openalex.org/I222",
             "display_name": "University of Melbourne"}]}
    if parsed.path.endswith("/works"):
        qs = parse_qs(parsed.query)
        assert "authorships.institutions.id:I222" in qs["filter"][0]
        return {"results": [{
            "id": "https://openalex.org/W1",
            "title": "Statistical learning for document verification",
            "publication_year": 2025, "cited_by_count": 42,
            "doi": "https://doi.org/10.1000/example",
            "topics": [{"display_name": "Document Analysis"}],
            "authorships": [
                {"author": {"display_name": "Jane Verified"},
                 "institutions": [{"id": "https://openalex.org/I222"}]},
                {"author": {"display_name": "External Coauthor"},
                 "institutions": [{"id": "https://openalex.org/I999"}]},
            ]}]}
    raise AssertionError(url)


class TestFacultyPapers:
    def test_openalex_verified_affiliation_only(self):
        result = faculty_papers.lookup_faculty(
            TARGET.university_name, TARGET.course_name,
            student_texts=[ANSWERS.knowledge_gap],
            transport=_openalex_transport, use_cache=False)
        assert result.status == "ok"
        names = [f.name for f in result.faculty]
        assert names == ["Jane Verified"]  # external co-author excluded
        assert result.verified_faculty[0].matched_papers[0].year == 2025
        block = faculty_papers.format_fit_context(result)
        assert "Jane Verified" in block and "AT MOST TWO" in block
        assert "verify" in block.lower()

    def test_unresolved_institution_suggests_nobody(self):
        def transport(url, headers):
            if "/institutions" in url:
                return {"results": [{"id": "https://openalex.org/I1",
                                     "display_name": "Totally Different College"}]}
            return {"data": []}  # semantic scholar fallback: nothing
        result = faculty_papers.lookup_faculty(
            "University of Melbourne", "Data Science",
            transport=transport, use_cache=False)
        assert result.faculty == []
        assert faculty_papers.format_fit_context(result) == ""

    def test_semantic_fallback_unverified_not_in_prompt(self):
        def transport(url, headers):
            if "openalex" in url:
                raise ConnectionError("down")
            return {"data": [{
                "title": "Verification at scale", "year": 2024,
                "citationCount": 10, "externalIds": {"DOI": "10.1/x"},
                "authors": [{"name": "Maybe Faculty", "affiliations": []}]}]}
        result = faculty_papers.lookup_faculty(
            "University of Melbourne", "Data Science",
            transport=transport, use_cache=False)
        assert [f.name for f in result.faculty] == ["Maybe Faculty"]
        assert result.verified_faculty == []
        # Unverified affiliation must never reach the generation prompt.
        assert faculty_papers.format_fit_context(result) == ""
        assert "manually" in result.notes

    def test_total_failure_never_raises(self):
        def transport(url, headers):
            raise TimeoutError("slow")
        result = faculty_papers.lookup_faculty(
            "University of Melbourne", transport=transport, use_cache=False)
        assert result.status in ("failed", "no_results")
        assert result.faculty == []

    def test_enrich_insights_keeps_client_insights_untrusted(self):
        result = faculty_papers.lookup_faculty(
            TARGET.university_name, TARGET.course_name,
            transport=_openalex_transport, use_cache=False)
        insights = UniversityInsights(used_live_research=False,
                                      research_status="client_supplied")
        faculty_papers.enrich_insights(insights, result)
        assert "Jane Verified" in insights.verified_entities
        assert insights.used_live_research is False  # not flipped


class TestVoiceProfile:
    def test_profile_extracts_rhythm_not_text(self):
        profile = voice_profile.extract_voice_profile(SAMPLE)
        assert profile.confidence in ("medium", "high")
        assert profile.mean_sentence_words > 0
        assert profile.directives
        block = voice_profile.format_voice_context(profile)
        assert "VOICE PROFILE" in block
        # No verbatim sample phrase leaks into the prompt block.
        assert "hostel office" not in block
        assert "crossed" not in block

    def test_thin_sample_is_insufficient(self):
        profile = voice_profile.extract_voice_profile("I like computers a lot.")
        assert profile.confidence == "insufficient"
        assert voice_profile.format_voice_context(profile) == ""

    def test_style_match_scores_close_vs_far(self):
        profile = voice_profile.extract_voice_profile(SAMPLE)
        close = voice_profile.style_match(profile, SAMPLE)
        far_text = ("Furthermore, the aforementioned methodology demonstrates "
                    "considerable efficacy across numerous heterogeneous "
                    "operational contexts and institutional configurations. "
                    ) * 8
        far = voice_profile.style_match(profile, far_text)
        assert close["score"] > far["score"]


class TestAiPolicy:
    def test_cornell_primary_disclosure(self):
        policy = ai_policy.policy_for("Cornell University")
        assert policy["verified_primary"] is True
        assert policy["stance"] == "drafting_prohibited_disclosure"
        assert "disclosure" in ai_policy.policy_warning("Cornell University")

    def test_unknown_is_not_allowed(self):
        policy = ai_policy.policy_for("University of Melbourne")
        assert policy["stance"] == "unknown"
        assert "does not mean" in policy["summary"]


def _service(tmp_path):
    settings = SimpleNamespace(
        llm_provider=(None, None, "template"), llm_timeout_seconds=5,
        llm_max_retries=0, research_enabled=False,
        research_max_pages=1, research_page_timeout_seconds=1,
        research_max_results_per_query=1, default_word_target=700,
        generation_temperature=0.7, revision_temperature=0.6,
        critic_threshold=80, critic_max_iterations=0,
        versions_dir=str(tmp_path), debug=False)
    return SOPService(settings)


class TestServiceWiring:
    def test_generate_with_enrichment_and_voice(self, tmp_path):
        outcome = _service(tmp_path).generate(
            TARGET, ANSWERS,
            options=GenerationOptions(
                research=False, allow_ai=False, faculty_enrichment=True,
                writing_sample=SAMPLE,
                faculty_transport=_openalex_transport))
        assert outcome.faculty_fit["status"] == "ok"
        assert outcome.voice_profile["confidence"] in ("medium", "high")
        assert outcome.voice_match is not None
        assert outcome.ai_policy["stance"] == "unknown"
        assert any("AI-use rules" in w for w in outcome.warnings)
        # Template mode still produces a draft; enrichment is additive.
        assert outcome.draft.sop_text

    def test_generate_defaults_unchanged(self, tmp_path):
        outcome = _service(tmp_path).generate(
            TARGET, ANSWERS,
            options=GenerationOptions(research=False, allow_ai=False))
        assert outcome.faculty_fit is None
        assert outcome.voice_profile is None

    def test_wire_options_round_trip(self):
        opts = to_domain_generation_options(WireOptions(
            research=False, faculty_enrichment=True, writing_sample=SAMPLE))
        assert opts.faculty_enrichment is True
        assert opts.writing_sample == SAMPLE

    def test_prompt_blocks_appended_not_in_payload(self):
        prompt = build_generation_user_prompt(
            target=TARGET.to_dict(), answers=ANSWERS.to_dict(),
            insights=UniversityInsights().to_dict(), word_target=700,
            extra_context_blocks=["VERIFIED FACULTY-PAPER FIT block"])
        assert "VERIFIED FACULTY-PAPER FIT block" in prompt
