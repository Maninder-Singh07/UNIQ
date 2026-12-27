"""
API Routes - FastAPI endpoints for the Study Abroad platform.

Handles all HTTP endpoints and delegates to the service layer.
Run with: uvicorn src.backend.main:app --port 8000

Note: do NOT use --reload for this project. The repo lives in a Dropbox-synced
folder; --reload watches the whole working tree and restarts the worker on
every Dropbox mtime touch (.next/, node_modules/, conflict copies), which
briefly closes port 8000 and surfaces as intermittent "Connection problem"
outages in the frontend. Restart the backend manually after editing src/.
"""

import hashlib
import json
import math
import os
import re
import threading
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Annotated, Any, Dict, List, Optional, Union

from fastapi import Depends, FastAPI, HTTPException, Path as PathParam, Query
from pydantic import (AliasChoices, BaseModel, ConfigDict, Field,
                      field_validator, model_validator)

from ..core.security import require_api_key
from ..services import university_service
from .middleware import setup_middleware

# Embedded SOP module -- mounted as a router under /api/v1/sop/* (no second
# service, no second FastAPI app). The package lives at src/backend/modules/sop
# and is self-contained; these two imports are the only coupling points.
from ..modules.sop.api.errors import SOPError, handle_sop_error
from ..modules.sop.api.routers.sop import router as sop_router

# Embedded Document Verification module -- mounted as a router under
# /api/v1/verify/* (no second service, no second FastAPI app, no static frontend
# mount). The package lives at src/backend/modules/verify and is self-contained;
# these two imports are the only coupling points. Only the verification logic was
# ported from the standalone app; its original frontend was intentionally not used.
from ..modules.verify.api.errors import VerifyError, handle_verify_error
from ..modules.verify.api.routers.verify import router as verify_router

# Embedded Application Automation module (Agent 4) -- mounted as a router under
# /api/v1/apply/* (no second service, no second FastAPI app). The package lives
# at src/backend/modules/apply and is self-contained; this import is the only
# coupling point. It reads the host's REAL student profile, university
# catalogue, SOP output and document-verification results via the live adapters
# in modules/apply/integrations/live.py, so it drives the same data the rest of
# the platform uses.
from ..modules.apply.api.routers import router as apply_router

# Free-wins module: readiness score, scholarship matching, SOP evidence
# checker, verified-application badge. Self-contained; paths are absolute
# (/api/v1/readiness, /api/v1/scholarships/*, /api/v1/sop/evidence-check,
# /api/v1/applications/evaluate), so it mounts with no prefix.
from ..modules.free_wins.api import router as free_wins_router

_IS_PROD = os.getenv("ENVIRONMENT", "development").lower() in ("production", "prod")
# Production fail-safe (23 Dec 2026 guard scan): refuse to boot without
# SECRET_KEY + UNIQ_API_KEY, with DEBUG on, or with rate limiting off.
# settings.validate_production() existed but was never called before.
from ..config.settings import settings as _settings

_settings.validate_production()

app = FastAPI(
    title="Study Abroad AI API",
    version="2.0.0",
    description="Eligibility-first university recommendation engine.",
    # Interactive docs off in production.
    docs_url=None if _IS_PROD else "/docs",
    redoc_url=None if _IS_PROD else "/redoc",
    openapi_url=None if _IS_PROD else "/openapi.json",
)

# Setup CORS and other middleware
setup_middleware(app)

# Mount the embedded SOP module. The router's relative route paths resolve to
# /api/v1/sop/{health,fields,requirements,generate,revise}. Future AI modules
# (LOR, Visa, Scholarship, Interview Prep, Resume) plug in the same way:
# app.include_router(<module>_router, prefix="/api/v1/<module>").
app.include_router(sop_router, prefix="/api/v1/sop")

# Mount the embedded Document Verification module. Relative route paths resolve to
# /api/v1/verify/{health,universities,applications,verify}. This is the next stage
# after SOP generation in the continuous student journey.
app.include_router(verify_router, prefix="/api/v1/verify")

# Mount the embedded Application Automation module. Relative route paths resolve
# to /api/v1/apply/{health,apply,readiness,applications,inbox,tasks}. This is
# the final stage of the student journey after documents are verified and the
# SOP is generated: it drives the "Apply Now" gate and the automation pipeline.
app.include_router(apply_router, prefix="/api/v1/apply")

app.include_router(free_wins_router)

# Structured 404/429 responses for SOP-specific errors (NotFoundError and
# RateLimitError subclass SOPError). Registered after setup_middleware so the
# host's global Exception catch-all stays in place for everything else; the
# SOPError handler is more specific (Starlette resolves handlers by walking the
# exception's MRO and breaking on the first match) and therefore takes
# precedence only for SOPError, leaving existing /api/* 422/500 paths untouched.
app.add_exception_handler(SOPError, handle_sop_error)

# Structured 400/404 responses for verification-specific errors. Same precedence
# reasoning as the SOP handler above: more specific than the host catch-all, so
# it only intercepts VerifyError and leaves every other path untouched.
app.add_exception_handler(VerifyError, handle_verify_error)


# Scalar fields the wizard sends as strings but API clients may send as
# numbers ("85" / 85). Lists/dicts/bools are wrong types -> 422, never 500.
_Scalar = Union[str, int, float]


class ProfilePayload(BaseModel):
    """Student payload with typed fields.

    Value-level validation (budget text, grading ranges, city/course
    resolution) still happens in the domain layer, which returns
    actionable messages instead of rejecting requests. But wrong TYPES
    (targetCourse=123, preferredCity=[...], englishTests="IELTS 7") are
    rejected here with 422 -- previously several reached the domain layer
    and crashed as 500 Internal Server Error, and silently stringifying
    them (str([...])) would search for a course nobody asked for.
    Unknown extra fields are still allowed (legacy flat greScore etc.).
    All fields are optional/nullable so an empty or partial profile keeps
    returning the honest empty/unsupported response, not an error.
    """
    model_config = ConfigDict(extra="allow")

    targetCourse: Optional[str] = Field(default=None, max_length=200)
    degreeLevel: Optional[str] = Field(default=None, max_length=50)
    # Item sizes capped too, not just list length (audit leg 2 #20:
    # a 500 KB country item was reflected in a 557 KB response).
    preferredCountries: Optional[List[Annotated[str, Field(max_length=60)]]] = Field(default=None, max_length=20)
    preferredCity: Optional[str] = Field(default=None, max_length=100)
    budgetText: Optional[_Scalar] = None
    # Budget basis (batch 2): "yearly" (default, backward compatible)
    # or "total" for the whole programme. With "total", send
    # totalBudgetInr (rupees, number or numeric string); if omitted,
    # budgetText is read as the total. Range-checked in the domain
    # layer so the user gets an actionable note, not a bare 422.
    budgetBasis: Optional[str] = Field(default=None, max_length=20)
    totalBudgetInr: Optional[_Scalar] = None
    homeCountry: Optional[str] = Field(default=None, max_length=100)
    gradingSystem: Optional[str] = Field(default=None, max_length=50)
    gradingValue: Optional[_Scalar] = None
    intakeSession: Optional[str] = Field(default=None, max_length=50)
    wantsScholarship: Optional[bool] = None
    workExperienceYears: Optional[_Scalar] = None
    backlogs: Optional[_Scalar] = None
    priorityFocus: Optional[str] = Field(default=None, max_length=100)
    priorityNote: Optional[str] = Field(default=None, max_length=2000)
    englishTests: Optional[Dict[str, _Scalar]] = Field(default=None, max_length=20)
    # Batch 3 optional deeper-eligibility inputs. Band keys are the
    # four IELTS components; credit keys are broad transcript areas.
    # Range-checked in the domain layer (out-of-range = not proof).
    ieltsBandScores: Optional[Dict[str, _Scalar]] = Field(default=None, max_length=8)
    subjectCredits: Optional[Dict[str, _Scalar]] = Field(default=None, max_length=12)
    aptitudeTests: Optional[Dict[str, _Scalar]] = Field(default=None, max_length=20)
    allowBroader: Optional[bool] = None
    # compare / rerank (frontend compares at most 4, reranks top 10)
    keys: Optional[List[Annotated[str, Field(max_length=200)]]] = Field(default=None, max_length=10)
    rankedKeys: Optional[List[Annotated[str, Field(max_length=200)]]] = Field(default=None, max_length=50)

    @field_validator("budgetText", "gradingValue", "workExperienceYears",
                     "backlogs", "totalBudgetInr", mode="before")
    @classmethod
    def _reject_bool_scalar(cls, v: Any) -> Any:
        if isinstance(v, bool):
            raise ValueError("must be a string or number, not a boolean")
        # Raw JSON NaN/Infinity/1e999 parse to non-finite floats;
        # backlogs=NaN crashed int() in the service as a 500 on every
        # profile endpoint (lane A fuzz). Reject at the boundary.
        if isinstance(v, float) and not math.isfinite(v):
            raise ValueError("must be a finite number")
        if isinstance(v, str) and len(v) > 100:
            raise ValueError("value is too long")
        return v

    @field_validator("englishTests", "aptitudeTests", "ieltsBandScores",
                     "subjectCredits", mode="before")
    @classmethod
    def _reject_bool_scores(cls, v: Any) -> Any:
        if isinstance(v, dict):
            if any(isinstance(x, bool) for x in v.values()):
                raise ValueError("test scores must be numbers, not booleans")
            if any(isinstance(x, float) and not math.isfinite(x)
                   for x in v.values()):
                raise ValueError("test scores must be finite numbers")
            if any(len(str(k)) > 60 for k in v):
                raise ValueError("test name is too long")
            if any(isinstance(x, str) and len(x) > 50 for x in v.values()):
                raise ValueError("test score is too long")
        return v

    @field_validator("subjectCredits", mode="after")
    @classmethod
    def _credits_allowlist(cls, v: Any) -> Any:
        # Batch 4: unknown credit areas were silently dropped, so a
        # typo looked accepted. Reject with the allowed list instead.
        if isinstance(v, dict):
            allowed = {"computer_science", "mathematics", "programming",
                       "thesis_project"}
            bad = [k for k in v if str(k).strip().lower() not in allowed]
            if bad:
                raise ValueError(
                    "subjectCredits keys must be one of: "
                    + ", ".join(sorted(allowed)))
        return v

    @field_validator("englishTests", mode="after")
    @classmethod
    def _ielts_overall_half_steps(cls, v: Any) -> Any:
        # Batch 6 audit P1: IELTS overall 6.3 (not a real band) was
        # silently treated as "no score" by search. Bands go in 0.5
        # steps; reject with the fix instead of dropping the score.
        if isinstance(v, dict):
            for k, score in v.items():
                if "ielts" not in str(k).strip().lower():
                    continue
                try:
                    num = float(score)
                except (TypeError, ValueError):
                    continue  # domain layer reports non-numeric scores
                if 0 < num <= 9 and abs(num * 2 - round(num * 2)) > 1e-9:
                    raise ValueError(
                        "IELTS overall bands go in 0.5 steps (e.g. 6.0, "
                        "6.5, 7.0). Check the score on your test report.")
        return v

    @field_validator("ieltsBandScores", mode="after")
    @classmethod
    def _band_allowlist_half_steps(cls, v: Any) -> Any:
        if isinstance(v, dict):
            allowed = {"listening", "reading", "writing", "speaking"}
            for k, score in v.items():
                if str(k).strip().lower() not in allowed:
                    raise ValueError(
                        "ieltsBandScores keys must be listening, reading, "
                        "writing or speaking")
                try:
                    num = float(score)
                except (TypeError, ValueError):
                    raise ValueError("IELTS band scores must be numbers")
                if not (0 < num <= 9) or abs(num * 2 - round(num * 2)) > 1e-9:
                    raise ValueError(
                        "IELTS band scores are 0.5 steps between 0 and 9 "
                        "(e.g. 6.5)")
        return v

    @model_validator(mode="after")
    def _cap_extra_sizes(self) -> "ProfilePayload":
        # extra="allow" must not be an unbounded side channel. The old
        # check was shallow: 10,000 extra keys, a 5,000-char key, and
        # 5,000-deep nested lists all passed (lane A fuzz). Walk the
        # whole extra tree with hard budgets; legacy flat fields
        # (greScore etc.) are small scalars and unaffected.
        extra = self.model_extra or {}
        if len(extra) > 50:
            raise ValueError("too many extra fields")
        budget = [200]  # total nodes across all extra values

        def walk(value: Any, depth: int) -> None:
            budget[0] -= 1
            if budget[0] < 0 or depth > 4:
                raise ValueError("extra field value is too deeply nested")
            if isinstance(value, float) and not math.isfinite(value):
                raise ValueError("extra field values must be finite numbers")
            if isinstance(value, str) and len(value) > 2000:
                raise ValueError("extra field value is too long")
            if isinstance(value, list):
                if len(value) > 50:
                    raise ValueError("extra field list is too large")
                for item in value:
                    walk(item, depth + 1)
            elif isinstance(value, dict):
                if len(value) > 50:
                    raise ValueError("extra field object is too large")
                for k, item in value.items():
                    if len(str(k)) > 60:
                        raise ValueError("extra field name is too long")
                    walk(item, depth + 1)

        for key, value in extra.items():
            if len(str(key)) > 60:
                raise ValueError("extra field name is too long")
            walk(value, 0)
        return self

    @field_validator("wantsScholarship", "allowBroader", mode="before")
    @classmethod
    def _strict_bool(cls, v: Any) -> Any:
        if v is not None and not isinstance(v, bool):
            raise ValueError("must be a boolean")
        return v


@app.get("/api/health")
def health() -> Dict[str, str]:
    """Health check endpoint."""
    return {"status": "ok", "version": "2.0.0"}


class AnalyticsEventPayload(BaseModel):
    """Aggregate funnel event. Extra fields are REJECTED, never
    stored: no name/email/grades/budget/IELTS/document/free-text
    field can ride along (Lane 2 privacy gate)."""
    model_config = ConfigDict(extra="forbid", populate_by_name=True)

    event: str = Field(max_length=40)
    surface: str = Field(default="unknown", max_length=40)
    resultBucket: str = Field(default="none", max_length=40,
                              validation_alias=AliasChoices(
                                  "resultBucket", "result_bucket"))


@app.post("/api/analytics/events", status_code=202)
def analytics_event(payload: AnalyticsEventPayload) -> Dict[str, Any]:
    """First-party aggregate analytics beacon (no third party, no
    cookie, no id, no IP stored). Rate-limited (analytics tier).
    Storage is ephemeral in-memory aggregate counters; see
    core/analytics.py. Kill switch: UNIQ_ANALYTICS_ENABLED=false."""
    from ..core.analytics import record_event
    try:
        recorded = record_event(payload.event, payload.surface,
                                payload.resultBucket)
    except ValueError:
        raise HTTPException(status_code=422,
                            detail="Unknown analytics event")
    return {"ok": True, "recorded": recorded,
            "storage": "ephemeral_aggregate"}


@app.get("/api/analytics/summary")
def analytics_summary(_auth: None = Depends(require_api_key)) -> Dict[str, Any]:
    """Operator-only aggregate counts (shared API key required when
    configured, which production boot enforces). Ephemeral: counts
    reset on restart; no personal data exists to expose."""
    from ..core.analytics import snapshot
    return snapshot()


@app.get("/api/meta")
def meta() -> Dict[str, Any]:
    """Get metadata about available countries, cities, courses, etc."""
    return university_service.get_meta()


@app.post("/api/validate")
def validate(payload: ProfilePayload) -> Dict[str, Any]:
    """Validate student profile without performing search."""
    return university_service.validate_profile(payload.model_dump())


@app.post("/api/search")
def search(payload: ProfilePayload) -> Dict[str, Any]:
    """Search for universities matching student profile."""
    result = university_service.search(payload.model_dump())
    # Aggregate funnel count only: coarse result bucket, no profile.
    from ..core.analytics import record_count_event
    ranked = result.get("ranked") if isinstance(result, dict) else None
    record_count_event("shortlist_completed", "results",
                       len(ranked) if isinstance(ranked, list) else None)
    return result


@app.post("/api/university/{key}")
def university(key: str = PathParam(max_length=200),
               payload: ProfilePayload = ...) -> Dict[str, Any]:
    """Get detailed information about a specific university."""
    result = university_service.university_detail(key, payload.model_dump())
    if result is None:
        raise HTTPException(status_code=404, detail="University not found")
    return result


@app.post("/api/university/{key}/roadmap")
def roadmap(key: str = PathParam(max_length=200),
            payload: ProfilePayload = ...) -> Dict[str, Any]:
    """Get admission roadmap for a specific university."""
    result = university_service.admission_roadmap(key, payload.model_dump())
    if result is None:
        raise HTTPException(status_code=404, detail="University not found")
    return result


@app.post("/api/rerank")
def rerank(payload: ProfilePayload) -> Dict[str, Any]:
    """Rerank universities based on updated preferences."""
    return university_service.rerank(payload.model_dump())



class CorrectionPayload(BaseModel):
    # Anonymous capture: accept exactly the four known fields. Extra
    # fields (email/admin/...) are rejected, never silently stored.
    model_config = ConfigDict(extra="forbid")

    # Empty/whitespace-only fields must fail schema validation
    # (live-test lane B: "" programmeId/category and a 10-space
    # message passed). Strip first, then enforce real lengths.
    programmeId: str = Field(min_length=1, max_length=120)
    category: str = Field(min_length=1, max_length=30)
    message: str = Field(min_length=10, max_length=1000)
    website: str = Field(default="", max_length=200)  # honeypot

    @field_validator("programmeId", "category", "message", "website",
                     mode="before")
    @classmethod
    def _strip_fields(cls, v: Any) -> Any:
        if not isinstance(v, str):
            return v
        # Drop C0/DEL controls (keep \n, \t): stored messages are read
        # back by humans/tools, raw ESC/NUL is log/terminal injection.
        v = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]", "", v)
        return v.strip()

# Serialises corrections read-check-append (sync endpoints run in a
# threadpool; without this the daily cap/dedup race). Per-process,
# matching the single-worker deploy; see ratelimit caveat.
_CORRECTIONS_LOCK = threading.Lock()


@app.post("/api/corrections")
def corrections(payload: CorrectionPayload) -> Dict[str, Any]:
    """Anonymous correction capture for verified programmes.

    No name/email/document accepted. Honeypot + write-tier rate limit.
    Stored append-only JSONL; Render disk is ephemeral, so this is a
    recheck queue signal, not permanent storage (stated in report).
    """
    if payload.website:
        return {"ok": True, "id": "ignored"}
    if payload.category not in {"fee","ielts","deadline","eligibility","link","other"}:
        raise HTTPException(status_code=422, detail="Unknown category")
    if not re.fullmatch(r"[a-z0-9][a-z0-9-]{2,119}", payload.programmeId):
        raise HTTPException(status_code=422, detail="Unknown programme")
    from ..core.verified import load_verified_programmes
    ids = {r.get("programme_id") for r in load_verified_programmes()}
    if payload.programmeId not in ids:
        raise HTTPException(status_code=404, detail="Programme not in verified set")
    cid = uuid.uuid4().hex[:12]
    row = {"id": cid, "programmeId": payload.programmeId,
           "category": payload.category, "message": payload.message.strip(),
           "at": datetime.now(timezone.utc).isoformat(),
           "digest": hashlib.sha256(payload.message.strip().encode()).hexdigest()[:16]}
    path = Path(os.getenv("UNIQ_CORRECTIONS_PATH", "storage/corrections.jsonl"))
    # Abuse caps (loophole P1-5): dedup identical programme+message,
    # per-programme daily cap, hard file-size ceiling with rotation.
    # Lane A fuzz found three holes, all closed here: (1) check-then-
    # append raced across threads (4 accepted past a cap of 1), so the
    # whole read-check-append runs under a lock; (2) scanning only the
    # last 5,000 lines let filler rows push a programme's rows out of
    # the window, bypassing dedup and the daily cap; (3) rotation
    # reset both caps, so the rotated file is scanned too. Files are
    # size-capped, so a full scan stays bounded (~10 MB worst case).
    with _CORRECTIONS_LOCK:
        path.parent.mkdir(parents=True, exist_ok=True)
        rotated = path.with_suffix(".jsonl.1")
        try:
            if path.exists() and path.stat().st_size > 5_000_000:
                path.replace(rotated)
            today = row["at"][:10]
            same_day = 0
            for scan in (rotated, path):
                if not scan.exists():
                    continue
                for line in scan.read_text(
                        encoding="utf-8", errors="ignore").splitlines():
                    try:
                        old = json.loads(line)
                    except Exception:
                        continue
                    if not isinstance(old, dict):
                        continue
                    if (old.get("programmeId") == row["programmeId"]
                            and old.get("digest") == row["digest"]):
                        return {"ok": True,
                                "id": old.get("id", "duplicate"),
                                "duplicate": True}
                    if (old.get("programmeId") == row["programmeId"]
                            and str(old.get("at", ""))[:10] == today):
                        same_day += 1
            if same_day >= 20:
                raise HTTPException(
                    status_code=429,
                    detail="Correction limit for this programme today; "
                           "try tomorrow")
        except HTTPException:
            raise
        except Exception:
            pass
        with path.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(row, ensure_ascii=False) + "\n")
            fh.flush()
            os.fsync(fh.fileno())
    return {"ok": True, "id": cid}

# ---------------------------------------------------------------------------
# Phase 3 (26 Dec 2026): chatbot pilot, search-your-own-university,
# eligibility Match score. All logic server-side in core/chatbot.py,
# core/university_search.py, core/match_score.py, core/cost_breakup.py.
# Chat is labelled a closed pilot and defaults ON;
# CHATBOT_PILOT_ENABLED=false is the kill switch. Profile fields are
# allowlisted and used for one response only: nothing is stored, and
# unknown fields (name/email/...) are ignored, never echoed.
# ---------------------------------------------------------------------------

class Phase3ProfilePayload(BaseModel):
    """Allowlisted personalisation profile. Extra fields are ignored
    (not stored, not echoed, not sent to any AI provider)."""
    model_config = ConfigDict(extra="ignore", populate_by_name=True)

    ielts: Optional[float] = Field(default=None, ge=0, le=9)
    toefl: Optional[float] = Field(default=None, ge=0, le=120)
    pte: Optional[float] = Field(default=None, ge=0, le=90)
    englishTests: Optional[Dict[str, _Scalar]] = Field(
        default=None, max_length=20,
        validation_alias=AliasChoices("englishTests", "english_tests"))
    ieltsBandScores: Optional[Dict[str, _Scalar]] = Field(
        default=None, max_length=8,
        validation_alias=AliasChoices("ieltsBandScores", "ielts_bands"))
    budgetAmount: Optional[float] = Field(
        default=None, gt=0, le=1_000_000_000,
        validation_alias=AliasChoices("budgetAmount", "budget_amount"))
    budgetCurrency: Optional[str] = Field(
        default=None, pattern=r"^[A-Za-z]{3}$",
        validation_alias=AliasChoices("budgetCurrency", "budget_currency"))
    budgetText: Optional[str] = Field(default=None, max_length=100)
    budgetBasis: Optional[str] = Field(default=None, max_length=20)
    totalBudgetInr: Optional[_Scalar] = None
    targetCourse: Optional[str] = Field(
        default=None, max_length=120,
        validation_alias=AliasChoices("targetCourse", "target_course",
                                      "course"))
    country: Optional[str] = Field(default=None, max_length=60)
    preferredCountries: Optional[List[Annotated[str, Field(max_length=60)]]] = Field(
        default=None, max_length=20)
    homeCountry: Optional[str] = Field(
        default=None, max_length=60,
        validation_alias=AliasChoices("homeCountry", "home_country"))
    gradePercent: Optional[float] = Field(
        default=None, gt=0, le=100,
        validation_alias=AliasChoices("gradePercent", "grade_percent"))
    gradingSystem: Optional[str] = Field(default=None, max_length=50)
    gradingValue: Optional[_Scalar] = None
    backlogs: Optional[int] = Field(default=None, ge=0, le=100)
    subjectCredits: Optional[Dict[str, _Scalar]] = Field(
        default=None, max_length=12,
        validation_alias=AliasChoices("subjectCredits", "subject_credits"))
    documentsHeld: Optional[List[Annotated[str, Field(max_length=60)]]] = Field(
        default=None, max_length=30,
        validation_alias=AliasChoices("documentsHeld", "documents_held"))
    intake: Optional[str] = Field(
        default=None, max_length=50,
        validation_alias=AliasChoices("intake", "intakeSession"))
    degreeLevel: Optional[str] = Field(default=None, max_length=50)
    background: Optional[str] = Field(
        default=None, max_length=120,
        validation_alias=AliasChoices("background", "degreeField",
                                      "degree_field"))

    @field_validator("ielts", mode="after")
    @classmethod
    def _ielts_half_steps(cls, v: Any) -> Any:
        if v is not None and abs(v * 2 - round(v * 2)) > 1e-9:
            raise ValueError("IELTS bands go in 0.5 steps (e.g. 6.5)")
        return v

    @field_validator("englishTests", "ieltsBandScores", "subjectCredits",
                     mode="before")
    @classmethod
    def _finite_scores(cls, v: Any) -> Any:
        if isinstance(v, dict):
            if any(isinstance(x, bool) for x in v.values()):
                raise ValueError("scores must be numbers, not booleans")
            if any(isinstance(x, float) and not math.isfinite(x)
                   for x in v.values()):
                raise ValueError("scores must be finite numbers")
            if any(len(str(k)) > 60 for k in v):
                raise ValueError("score name is too long")
        return v

    def as_profile_dict(self) -> Dict[str, Any]:
        return self.model_dump(by_alias=False, exclude_none=True)


class ChatPayload(BaseModel):
    model_config = ConfigDict(extra="ignore", populate_by_name=True)

    question: str = Field(min_length=1, max_length=1000)
    programmeId: Optional[str] = Field(
        default=None, max_length=120,
        validation_alias=AliasChoices("programmeId", "programme_id"))
    profile: Optional[Phase3ProfilePayload] = None

    @field_validator("question", mode="before")
    @classmethod
    def _strip_question(cls, v: Any) -> Any:
        if isinstance(v, str):
            v = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]", "", v)
            return v.strip()
        return v

    @field_validator("programmeId", mode="after")
    @classmethod
    def _programme_slug(cls, v: Any) -> Any:
        if v is not None and not re.fullmatch(r"[a-z0-9][a-z0-9-]{2,119}", v):
            raise ValueError("programmeId must be a programme slug")
        return v


class MatchScorePayload(Phase3ProfilePayload):
    """Profile nested under ``profile`` or flat at the top level."""
    profile: Optional[Phase3ProfilePayload] = None

    def as_profile_dict(self) -> Dict[str, Any]:
        flat = super().as_profile_dict()
        flat.pop("profile", None)
        if self.profile is not None:
            flat.update(self.profile.as_profile_dict())
        return flat


def _phase3_records() -> List[Dict[str, Any]]:
    from ..core.verified import VerifiedDataError, load_verified_programmes
    try:
        return load_verified_programmes()
    except VerifiedDataError:
        # Fail closed: no verified data, no grounded answers.
        raise HTTPException(
            status_code=503,
            detail="Verified programme data is unavailable right now; "
                   "confirm on the official university page.")


@app.post("/api/chat")
def chat(payload: ChatPayload) -> Dict[str, Any]:
    """Closed-pilot grounded chatbot. Deterministic answers from
    verified records only; optional AI rewrite is validator-gated
    server-side. AI rate-limit tier applies (see core/ratelimit.py)."""
    from ..core.chatbot import answer_chat, chatbot_pilot_enabled
    if not chatbot_pilot_enabled():
        raise HTTPException(
            status_code=503,
            detail="The UniQ chat pilot is switched off right now. "
                   "Search a university or check the official "
                   "programme page instead.")
    profile = payload.profile.as_profile_dict() if payload.profile else {}
    try:
        result = answer_chat(_phase3_records(), payload.question,
                             profile_raw=profile,
                             programme_id=payload.programmeId)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc))
    # Aggregate only: known vs honest-unknown. Question/profile never
    # enter analytics.
    from ..core.analytics import record_event
    try:
        record_event("ask_uniq_success" if result.get("known")
                     else "ask_uniq_unknown", "ask", "none")
    except Exception:
        pass
    return result


@app.get("/api/universities/search")
def universities_search(
        q: str = Query(default="", max_length=100),
        country: Optional[str] = Query(default=None, max_length=60),
        city: Optional[str] = Query(default=None, max_length=80),
        limit: int = Query(default=20, ge=1, le=50)) -> Dict[str, Any]:
    """Search your own university across verified programmes,
    suspended records, identity-verified institutions and the legacy
    discovery catalogue, trust-labelled. Server-side validation: a
    query needs at least 2 characters unless a country/city filter
    is browsing. Search-tier rate limiting applies (ratelimit.py)."""
    q = q.strip()
    if len(q) == 1 or (not q and not (country or "").strip()
                       and not (city or "").strip()):
        raise HTTPException(
            status_code=422,
            detail="Type at least 2 characters, or pick a country "
                   "or city to browse.")
    from ..core.university_search import search_universities
    result = search_universities(q, country=country, city=city,
                                 limit=limit, records=_phase3_records())
    # Aggregate only: coarse result bucket. Query text never stored.
    from ..core.analytics import record_count_event
    results = result.get("results") if isinstance(result, dict) else None
    record_count_event("university_search", "universities",
                       len(results) if isinstance(results, list) else None)
    return result


@app.post("/api/universities/{programme_id}/match-score")
def match_score(programme_id: str = PathParam(max_length=120),
                payload: MatchScorePayload = ...) -> Dict[str, Any]:
    """Eligibility Match score: published criteria met/missing/unknown.
    Never an admission probability; hard fails suppress the percent."""
    if not re.fullmatch(r"[a-z0-9][a-z0-9-]{2,119}", programme_id):
        raise HTTPException(status_code=422,
                            detail="programme_id must be a programme slug")
    from ..core.match_score import match_for_record
    from ..core.profile_input import normalise_profile, profile_fields_used
    rec = next((r for r in _phase3_records()
                if r.get("programme_id") == programme_id), None)
    if rec is None:
        raise HTTPException(status_code=404, detail="Programme not found")
    profile = normalise_profile(payload.as_profile_dict())
    result = match_for_record(rec, profile)
    result["profileFieldsUsed"] = profile_fields_used(profile)
    return result


@app.post("/api/compare")
def compare(payload: ProfilePayload) -> Dict[str, Any]:
    """Compare multiple universities side-by-side."""
    return university_service.compare(payload.model_dump())
