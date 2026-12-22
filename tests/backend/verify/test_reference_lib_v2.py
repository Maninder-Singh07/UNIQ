"""Phase 2 reference-library tests: schema, lookup, versioning, safety.

The library is the trust boundary of reference learning: these tests pin
that (a) profiles are resolution-independent normalized descriptors,
(b) lookup never depends on the applicant's declared labels,
(c) versioning keeps history, and (d) missing/corrupt files degrade to an
empty library instead of crashing or inferring fraud.
"""

import json
import os
import tempfile

import pytest

from src.backend.modules.verify.references import (
    CertPattern,
    LayoutRegion,
    PageProfile,
    ReferenceLibrary,
    load_default_library,
)
from src.backend.modules.verify.references.registry import DEFAULT_LIBRARY_PATH


def _profile(institution="TestBoard", doc_type="tenth_marksheet", version_id="v1"):
    return PageProfile(
        institution=institution,
        doc_type=doc_type,
        version_id=version_id,
        years=(2016, 2030),
        aspect=0.707,
        regions=[
            LayoutRegion(
                name="header_logo", purpose="logo",
                x=0.3, y=0.03, w=0.4, h=0.1,
            )
        ],
        expected_fields=["name", "roll_number"],
        cert_patterns=[
            CertPattern(pattern=r"TB/20\d{2}/\d{5}", format_label="TestBoard roll no")
        ],
        colophon_keys=["TestBoard", "All India Test Examination"],
    )


class TestGeometry:
    def test_iou_identical_regions(self):
        a = LayoutRegion(name="a", purpose="seal", x=0.1, y=0.1, w=0.2, h=0.2)
        assert a.overlaps(a) == pytest.approx(1.0)

    def test_iou_disjoint_regions(self):
        a = LayoutRegion(name="a", purpose="seal", x=0.0, y=0.0, w=0.2, h=0.2)
        b = LayoutRegion(name="b", purpose="seal", x=0.8, y=0.8, w=0.2, h=0.2)
        assert a.overlaps(b) == pytest.approx(0.0)

    def test_iou_partial_overlap(self):
        a = LayoutRegion(name="a", purpose="seal", x=0.0, y=0.0, w=0.2, h=0.2)
        b = LayoutRegion(name="b", purpose="seal", x=0.1, y=0.1, w=0.2, h=0.2)
        # intersection 0.1*0.1=0.01, union 0.04+0.04-0.01=0.07
        assert a.overlaps(b) == pytest.approx(0.01 / 0.07)

    def test_center_distance(self):
        a = LayoutRegion(name="a", purpose="text", x=0.0, y=0.0, w=0.2, h=0.2)
        b = LayoutRegion(name="b", purpose="text", x=0.8, y=0.8, w=0.2, h=0.2)
        # centers (0.1,0.1) vs (0.9,0.9): sqrt(2*0.64)
        assert a.distance(b) == pytest.approx((2 * 0.64) ** 0.5)


class TestProfileBehaviour:
    def test_covers_year_none_matches(self):
        assert _profile().covers_year(None) is True

    def test_covers_year_inside_and_outside(self):
        p = _profile()
        assert p.covers_year(2024) is True
        assert p.covers_year(1999) is False

    def test_cert_pattern_match_and_miss(self):
        p = _profile()
        assert p.cert_matches("TB/2024/12345") is True
        assert p.cert_matches("XX/2024/12345") is False
        assert p.cert_matches("TB/2024/12A45") is False

    def test_roundtrip_serialization(self):
        p = _profile()
        restored = PageProfile.from_dict(json.loads(json.dumps(p.to_dict())))
        assert restored.institution == p.institution
        assert restored.doc_type == p.doc_type
        assert restored.years == p.years
        assert restored.aspect == p.aspect
        assert [r.name for r in restored.regions] == [r.name for r in p.regions]
        assert restored.regions[0].tolerance == p.regions[0].tolerance
        assert restored.cert_matches("TB/2024/12345") is True
        assert restored.colophon_keys == p.colophon_keys
        assert restored.is_mock is True

    def test_from_dict_tolerates_omissions(self):
        restored = PageProfile.from_dict(
            {"institution": "X", "doc_type": "id_proof"}
        )
        assert restored.years == (1900, 2999)
        assert restored.regions == []
        assert restored.typography.body_height_ratio == pytest.approx(0.012)


class TestRegistry:
    def test_seeded_library_loads(self):
        if not os.path.exists(DEFAULT_LIBRARY_PATH):
            pytest.skip("seeded library file not present")
        lib = load_default_library()
        assert len(lib) >= 1
        assert all(p.is_mock for p in lib.all_profiles())

    def test_lookup_is_case_insensitive_on_institution(self):
        lib = ReferenceLibrary(profiles=[_profile()])
        hits = lib.lookup(institution="testboard")
        assert len(hits) == 1
        assert hits[0].institution == "TestBoard"

    def test_lookup_filters_doc_type_and_year(self):
        lib = ReferenceLibrary(profiles=[_profile()])
        assert lib.lookup(doc_type="tenth_marksheet", year=2024)
        assert lib.lookup(doc_type="passport") == []
        assert lib.lookup(year=1999) == []

    def test_lookup_with_no_criteria_returns_everything(self):
        lib = ReferenceLibrary(profiles=[_profile()])
        assert len(lib.lookup()) == 1

    def test_missing_file_yields_empty_library(self):
        lib = ReferenceLibrary.load(os.path.join(tempfile.gettempdir(), "nope.json"))
        assert len(lib) == 0
        assert lib.lookup() == []

    def test_corrupt_file_yields_empty_library(self):
        fd, path = tempfile.mkstemp(suffix=".json")
        with os.fdopen(fd, "w") as fh:
            fh.write("{not json")
        try:
            lib = ReferenceLibrary.load(path)
            assert len(lib) == 0
        finally:
            os.unlink(path)

    def test_add_reference_versions_on_collision(self):
        lib = ReferenceLibrary(profiles=[_profile()])
        stored = lib.add_reference(_profile())          # same v1 -> v2
        assert stored.version_id == "v2"
        stored2 = lib.add_reference(_profile(version_id="v3"))
        assert stored2.version_id == "v3"
        stored3 = lib.add_reference(_profile())          # v1..v3 taken -> v4
        assert stored3.version_id == "v4"
        assert len(lib) == 4

    def test_add_reference_keeps_history(self):
        lib = ReferenceLibrary(profiles=[_profile()])
        lib.add_reference(_profile())
        hits = lib.lookup(doc_type="tenth_marksheet")
        assert {p.version_id for p in hits} == {"v1", "v2"}

    def test_add_reference_rejects_blanks(self):
        lib = ReferenceLibrary()
        with pytest.raises(ValueError):
            lib.add_reference(_profile(institution="   "))
        with pytest.raises(ValueError):
            lib.add_reference(_profile(doc_type=""))

    def test_save_and_reload_roundtrip(self):
        fd, path = tempfile.mkstemp(suffix=".json")
        os.close(fd)
        try:
            lib = ReferenceLibrary(profiles=[_profile()], path=path)
            assert lib.save() is True
            reloaded = ReferenceLibrary.load(path)
            assert len(reloaded) == 1
            assert reloaded.lookup(doc_type="tenth_marksheet")[0].institution == "TestBoard"
        finally:
            os.unlink(path)

    def test_save_without_path_returns_false(self):
        assert ReferenceLibrary(profiles=[]).save() is False

    def test_inventory_exposes_mock_labelling(self):
        lib = ReferenceLibrary(profiles=[_profile()])
        inv = lib.inventory()
        assert inv[0]["is_mock"] is True
        assert inv[0]["regions"] == 1
        assert "institution" in inv[0] and "doc_type" in inv[0]

