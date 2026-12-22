"""Student Profile Loader.

Fetches the student's profile via the injected ProfileService adapter and
enriches it with the SOP (via SopService) so no downstream module has to know
where each piece of data lives.
"""

from __future__ import annotations

from ..core.audit import AuditLogger
from ..core.exceptions import NotFoundError
from ..core.schemas import StudentProfile
from ..integrations.base import ProfileService, SopService


def _humanize_student_id(student_id: str) -> str:
    """Derive a display name from a live student id.

    The frontend builds ids as ``LIVE-<slug-of-full-name>`` (lib/apply.ts /
    lib/verify.ts), so the student's own name can be recovered. Verified
    documents remain the authoritative source for the name during
    verification; this is only a bootstrap so Apply Now works immediately.
    """
    base = student_id
    if base.upper().startswith("LIVE-"):
        base = base[len("LIVE-"):]
    tokens = [t for t in base.replace("_", "-").split("-") if t]
    return " ".join(t.capitalize() for t in tokens) or student_id


class StudentProfileLoader:
    def __init__(
        self,
        profile_service: ProfileService,
        sop_service: SopService,
        audit: AuditLogger,
    ) -> None:
        self._profiles = profile_service
        self._sops = sop_service
        self._audit = audit

    def load(self, application_id: str, student_id: str, university_id: str) -> StudentProfile:
        profile = self._profiles.get_profile(student_id)
        if profile is None:
            # Apply Now must work directly for first-time students with no
            # stored profile: bootstrap a minimal profile from the student id
            # so the workflow starts and collects real information
            # just-in-time (pausing only for what the application genuinely
            # needs). Missing details are requested during the run, never
            # up-front as a gate.
            self._audit.log(application_id, "profile_bootstrapped", student_id)
            profile = StudentProfile(
                student_id=student_id,
                full_name=_humanize_student_id(student_id),
                email="",
            )

        if not (profile.full_name or "").strip():
            profile.full_name = _humanize_student_id(student_id)

        # Reuse the SOP already produced by the SOP Generation Agent rather
        # than asking the student to paste it again.
        if not profile.sop_text:
            profile.sop_text = self._sops.get_sop(student_id, university_id)

        self._audit.log(application_id, "profile_loaded", profile.full_name)
        return profile
