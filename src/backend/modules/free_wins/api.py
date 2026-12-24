"""HTTP layer for the free-wins module (readiness / scholarships /
SOP evidence / verified badge). Mounted by api/routes.py with no prefix;
paths are absolute under /api/v1/... like the other embedded modules.
Auth matches the apply module: X-API-Key when one is configured.
"""
from __future__ import annotations

from datetime import date
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends
from ...core.beta_gate import require_document_sop_gate
from pydantic import BaseModel, ConfigDict, Field

from ...core.security import require_api_key
from .readiness import compute_readiness, evaluate_applications, verified_badge
from .scholarships import catalogue, match_scholarships
from .sop_evidence import check_sop_evidence

router = APIRouter(tags=["free-wins"])


class DocumentIn(BaseModel):
    model_config = ConfigDict(extra="allow")
    type: Optional[str] = Field(default=None, max_length=100)
    name: Optional[str] = Field(default=None, max_length=100)
    status: str = Field(default="missing", max_length=30)
    required: bool = True


class SopIn(BaseModel):
    score: Optional[float] = Field(default=None, ge=0, le=100)
    unsupported_claims: Optional[int] = Field(default=None, ge=0, le=1000)


class EnglishRequirementIn(BaseModel):
    test: str = Field(default="IELTS", max_length=30)
    required: float = Field(ge=0, le=200)


class ReadinessIn(BaseModel):
    profile: Dict[str, Any] = Field(default_factory=dict)
    documents: List[DocumentIn] = Field(default_factory=list, max_length=100)
    required_documents: Optional[List[str]] = Field(default=None,
                                                    max_length=100)
    sop: Optional[SopIn] = None
    deadline: Optional[str] = Field(default=None, max_length=30)
    english_requirement: Optional[EnglishRequirementIn] = None
    # Injectable for tests/reproducibility; defaults to today.
    today: Optional[str] = Field(default=None, max_length=30)


class ApplicationIn(BaseModel):
    model_config = ConfigDict(extra="allow")
    id: Optional[str] = Field(default=None, max_length=100)
    university: Optional[str] = Field(default=None, max_length=200)
    course: Optional[str] = Field(default=None, max_length=200)
    documents: List[DocumentIn] = Field(default_factory=list, max_length=100)
    required_documents: Optional[List[str]] = Field(default=None,
                                                    max_length=100)
    sop: Optional[SopIn] = None
    deadline: Optional[str] = Field(default=None, max_length=30)
    english_requirement: Optional[EnglishRequirementIn] = None


class EvaluateIn(BaseModel):
    profile: Dict[str, Any] = Field(default_factory=dict)
    applications: List[ApplicationIn] = Field(default_factory=list,
                                              max_length=50)
    today: Optional[str] = Field(default=None, max_length=30)


class ScholarshipMatchIn(BaseModel):
    profile: Dict[str, Any] = Field(default_factory=dict)
    limit: int = Field(default=10, ge=1, le=50)


class SopEvidenceIn(BaseModel):
    sop_text: str = Field(max_length=30000)
    profile: Dict[str, Any] = Field(default_factory=dict)
    target: Optional[Dict[str, Any]] = None
    verified_entities: Optional[List[str]] = Field(default=None,
                                                   max_length=200)


def _today(value: Optional[str]) -> Optional[date]:
    if not value:
        return None
    try:
        return date.fromisoformat(value[:10])
    except ValueError:
        return None


@router.get("/api/v1/free-wins/health")
def health() -> Dict[str, str]:
    return {"status": "ok", "module": "free-wins"}


@router.post("/api/v1/readiness", dependencies=[Depends(require_api_key), Depends(require_document_sop_gate)])
def readiness(payload: ReadinessIn) -> Dict[str, Any]:
    """Application readiness score (0-100) with breakdown + badge."""
    result = compute_readiness(
        payload.profile,
        documents=[d.model_dump() for d in payload.documents],
        required_documents=payload.required_documents,
        sop=payload.sop.model_dump() if payload.sop else None,
        deadline=payload.deadline,
        english_requirement=(payload.english_requirement.model_dump()
                             if payload.english_requirement else None),
        today=_today(payload.today))
    return {**result, "badge": verified_badge(result)}


@router.post("/api/v1/applications/evaluate",
             dependencies=[Depends(require_api_key), Depends(require_document_sop_gate)])
def evaluate(payload: EvaluateIn) -> Dict[str, Any]:
    """One profile evaluated against every application at once."""
    apps = []
    for app in payload.applications:
        data = app.model_dump()
        apps.append(data)
    return evaluate_applications(payload.profile, apps,
                                 today=_today(payload.today))


@router.get("/api/v1/scholarships", dependencies=[Depends(require_api_key)])
def scholarships() -> Dict[str, Any]:
    """The curated catalogue with its honest source note."""
    return catalogue()


@router.post("/api/v1/scholarships/match",
             dependencies=[Depends(require_api_key),
                           Depends(require_document_sop_gate)])
def scholarships_match(payload: ScholarshipMatchIn) -> Dict[str, Any]:
    return match_scholarships(payload.profile, limit=payload.limit)


@router.post("/api/v1/sop/evidence-check",
             dependencies=[Depends(require_api_key), Depends(require_document_sop_gate)])
def sop_evidence(payload: SopEvidenceIn) -> Dict[str, Any]:
    """Each SOP claim mapped to a profile fact, or flagged unsupported."""
    return check_sop_evidence(
        payload.sop_text, payload.profile, target=payload.target,
        verified_entities=set(payload.verified_entities or []))
