"""Free-wins module: readiness score, scholarship matching, SOP
evidence checker, one-profile-every-application + verified badge.

Self-contained like the sop/verify/apply modules; the only coupling is
the router include in api/routes.py and the shared require_api_key.
"""
from .api import router
from .readiness import compute_readiness, evaluate_applications, verified_badge
from .scholarships import catalogue, match_scholarships
from .sop_evidence import check_sop_evidence

__all__ = [
    "router", "compute_readiness", "evaluate_applications",
    "verified_badge", "catalogue", "match_scholarships",
    "check_sop_evidence",
]
