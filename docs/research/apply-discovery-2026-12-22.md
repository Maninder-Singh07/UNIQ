# Apply + discovery elevation — research & decisions (2026-12-22)

## Reality check: submission APIs mostly do not exist for us

- **Common App**: integration platform exists for vetted college-counselling
  software partners (account matching, data/status exchange for counsellors —
  BridgeU, Cialfo, MaiaLearning…), not a public applicant-submission API.
  Recommender system: no school API; partner platforms only.
  Sources: PR Newswire 2018 Common App integration announcement;
  fous.com Common App for Recommenders API analysis (read Nov 2026).
- **UCAS**: adviser/centre tools + institutional data services; no public
  applicant-submission API. Applicant submits in UCAS Hub.
- **uni-assist**: explicitly does not cooperate with commercial placement
  agencies; applicant registers/uploads in My assist themselves.
- Conclusion: packet + human-in-the-loop autofill (extension) is the
  supported path, not a workaround. Never automate login/submission.

## Autofill extension patterns

- MV3 least privilege: `activeTab` + `scripting` + `storage`, zero host
  permissions, no declared content script — inject only on user click
  (Chrome for Developers, MV3 migration/scripting docs).
- Community autofill extensions (FormVault, job-form-autofill, Applyr,
  FillOnce — GitHub/Chrome Web Store listings) converge on: local-only
  storage, label/name/id/autocomplete matching, React-safe native-setter +
  bubbling events, sensitive-field blocklist, **never submit**, report
  filled vs left-manual.
- Portal DOM patterns: Workday uses `data-automation-id`
  (`legalNameSection_firstName`…); Slate (Technolutions) uses `sys:first`-style
  export keys and can prefill via query params for *its own* mailing links
  (not third-party submission). Custom `role=combobox` dropdowns: report for
  manual selection rather than click through.
- **Plasmo/WXT vs plain MV3**: plain MV3 chosen for MVP — no build step,
  fully auditable single-file filler, load-unpacked today. Migrate to WXT
  when/if multi-browser (Firefox/Safari) + store publishing + TS justify it;
  fill-core.js is framework-free so it ports as-is.

## Live university data APIs

| Source | Access | Licence | Use |
|---|---|---|---|
| College Scorecard (US) | Free api.data.gov key ~1,000/hr; DEMO_KEY eval-only ~30/hr shared, 429s | US gov data, attribute | US admission rate/tuition/net price/earnings — **implemented** |
| ROR | Free, no auth, 2,000/5min/IP | CC0 | Stable institution ID = join key — **implemented** |
| OpenAlex | Free, no auth basic (shared budget; free key raises) | CC0 | Research output by ROR — **implemented** |
| DAAD International Programmes | Public undocumented JSON (Solr) endpoint, no key | No API licence found — confirm before commercial use | German English-taught programmes — next |
| HESA open data (UK) | CSV/table downloads, annual | CC BY 4.0 | UK provider enrichment — next |
| Discover Uni (UK) | Course outcomes; verify download terms | Verify per dataset | UK course satisfaction/earnings — next |
| Studyportals | Partner/commercial only | Commercial | Do not scrape |
| QS rankings | No free official API; resellers charge | QS IP, licence | Rank bands only with licence |

Registry in code: `src/backend/services/discovery_sources.py`.

## Deadline data sources (truth hierarchy)

Official cycle/programme page > aggregator. UCAS 2027 entry (official UCAS
dates page): 15 Oct 2026 18:00 UK Oxbridge/medicine/dentistry/vet;
13 Jan 2027 18:00 UK equal consideration most UG; 30 Jun 2027 late;
23 Sep 2027 final. Common App: per-college only. uni-assist: per-course,
+8-week lead. Every requirement now carries `source_url` + `last_checked`;
`scripts/check_requirements_freshness.py` emits the quarterly (>90d) review
queue for systems + optional top-200 university CSV. It is deliberately not
a scraper — requirements are re-verified against the official source by a
human/supervised pass, then `verified_at` is bumped.

## Implemented this pass (free)

1. `tools/extension/` — MV3 packet autofill (activeTab-only, never submits,
   sensitive-field gate, Workday/Slate patterns, demo form + sample packet).
2. `systems.build_extension_packet()` — slim fill-only export.
3. `systems.deadline_ics()` — submit-by + deadline calendar file.
4. Provenance on every field/document requirement + packet.
5. `services/college_scorecard.py` — free-key/DEMO_KEY handling, field
   whitelist, cache, structured 403/429.
6. `services/institution_identity.py` — ROR + OpenAlex clients.
7. `services/discovery_sources.py` — source registry + deadline hierarchy.
8. `scripts/check_requirements_freshness.py` — quarterly top-200 queue.

## Ranked rest

1. Wire Scorecard/ROR/OpenAlex into `/api/search` enrichment + frontend
   "live data" badges (needs route/frontend pass; clients ready).
2. DAAD client (cache hard, link back, confirm licence) for Germany depth.
3. HESA + Discover Uni annual CSV ingestion keyed by ROR/UKPRN.
4. Extension: Chrome Web Store packaging (icons, privacy policy), per-portal
   fixture tests (Slate/Workday/Common App DOM snapshots), WXT migration if
   Firefox/Safari needed.
5. Top-200 university requirement overrides (extend `UNIVERSITY_OVERRIDES`)
   driven by the quarterly queue; programme-level deadlines with provenance.
6. Studyportals/QS only via commercial licence — business decision, not code.
7. Common App counselling-partner application — only if UniQ becomes a
   counsellor platform; not an applicant-submission route.
