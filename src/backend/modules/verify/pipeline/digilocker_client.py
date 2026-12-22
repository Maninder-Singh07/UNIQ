"""DigiLocker Requester (Meri Pehchaan) API client -- env-configured stub.

Real integration needs partner onboarding (see ELEVATION.md for the
exact API Setu steps and the college-sponsor route). Until credentials
exist this client is honest: ``is_configured()`` is False and every
call returns ``{"status": "not_configured", ...}`` instead of faking
a verification. A deterministic in-memory mock (``MockDigiLockerTransport``)
lets the whole flow be exercised in tests/demo with zero credentials;
mock results are always labelled ``is_mock: True``.

Configuration (environment only -- never hard-code, never log values):
  VERIFY_DIGILOCKER_CLIENT_ID / VERIFY_DIGILOCKER_CLIENT_SECRET
  VERIFY_DIGILOCKER_REDIRECT_URI   (must match the partner portal)
  VERIFY_DIGILOCKER_BASE_URL       (default production Meri Pehchaan;
                                    point at the sandbox for testing)
  VERIFY_DIGILOCKER_API_KEY_1 / _2 (Customkey1/Customkey2 headers,
                                    issued with the partner account)
  VERIFY_DIGILOCKER_MOCK=1         (force the mock transport; demo only)

Endpoints follow Requester-MeriPehchaan API Specification v2.4
(Sep 2026): GET /oauth2/1/authorize, POST /oauth2/1/token (code
exchange), GET /oauth2/2/files/issued, GET /oauth2/1/file/{uri},
GET /oauth2/1/xml/{uri}, POST /oauth2/1/pull/doctype.

DPDP Act 2023 consent: DigiLocker access is consent-based OAuth --
the student authenticates on DigiLocker's own page and grants scoped
access; UniQ never sees their DigiLocker/Aadhaar credentials. Every
fetch must carry a ConsentRecord (purpose, scopes, timestamp,
expiry/revocation) created BEFORE the authorize redirect, and the
client refuses to fetch without one. Consent is purpose-limited:
documents fetched for admission verification must not be reused for
another purpose, and access ends at consent expiry/revocation.
"""
from __future__ import annotations

import base64
import hashlib
import os
import secrets
import time
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, List, Optional
from urllib.parse import urlencode

DEFAULT_BASE_URL = "https://digilocker.meripehchaan.gov.in/public"
# Scopes per spec v2.4 examples.
SCOPE_ISSUED_DOCS = "files.issueddocs"
SCOPE_USER_DETAILS = "userdetails"


@dataclass
class ConsentRecord:
    """DPDP consent artefact for one DigiLocker fetch purpose."""

    student_id: str
    purpose: str                      # e.g. "admission_document_verification"
    scopes: List[str] = field(default_factory=lambda: [SCOPE_ISSUED_DOCS])
    granted_at: float = field(default_factory=time.time)
    expires_at: Optional[float] = None  # None = session-only
    revoked: bool = False
    notice_version: str = "dpdp-notice-v1"

    def is_valid(self, now: Optional[float] = None) -> bool:
        if self.revoked or not self.purpose or not self.scopes:
            return False
        if self.expires_at is not None and (now or time.time()) > self.expires_at:
            return False
        return True

    def to_dict(self) -> Dict[str, Any]:
        return {
            "student_id": self.student_id, "purpose": self.purpose,
            "scopes": list(self.scopes), "granted_at": self.granted_at,
            "expires_at": self.expires_at, "revoked": self.revoked,
            "notice_version": self.notice_version,
        }


def _pkce_pair() -> tuple[str, str]:
    verifier = secrets.token_urlsafe(48)
    digest = hashlib.sha256(verifier.encode("ascii")).digest()
    challenge = base64.urlsafe_b64encode(digest).rstrip(b"=").decode("ascii")
    return verifier, challenge


class MockDigiLockerTransport:
    """Deterministic in-memory transport: demo/tests, clearly labelled.

    Serves one issued CBSE marksheet so the authorize->token->list->
    fetch flow can be proven end-to-end without credentials. It must
    never be reachable in production unless VERIFY_DIGILOCKER_MOCK=1
    is set deliberately.
    """

    is_mock = True

    def __init__(self, documents: Optional[List[Dict[str, Any]]] = None):
        self.documents = documents if documents is not None else [{
            "uri": "CBSE-MSTN-22636726", "doctype": "MSTN",
            "issuer": "CBSE", "name": "Class XII Marksheet (mock)",
            "issued_date": "2024-05-13",
        }]

    def __call__(self, method: str, url: str, headers: Dict[str, str],
                 data: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        if url.endswith("/oauth2/1/token"):
            return {"status_code": 200, "json": {
                "access_token": "mock-access-token", "token_type": "Bearer",
                "expires_in": 3600, "scope": SCOPE_ISSUED_DOCS}}
        if url.endswith("/files/issued"):
            return {"status_code": 200, "json": {"items": self.documents}}
        if "/file/" in url:
            uri = url.rsplit("/file/", 1)[-1]
            doc = next((d for d in self.documents if d["uri"] == uri), None)
            if doc is None:
                return {"status_code": 404, "json": {"error": "not_found"}}
            return {"status_code": 200, "json": dict(doc)}
        return {"status_code": 404, "json": {"error": "unknown_endpoint"}}


def _requests_transport(method: str, url: str, headers: Dict[str, str],
                        data: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    import requests  # already a project dependency

    resp = requests.request(method, url, headers=headers, data=data,
                            timeout=30)
    try:
        body = resp.json()
    except ValueError:
        body = {"raw": resp.text[:2000]}
    return {"status_code": resp.status_code, "json": body}


class DigiLockerClient:
    """Consent-gated DigiLocker Requester client (stub until onboarded)."""

    def __init__(
        self,
        client_id: Optional[str] = None,
        client_secret: Optional[str] = None,
        redirect_uri: Optional[str] = None,
        base_url: Optional[str] = None,
        api_key_1: Optional[str] = None,
        api_key_2: Optional[str] = None,
        transport: Optional[Callable[..., Dict[str, Any]]] = None,
    ):
        env = os.environ.get
        self.client_id = client_id or env("VERIFY_DIGILOCKER_CLIENT_ID")
        self._client_secret = (client_secret
                               or env("VERIFY_DIGILOCKER_CLIENT_SECRET"))
        self.redirect_uri = (redirect_uri
                             or env("VERIFY_DIGILOCKER_REDIRECT_URI"))
        self.base_url = (base_url or env("VERIFY_DIGILOCKER_BASE_URL")
                         or DEFAULT_BASE_URL).rstrip("/")
        self._api_key_1 = api_key_1 or env("VERIFY_DIGILOCKER_API_KEY_1")
        self._api_key_2 = api_key_2 or env("VERIFY_DIGILOCKER_API_KEY_2")
        self._mock = env("VERIFY_DIGILOCKER_MOCK") == "1"
        if transport is not None:
            self._transport = transport
        elif self._mock:
            self._transport = MockDigiLockerTransport()
        else:
            self._transport = _requests_transport

    @property
    def is_mock(self) -> bool:
        return bool(getattr(self._transport, "is_mock", False))

    def is_configured(self) -> bool:
        return self.is_mock or bool(
            self.client_id and self._client_secret and self.redirect_uri)

    def _not_configured(self) -> Dict[str, Any]:
        return {"status": "not_configured", "is_mock": False,
                "detail": "DigiLocker partner credentials not configured "
                          "(VERIFY_DIGILOCKER_* env vars). Complete API "
                          "Setu Requester onboarding first -- see "
                          "ELEVATION.md. No verification was attempted."}

    def authorize_url(self, consent: ConsentRecord) -> Dict[str, Any]:
        """Build the OAuth authorize redirect (PKCE S256 + state).

        Returns the URL plus the code_verifier/state the caller must
        store server-side and check on callback. Refuses without a
        valid DPDP consent record.
        """
        if not consent.is_valid():
            return {"status": "consent_required",
                    "detail": "A valid DPDP consent record (purpose + "
                              "scopes, not expired/revoked) is required "
                              "before DigiLocker authorization."}
        if not self.is_configured():
            return self._not_configured()
        verifier, challenge = _pkce_pair()
        state = secrets.token_urlsafe(24)
        params = {
            "response_type": "code",
            "client_id": self.client_id or "mock-client",
            "redirect_uri": self.redirect_uri or "http://localhost/callback",
            "state": state,
            "scope": " ".join(consent.scopes),
            "code_challenge": challenge,
            "code_challenge_method": "S256",
        }
        return {
            "status": "ok", "is_mock": self.is_mock,
            "url": f"{self.base_url}/oauth2/1/authorize?{urlencode(params)}",
            "state": state, "code_verifier": verifier,
            "consent": consent.to_dict(),
        }

    def _headers(self, access_token: Optional[str] = None) -> Dict[str, str]:
        headers = {"Accept": "application/json"}
        if access_token:
            headers["Authorization"] = f"Bearer {access_token}"
        if self._api_key_1:
            headers["Customkey1"] = self._api_key_1
        if self._api_key_2:
            headers["Customkey2"] = self._api_key_2
        return headers

    def exchange_code(self, code: str, code_verifier: str) -> Dict[str, Any]:
        if not self.is_configured():
            return self._not_configured()
        resp = self._transport(
            "POST", f"{self.base_url}/oauth2/1/token", self._headers(),
            data={"grant_type": "authorization_code", "code": code,
                  "redirect_uri": self.redirect_uri,
                  "client_id": self.client_id,
                  "client_secret": self._client_secret,
                  "code_verifier": code_verifier})
        return {"status": "ok" if resp["status_code"] == 200 else "error",
                "is_mock": self.is_mock, "http_status": resp["status_code"],
                "token": resp.get("json")}

    def list_issued_documents(self, access_token: str,
                              consent: ConsentRecord) -> Dict[str, Any]:
        if not consent.is_valid():
            return {"status": "consent_required",
                    "detail": "Consent expired/revoked; re-consent required."}
        if not self.is_configured():
            return self._not_configured()
        resp = self._transport(
            "GET", f"{self.base_url}/oauth2/2/files/issued",
            self._headers(access_token))
        return {"status": "ok" if resp["status_code"] == 200 else "error",
                "is_mock": self.is_mock, "http_status": resp["status_code"],
                "documents": (resp.get("json") or {}).get("items", [])}

    def fetch_document(self, access_token: str, uri: str,
                       consent: ConsentRecord) -> Dict[str, Any]:
        if not consent.is_valid():
            return {"status": "consent_required",
                    "detail": "Consent expired/revoked; re-consent required."}
        if not self.is_configured():
            return self._not_configured()
        resp = self._transport(
            "GET", f"{self.base_url}/oauth2/1/file/{uri}",
            self._headers(access_token))
        return {"status": "ok" if resp["status_code"] == 200 else "error",
                "is_mock": self.is_mock, "http_status": resp["status_code"],
                "document": resp.get("json")}
