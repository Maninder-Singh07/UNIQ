# Verify elevation — research + implemented free wins (22 Dec 2026)

Scope: document verification only. SOP/apply/auth untouched.

## Implemented now (free, no credentials)

| Win | Where | Evidence effect |
|---|---|---|
| C2PA Content Credentials **cryptographic validation** (contentauth `c2pa-python==0.39.2`, pinned; installed in venv) | `pipeline/c2pa_check.py`, wired in `stages/signatures.py` (images + PDFs) | invalid manifest (edited after signing) = STRONG refute; intact+trusted signer = STRONG support; intact/untrusted = MODERATE support; signer-declared AI (`trainedAlgorithmicMedia`) = MODERATE refute. No manifest = silent neutral. Trust anchors via `VERIFY_C2PA_TRUST_ANCHORS_PATH` PEM. |
| DigiLocker QR payload parser (issuer URI `CBSE-MSTN-…`, dotted `in.gov.pan-PANCR-…`, embedded URI in URL) | `pipeline/qr_payloads.py`, wired in `stages/qr.py` + v1 `qr_check.py` | structured URI = MODERATE support (structure only, not live-record proof) |
| **Lookalike-domain QR detection** (`digilocker-verify.example.com`) | same | STRONG refute (phishing-QR pattern) |
| **Trusted-host suffix bug fix**: v1 used bare `endswith("gov.in")`/`endswith("edu")` → `evilgov.in`, `fakeedu` counted as official | `qr_payloads.is_trusted_host` (dot boundary) | closes a forged-QR bypass |
| DigiLocker Requester client stub + **mock connector** + DPDP consent gate | `pipeline/digilocker_client.py` | OAuth+PKCE authorize URL, token exchange, list issued, fetch by URI; unconfigured = honest `not_configured`; mock always labelled `is_mock` |
| IELTS TRF arithmetic (official overall rounding .25/.75 up, band validity, TRF shape, 2-yr staleness, future date) | `pipeline/ielts_check.py`, wired in `stages/consistency.py` AcademicLogic | edited overall/skill = STRONG refute |
| MRZ upgrade: TD3 **composite** check digit + personal-number check, **TD1** (3×30) support, OCR-confusable repair in date fields only, expiry flag, exact-length lines only (FP guard) | `pipeline/forensics_core.py` | checksum fail = STRONG; expired = WEAK eligibility flag |
| Credential-equivalency preview data (India→US/CA/UK/AU/DE, %→GPA bands, disclaimed) | `pipeline/credential_equivalency.py` | advisory only, never a WES claim |

Tests: `tests/backend/verify/test_elevation_v3.py` — 30 new, all offline
(C2PA assets signed in-test with throwaway CA; DigiLocker via mock
transport). Verify suite: **244 passed, 1 skipped** (baseline 214+1).
Backend suite: 475 passed, 1 pre-existing stateful apply-agent failure
(`test_full_journey_to_mark_submitted`, "already under review" — persisted
state, unrelated; apply untouched per scope). `tests/test_sop.py`
collection times out on network and `tests/test_endpoints.py` errors at
collection — both pre-existing, untouched.

C2PA probe findings (0.39.2): `Reader.is_valid` is True even for a
tampered asset — verdict must come from `get_validation_state()` +
failure codes (`assertion.dataHash.mismatch`). Self-signed signers are
rejected at signing time; a CA chain is required. Signer trust needs
configured anchors; without them best tier is intact-untrusted (same
honest tiering as pyHanko PDF signatures).

## DigiLocker / API Setu — exact Requester path

Direct onboarding is an **organisation** process, not a developer signup:

1. Eligibility (NeGD Partner SOP, 5 Jun 2024): organisation registered in
   India (MCA/MSME/Startup India/Society/Trust etc.), functional website
   showing online services to Indian citizens, official-domain email IDs,
   own digital signature / DOC signing certificate for API integration.
2. Register on the partner portal: https://partners.apisetu.gov.in/signin
   → sign in via **DigiLocker MeriPehchaan** (authorised person's
   DigiLocker account; mobile + PIN, consent checkbox; sign up first if
   needed) → Allow consent → personal details → organisation details →
   purpose of data access.
3. Vetting: DigiLocker team telephonic meeting with authorised personnel,
   details verification, digital-signature authentication check, mandatory
   Agreement/Terms of Use signing. Approval timelines reported 1–8 weeks
   depending on entity/use-case completeness.
4. Create credentials: partner portal → Consumer APIs → **Requester
   configuration** → Create credentials → OAuth client ID (client ID +
   secret), set redirect URI, optional consent-screen branding. API keys
   (Customkey1/Customkey2 headers) are generated in the partner admin
   portal; note the reported 1000-key-generation limit per account.
5. Integrate per Requester-MeriPehchaan API Specification v2.4 (Sep 2026):
   `GET https://digilocker.meripehchaan.gov.in/public/oauth2/1/authorize`
   (OAuth 2.0 authorization code; PKCE supported) → token exchange →
   `GET /oauth2/2/files/issued`, `GET /oauth2/1/file/{uri}`,
   `GET /oauth2/1/xml/{uri}`, `POST /oauth2/1/pull/doctype`.
   Scopes e.g. `files.issueddocs`, `userdetails`, `file.partners/PANCR`.
   The client stub in `digilocker_client.py` already speaks this shape;
   go-live = set `VERIFY_DIGILOCKER_*` env vars.
6. Sandbox: API Setu sandbox (sandbox.api-setu.in) exists for the wider
   API directory; DigiLocker document access still needs the partner
   approval above — there is no anonymous DigiLocker sandbox with real
   issued documents. Test the flow now with `VERIFY_DIGILOCKER_MOCK=1`.

### College-sponsor route (fastest legitimate path for UniQ)
UniQ as a student project likely fails step 1 alone. A college/institute
(IITM/GGSIPU-affiliated entity) already qualifies: it has registration,
official domain, website, and a real use case (admission document
verification). Route: college registers as Requester (or is already a
DigiLocker issuer/requester via NAD), UniQ integrates under the college's
partner account with the college as data fiduciary, students consent via
DigiLocker OAuth. This also solves the trust-anchor/identity problem for
universities receiving the verification package. Ask: one authorised
person with DigiLocker account + official email, DSC, and a one-page
use-case note. Fallback if college declines: aggregator (below).

### DPDP Act 2023 consent (implemented as a gate, policy still needed)
- Consent is captured by DigiLocker OAuth itself; UniQ never sees
  DigiLocker/Aadhaar credentials. `ConsentRecord` (purpose, scopes,
  timestamp, expiry, revocation, notice version) is required before
  authorize/fetch in code — expired/revoked consent blocks fetching.
- Still needed before go-live: privacy notice (purpose limitation:
  admission verification only, no reuse), retention/deletion schedule
  for fetched documents, grievance contact, breach process, and — under
  the college route — a fiduciary/processor agreement naming who is
  data fiduciary. Fetched issued documents are personal data; store
  hashes + extracted fields, not raw documents, where possible.

## Aggregators (Setu / Digio / Surepass) — pricing reality
None publishes a clean DigiLocker rate card; production is negotiated.
Anchors found Dec 2026 (treat as negotiation anchors, not quotes):
- Surepass: free sandbox; wallet-recharge tiers ₹50k–₹5L; Aadhaar via
  DigiLocker quoted ₹3.50→₹1.50/call across tiers (Apr 2026 vendor
  comparison; older 2024 proposal ₹3.25→₹2.00 OTP). No setup fee reported.
- Setu (Pine Labs): sandbox on request, keys per organisation; published
  ₹12/successful Aadhaar eSign/eKYC verification up to 1,000/month
  (different product from document fetch — don't conflate).
- Digio: sandbox/production on request, quote-only; third-party guides
  estimate DigiLocker eKYC ₹3–5/consent, setup nil–₹50k, monthly
  minimum ₹5k–10k.
- Direct API Setu: no per-call aggregator fee, but weeks of onboarding +
  compliance. For UniQ's volume, aggregator minimums likely exceed
  direct-route cost; college-sponsor direct route is best value.

## IELTS TRF verification
Authoritative route is the **IELTS Results Service**: free for
organisations that accept IELTS; register the organisation, MFA login,
look up by TRF number (bottom-right of form, ≤20 alphanumerics), compare
photo/name/DOB/module/date/bands; e-delivery + bulk/API import available
for results test takers send. UniQ cannot query it without being a
registered recognising organisation — same sponsor logic as DigiLocker
(a partner university/college account, or the student sends results by
e-delivery to the destination institution, which is the designed flow).
Implemented now: arithmetic/shape/staleness checks (above).

## MRZ / NFC limits
MRZ checksums prove internal consistency only — anyone can compute
7-3-1 digits. Real passport authenticity = NFC chip: BAC/PACE access
(key derived from MRZ fields / CAN), then passive authentication of
EF.SOD against Document Signer → CSCA chain (ICAO PKD), optionally
active/chip authentication. A photo upload cannot do this; it needs
the physical passport + NFC phone flow in a mobile app. Also: Indian
passports are not yet universally ePassports with chips, so NFC must
stay an optional step-up, never a gate. Ranked below.

## WES / credential evaluation
No public WES API. Free Degree Equivalency Tool = unofficial preview
(email-gated); official evaluation is paid and document-based. Encoded
the public patterns (above) with disclaimers. If a destination requires
WES/ECA, UniQ's job is document readiness (transcripts sent by
institution / digital partnerships), not impersonating the evaluation.

## Ranked remainder (effort / impact)
1. **College-sponsor DigiLocker Requester onboarding** — effort: medium
   (paperwork + weeks of vetting; code already stubbed) / impact: highest
   (source-verified marksheets/IDs; kills most forgery classes).
2. **IELTS Results Service via recognising-organisation sponsor** —
   effort: low-medium / impact: high for English-test docs.
3. **C2PA trust-list anchors** (official C2PA conformance trust list PEM
   into `VERIFY_C2PA_TRUST_ANCHORS_PATH`, refresh job) — effort: low /
   impact: medium (upgrades intact-untrusted → trusted for camera/AI
   provenance; few student docs carry C2PA yet).
4. **Aggregator pilot (Surepass sandbox → paid)** only if college route
   fails — effort: low / impact: high but recurring cost + DPDP processor
   terms.
5. **NFC ePassport step-up in a mobile flow** (PACE + passive auth vs
   ICAO PKD; libraries exist per platform) — effort: high / impact:
   medium (passport only; chip availability varies).
6. **WES document-readiness checklist per destination** — effort: low /
   impact: low-medium (guidance, not verification).

## Sources
- DigiLocker Requesters page: https://wb.digilocker.gov.in/web/partners/requesters
- NeGD Partner Onboarding SOP (5 Jun 2024): https://cf-media.api-setu.in/resources/Partners-SOP.pdf
- Requester-MeriPehchaan API Spec v2.4: https://cdn.apisetu.gov.in/portal/assets/Requester-MeriPehchaan-APISpecificationv2.4.pdf
- Partner portal steps (Meritto help): https://help.meritto.com/portal/en/kb/articles/how-to-register-on-digilocker-partner-portal-and-generate-api-keys
- DLTS URI examples: https://cdn.digilocker.gov.in/assets/img/technical-specifications-dlts-ver-2.3.pdf
- Aggregator pricing anchors: https://www.clarigital.com/fintech-ai/build-playbook/getting-access/ ; https://www.scribd.com/document/1029880599/KYC-Vendor-Pricing-Report ; https://hypersign.id/resources/blog/digio-alternatives-aadhaar-esign-kyc ; https://codebrix.in/guides/aadhaar-ekyc-api-integration-guide
- c2pa-python: https://opensource.contentauthenticity.org/docs/c2pa-python/ ; https://pypi.org/project/c2pa-python/0.5.1/ (installed/tested 0.39.2 from PyPI)
- IELTS Results Service setup guide: https://ielts.org/cdn/ielts-downloadable-assets/ielts-guidance-and-support/ielts-guides/ielts-results-service-setup-guide.pdf
- WES equivalency preview: https://www.wes.org/resource-library/blog/credential-advice/preview-your-international-degree-today/
- ICAO 9303 / NFC: https://beverified.org/publications/nfc-enabled-passports-what-compliance-teams-need-to-know/
