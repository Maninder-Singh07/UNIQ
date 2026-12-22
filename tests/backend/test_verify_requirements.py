"""University-specific document requirements (country/system + degree)."""
from src.backend.modules.verify.services.requirements import (
    requirements_for, requirements_for_university_key)
from src.backend.core.models import UNIVERSITY_DB, profile_key


def types(p):
    return [d["doc_type"] for d in p["required_documents"]]


def test_us_masters():
    p = requirements_for("USA", "Master's", home_country="India")
    t = types(p)
    assert "bachelor_transcript" in t and "degree_certificate" in t
    assert "tenth_marksheet" not in t
    lor = next(d for d in p["documents"] if d["doc_type"] == "recommendation_letter")
    assert lor["count"] == 3
    assert "Common App" in p["application_system"] or "portal" in p["application_system"]


def test_uk_bachelors_no_bachelor_transcript():
    p = requirements_for("United Kingdom", "Bachelor's", home_country="India")
    t = types(p)
    assert "bachelor_transcript" not in t  # VERIFIED was unreachable before
    assert "personal_statement" in t and "sop" not in t
    lor = next(d for d in p["documents"] if d["doc_type"] == "recommendation_letter")
    assert lor["count"] == 1 and "UCAS" in p["application_system"]


def test_germany_masters_aps_for_indian():
    p = requirements_for("Germany", "Master's", home_country="India")
    assert "aps_certificate" in types(p)
    assert "uni-assist" in p["application_system"]
    p2 = requirements_for("Germany", "Master's", home_country="Nepal")
    assert "aps_certificate" not in types(p2)


def test_lists_differ():
    a = set(types(requirements_for("USA", "Master's")))
    b = set(types(requirements_for("United Kingdom", "Bachelor's")))
    c = set(types(requirements_for("Germany", "Master's", home_country="India")))
    assert a != b != c and a != c


def test_discovery_key_resolution():
    for country, degree in [("USA", "Master's"), ("United Kingdom", "Bachelor's"),
                            ("Germany", "Master's")]:
        u = next(x for x in UNIVERSITY_DB
                 if x.country == country and x.degree_level == degree)
        p = requirements_for_university_key(profile_key(u), "India")
        assert p and p["university_name"] == u.name
        assert p["degree_level"] == degree and p["required_documents"]


def test_optional_never_required():
    p = requirements_for("USA", "Master's")
    assert all(d["required"] for d in p["required_documents"])
    assert all(not d["required"] for d in p["optional_documents"])
    # every doc carries an Apply canonical type for carry-over
    assert all(d["apply_doc_type"] for d in p["documents"])
