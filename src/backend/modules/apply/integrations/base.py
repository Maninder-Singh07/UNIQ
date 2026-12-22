"""Integration adapters to the existing platform.

The Application Agent must NOT re-ask the student for information the platform
already holds. These adapters are the seam where the existing services plug
in:

  * ProfileService        -> existing student profile (auth'd user record)
  * UniversityService     -> University Discovery/Recommendation/Comparison agents
  * SopService            -> SOP Generation Agent
  * DocVerificationService-> Document Verification Agent

Version 1 ships in-process seed adapters so the module runs standalone. To go
live, implement the same protocol over HTTP (the settings carry service URLs)
or import the real services directly — nothing else changes.
"""

from __future__ import annotations

from typing import Optional, Protocol

from ..core.schemas import DocumentRecord, StudentProfile, UniversityRequirements


class ProfileService(Protocol):
    def get_profile(self, student_id: str) -> Optional[StudentProfile]: ...


class UniversityService(Protocol):
    def get_requirements(self, university_id: str) -> Optional[UniversityRequirements]: ...


class SopService(Protocol):
    def get_sop(self, student_id: str, university_id: str) -> Optional[str]: ...


class DocVerificationService(Protocol):
    def list_documents(self, student_id: str) -> list[DocumentRecord]: ...
    def verify_document(self, student_id: str, doc_type: str) -> DocumentRecord: ...
