"""Discovery identity ingest (batch 001): 481 identity-verified
institutions, 28 countries, into university search.

Honesty gates under test: exact separate counts (481 identity /
126 verified programmes at 115 institutions / 336 legacy, never one
merged headline), exact tier label, unknown programme/fee facts with
no modelled values and no prominence signal, dedupe against verified
and legacy rows, name/country/city search, fail-closed validation,
and server-side query validation on the route.
"""
import copy
import json

import pytest
from fastapi.testclient import TestClient

from src.backend.core.discovery_identity import (
    DATA_PATH, TIER_LABEL, DiscoveryIdentityError, identity_catalogue,
    load_identity_institutions, validate_batch)
from src.backend.core.ratelimit import reset_rate_limits
from src.backend.core.university_search import search_universities
from src.backend.core.verified import load_verified_programmes
from src.backend.main import app

RECORDS = load_verified_programmes()
IDENTITY = load_identity_institutions()
BANNED_RESULT_KEYS = {
    "tuitionDisplay", "livingDisplay", "totalDisplay", "ieltsOverall",
    "englishCefr", "durationMonths", "intakes", "applicationWindow",
    "prominence_signal_sitelinks", "prominenceSignalSitelinks",
}


@pytest.fixture(autouse=True)
def _clean():
    reset_rate_limits()
    yield
    reset_rate_limits()


@pytest.fixture()
def client():
    with TestClient(app) as c:
        yield c


def test_ingest_exact_counts_and_countries():
    assert len(IDENTITY) == 481
    assert len({r["country"] for r in IDENTITY}) == 28
    assert len({r["institution_id"] for r in IDENTITY}) == 481
    catalogue = identity_catalogue()
    assert catalogue == {
        "available": True, "institutions": 481, "countries": 28,
        "countryNames": catalogue["countryNames"], "label": TIER_LABEL}
    assert len(catalogue["countryNames"]) == 28


def test_every_identity_record_unknown_facts_no_prominence():
    for rec in IDENTITY:
        assert rec["programme_data"] == "unknown"
        assert rec["fees_eligibility_deadlines"] == "unknown"
        assert "prominence_signal_sitelinks" not in rec
        assert rec["checked_on"] == "2026-12-26"
        assert {s["source"] for s in rec["sources"]} == {"Wikidata", "ROR"}


def test_search_catalogue_counts_stay_separate():
    data = search_universities("Vaasa", records=RECORDS)
    assert data["catalogue"] == {
        "verifiedProgrammes": 126,
        "verifiedProgrammeInstitutions": 115,
        "identityVerifiedInstitutions": 481,
        "identityVerifiedCountries": 28,
        "identityTierAvailable": True,
        "legacyDiscoveryInstitutions": 336,
    }


def test_identity_result_label_and_no_fake_fees(client):
    data = client.get("/api/universities/search",
                      params={"q": "University of Vaasa"}).json()
    rows = [r for r in data["results"]
            if r["state"] == "identity-verified"]
    assert len(rows) == 1
    row = rows[0]
    assert row["tierLabel"] == \
        "Identity verified, programmes not yet verified"
    assert row["city"] == "Vaasa" and row["country"] == "Finland"
    assert row["checkedOn"] == "2026-12-26"
    assert row["programmeData"] == "unknown"
    assert row["feesEligibilityDeadlines"] == "unknown"
    assert row["matchScore"] is None and row["costBreakup"] is None
    assert row["programmeName"] is None
    assert not (BANNED_RESULT_KEYS & set(row))
    assert "unknown" in row["note"]


def test_search_by_city_and_country_browse(client):
    by_city = client.get("/api/universities/search",
                         params={"city": "Kyoto"}).json()
    assert by_city["results"]
    assert all(r["city"] == "Kyoto" for r in by_city["results"])
    assert any(r["institutionName"] == "Kyoto University"
               and r["state"] == "identity-verified"
               for r in by_city["results"])

    finland = client.get("/api/universities/search",
                         params={"country": "Finland",
                                 "limit": 50}).json()
    assert finland["counts"]["identityVerified"] == 12
    assert finland["counts"]["totalMatched"] == 12
    assert all(r["country"] == "Finland" for r in finland["results"])

    japan = client.get("/api/universities/search",
                       params={"q": "University", "country": "Japan",
                               "limit": 50}).json()
    assert japan["results"]
    assert all(r["country"] == "Japan" for r in japan["results"])
    assert all(r["state"] == "identity-verified"
               for r in japan["results"])


def test_dedupe_identity_suppressed_by_verified_and_legacy():
    identity = [{
        "institution_id": "disc-testpassau", "name": "University of Passau",
        "country": "Germany", "country_code": "DE", "city": "Passau",
        "official_website": "https://www.uni-passau.de",
        "checked_on": "2026-12-26", "sources": [],
    }, {
        "institution_id": "disc-testvaasa", "name": "University of Vaasa",
        "country": "Finland", "country_code": "FI", "city": "Vaasa",
        "official_website": "https://www.uwasa.fi",
        "checked_on": "2026-12-26", "sources": [],
    }]
    seed = [("University of Vaasa", "Finland", "Vaasa",
             "https://example.invalid", "Public University")]
    data = search_universities("Vaasa", records=RECORDS, seed=seed,
                               identity=identity, limit=50)
    vaasa = [r for r in data["results"]
             if r["institutionName"] == "University of Vaasa"]
    assert [r["state"] for r in vaasa] == ["identity-verified"]
    data = search_universities("Passau", records=RECORDS, seed=seed,
                               identity=identity, limit=50)
    passau_identity = [r for r in data["results"]
                       if r["institutionName"] == "University of Passau"
                       and r["state"] == "identity-verified"]
    assert passau_identity == []  # verified programme wins, no double


def test_verified_and_legacy_search_unchanged(client):
    passau = client.get("/api/universities/search",
                        params={"q": "Passau"}).json()
    assert passau["results"][0]["state"] == "verified-programme"
    assert passau["results"][0]["tierLabel"] == "Verified programme"
    assert passau["results"][0]["costBreakup"]["lines"]
    stanford = client.get("/api/universities/search",
                          params={"q": "Stanford University"}).json()
    assert stanford["results"][0]["state"] == "discovery-only"
    assert stanford["results"][0]["checkedOn"] is None


def test_meta_search_countries_wider_than_wizard(client):
    meta = client.get("/api/meta").json()
    assert len(meta["universitySearchCountries"]) == 28
    assert "Finland" in meta["universitySearchCountries"]
    assert "Japan" in meta["universitySearchCountries"]
    assert meta["identityVerifiedInstitutions"] == 481
    assert meta["identityVerifiedCountries"] == 28
    assert meta["identityTierLabel"] == TIER_LABEL
    # Wizard destinations unchanged: no modelled guidance invented
    # for identity-only countries.
    assert "Finland" not in meta["countries"]
    assert "Japan" not in meta["countries"]


def test_route_validation(client):
    assert client.get("/api/universities/search").status_code == 422
    assert client.get("/api/universities/search",
                      params={"q": "V"}).status_code == 422
    assert client.get("/api/universities/search",
                      params={"q": "Vaasa", "limit": 99}
                      ).status_code == 422
    assert client.get("/api/universities/search",
                      params={"country": "Finland"}).status_code == 200


def test_validation_fails_closed_on_drift():
    batch = json.loads(DATA_PATH.read_text(encoding="utf-8"))
    assert len(validate_batch(copy.deepcopy(batch))) == 481

    drifted = copy.deepcopy(batch)
    drifted["count"] = 482
    with pytest.raises(DiscoveryIdentityError):
        validate_batch(drifted)

    fake_fee = copy.deepcopy(batch)
    fake_fee["institutions"][0]["fees_eligibility_deadlines"] = "EUR 0"
    with pytest.raises(DiscoveryIdentityError):
        validate_batch(fake_fee)

    banned = copy.deepcopy(batch)
    banned["institutions"][0]["tuition"] = 1000
    with pytest.raises(DiscoveryIdentityError):
        validate_batch(banned)

    duplicate = copy.deepcopy(batch)
    duplicate["institutions"][1]["institution_id"] = \
        duplicate["institutions"][0]["institution_id"]
    with pytest.raises(DiscoveryIdentityError):
        validate_batch(duplicate)

    wrong_schema = copy.deepcopy(batch)
    wrong_schema["schema_version"] = "discovery-identity-v99"
    with pytest.raises(DiscoveryIdentityError):
        validate_batch(wrong_schema)
