"""Expansion batch 1: CA/AU/IE/NL corridor, suspensions, honest conditions."""
from src.backend.core import verified as v


def student(countries):
    from src.backend.core.models import StudentProfile
    return StudentProfile(
        target_course="Computer Science", degree_level="Master's",
        preferred_countries=countries, budget_per_year_usd=40000,
        home_country="India", grading_system="Percentage",
        grading_value=75, cgpa_percent=75, intake_session="Fall 2027",
        english_tests={"IELTS Academic": 6.5}, backlogs=0)


def test_store_counts():
    recs = v.load_verified_programmes()
    usable = [r for r in recs if r["status"] == "verified"]
    assert len(recs) == 111
    assert len(usable) == 105
    countries = {r["country"] for r in usable}
    assert countries == {"Germany", "United Kingdom", "Canada",
                         "Australia", "Ireland", "Netherlands"}
    # no ranked record lacks tuition or IELTS (red-team P0)
    new = [r for r in usable if r["country"] not in ("Germany", "United Kingdom")]
    assert all(r["tuition_amount"] is not None and
               r["ielts_overall"] is not None for r in new)


def test_new_country_results_have_totals():
    for country in ("Canada", "Australia", "Ireland", "Netherlands"):
        results = v.verified_results(student([country]))
        assert results, country
        assert all(r["university"]["country"] == country for r in results)
        for r in results:
            if not (r["verified"]["totalProgrammeInr"]
                    or r["verified"]["perYearInr"]):
                # total-tuition + unknown duration: honest unknown
                assert r["budgetStatus"] == "unknown", (country, r)


def test_prior_year_tuition_and_subscore_unknown_named():
    results = v.verified_results(student(["Canada"]))
    text = " ".join(c for r in results for c in
                    r["verified"]["conditions"])
    assert "entry price" in text or "subscore" in text.lower()


def test_recheck_dates_staggered():
    recs = v.load_verified_programmes()
    from collections import Counter
    top = Counter(r["next_recheck_due"] for r in recs).most_common(1)[0]
    assert top[1] <= 40  # legacy cluster; new batch adds none to it
    new_dates = {r["next_recheck_due"] for r in recs
                 if r["country"] in ("Canada", "Australia", "Ireland",
                                     "Netherlands")}
    assert len(new_dates) >= 4
