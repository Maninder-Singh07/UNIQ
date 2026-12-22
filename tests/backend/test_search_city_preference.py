"""
Regression tests for two search bugs:

1. preferredCity was a HARD filter in strict_filter, so selecting
   USA+Canada with preferredCity=Toronto returned Toronto-only
   results. The city must only boost ranking; matches elsewhere in
   the selected countries must still show.
2. 'Toronto Metropolitan University' and
   'Toronto Metropolitan University (TMU)' both appeared in results
   because de-duplication keyed on the exact name. Dedupe must use
   normalized name+city+country and keep the best variant.
"""

from src.backend.core import models as m
from src.backend.services.university_service import search


def _payload(**overrides):
    payload = {
        "budgetText": "60000 USD",
        "gradingSystem": "Percentage",
        "gradingValue": "85",
        "targetCourse": "Computer Science",
        "preferredCountries": ["USA", "Canada"],
        "preferredCity": "Toronto",
        "degreeLevel": "Master's",
        "homeCountry": "India",
        "englishTests": {"IELTS Academic": 7.5},
        "intakeSession": "Fall 2026",
    }
    payload.update(overrides)
    return payload


def _student(**overrides):
    fields = dict(
        target_course="Computer Science",
        degree_level="Master's",
        preferred_countries=["USA", "Canada"],
        preferred_city="Toronto",
        budget_per_year_usd=60000,
        home_country="India",
        cgpa_percent=85,
        intake_session="Fall 2026",
        english_tests={"IELTS Academic": 7.5},
    )
    fields.update(overrides)
    return m.StudentProfile(**fields)


class TestPreferredCityIsBoostNotFilter:
    def test_search_shows_usa_and_canada_despite_toronto_preference(self):
        data = search(_payload())
        ranked = data["ranked"]
        assert ranked, "expected ranked results"
        countries = {r["university"]["country"] for r in ranked}
        assert countries == {"USA", "Canada"}
        cities = {r["university"]["city"] for r in ranked}
        assert "Toronto" in cities
        # Non-Toronto matches in BOTH selected countries survive.
        assert any(r["university"]["country"] == "Canada"
                   and r["university"]["city"] != "Toronto" for r in ranked)
        assert any(r["university"]["country"] == "USA" for r in ranked)
        # Far more than the Toronto-only set the old hard filter gave (7).
        assert data["nRanked"] > 50

    def test_strict_filter_keeps_country_and_degree_hard_but_not_city(self):
        matches = m.strict_filter(_student(), allow_broader=False)
        assert matches
        assert {u.country for u in matches} == {"USA", "Canada"}
        assert {u.degree_level for u in matches} == {"Master's"}
        assert any(u.city == "Toronto" for u in matches)
        assert any(u.country == "USA" for u in matches)
        assert any(u.country == "Canada" and u.city != "Toronto"
                   for u in matches)

    def test_unresolvable_city_still_shows_selected_country_matches(self):
        data = search(_payload(preferredCity="Atlantis"))
        assert data["nRanked"] > 50
        assert "Atlantis" in data["searchNote"]
        assert {r["university"]["country"] for r in data["ranked"]} == \
            {"USA", "Canada"}


class TestPreferredCityBoostsRanking:
    def _profile(self, **updates):
        base = next(u for u in m.UNIVERSITY_DB
                    if u.name == "University of Toronto"
                    and u.course_name == "Computer Science"
                    and u.degree_level == "Master's")
        return base.model_copy(update=updates)

    def test_toronto_outscores_identical_non_toronto_profile(self):
        student = _student()
        toronto = m.score_one(self._profile(), student)
        boston = m.score_one(
            self._profile(name="Example University", city="Boston",
                          country="USA"), student)
        assert toronto.pillar_scores["location"] == 100
        assert boston.pillar_scores["location"] == 65
        assert toronto.fit_score > boston.fit_score
        assert any("preferred city" in reason for reason in toronto.reasons)

    def test_no_city_preference_keeps_full_country_location_score(self):
        result = m.score_one(self._profile(),
                             _student(preferred_city=""))
        assert result.pillar_scores["location"] == 100

    def test_city_match_does_not_override_country_selection(self):
        # Toronto, Canada must not get the city boost when only the
        # USA was selected.
        result = m.score_one(self._profile(),
                             _student(preferred_countries=["USA"]))
        assert result.pillar_scores["location"] == 15


class TestInstitutionDedupe:
    def test_search_returns_toronto_metropolitan_university_once(self):
        data = search(_payload())
        rows = [r["university"] for r in data["ranked"]] + \
               [e["university"] for e in data["excluded"]]
        tmu = [u for u in rows if "Toronto Metropolitan" in u["name"]]
        assert [u["name"] for u in tmu] == ["Toronto Metropolitan University"]
        # And no normalized duplicates of any institution in the results.
        keys = [(m._normalized_institution_name(u["name"]),
                 u["city"].lower(), u["country"].lower(),
                 u["degreeLevel"].lower()) for u in rows]
        assert len(keys) == len(set(keys))

    def test_strict_filter_dedupes_normalized_name_city_country(self, monkeypatch):
        base = next(u for u in m.UNIVERSITY_DB
                    if u.name == "Toronto Metropolitan University"
                    and u.course_name == "Computer Science"
                    and u.degree_level == "Master's")
        variants = [
            # Same institution, parenthetical acronym + worse QS rank.
            base.model_copy(update={"name": "Example University (EU)",
                                    "qs_rank": 900}),
            # Same institution, canonical name + best QS rank: keep this.
            base.model_copy(update={"name": "Example University",
                                    "qs_rank": 500}),
            # Same institution again, shouting case.
            base.model_copy(update={"name": "EXAMPLE UNIVERSITY",
                                    "qs_rank": 500}),
            # Same name, different city: a distinct campus, keep.
            base.model_copy(update={"name": "Example University",
                                    "city": "Vancouver", "qs_rank": 500}),
            # Same name+city, different country: distinct, keep.
            base.model_copy(update={"name": "Example University",
                                    "country": "USA", "qs_rank": 500}),
        ]
        monkeypatch.setattr(m, "UNIVERSITY_DB", variants)
        matches = m.strict_filter(_student(), allow_broader=False)
        assert len(matches) == 3
        toronto_canada = [u for u in matches
                          if u.city == "Toronto" and u.country == "Canada"]
        assert len(toronto_canada) == 1
        assert toronto_canada[0].name == "Example University"
        assert toronto_canada[0].qs_rank == 500

    def test_rank_with_eligibility_dedupes_variants_keeping_best(self):
        variants = [u for u in m.UNIVERSITY_DB
                    if "Toronto Metropolitan" in u.name
                    and u.course_name == "Computer Science"
                    and u.degree_level == "Master's"]
        assert len(variants) == 2  # both seed variants exist
        report = m.rank_with_eligibility(variants, _student())
        assert len(report.ranked) == 1
        assert report.excluded == []
        best_fit = max(m.score_one(u, _student()).fit_score for u in variants)
        assert report.ranked[0].fit_score == best_fit
