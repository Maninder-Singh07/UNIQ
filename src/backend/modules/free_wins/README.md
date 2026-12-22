# Free-wins module

Readiness score, scholarship matching, SOP evidence checker, and the
one-profile-every-application + verified-badge logic. Self-contained;
mounted in `api/routes.py` (paths are absolute, no prefix). Auth matches
the apply module (`X-API-Key` when configured).

## Endpoints

| Method | Path | What |
|---|---|---|
| GET | `/api/v1/free-wins/health` | Module health |
| POST | `/api/v1/readiness` | Readiness 0–100 + breakdown + badge for one application |
| POST | `/api/v1/applications/evaluate` | One profile scored against many applications (same fingerprint on each) |
| GET | `/api/v1/scholarships` | Curated catalogue + source note |
| POST | `/api/v1/scholarships/match` | Ranked matches with reasons/gaps |
| POST | `/api/v1/sop/evidence-check` | Every SOP claim → profile fact, or flagged unsupported |

## Readiness model

Weights: profile completeness 30, documents verified 35, SOP 20,
deadline runway 15. Unknown inputs score low and say so. Blockers are
concrete, e.g.:

```json
{
  "score": 78,
  "band": "nearly_ready",
  "can_submit": false,
  "blockers": [
    "2 required documents missing: transcripts, financial proof",
    "IELTS 6 is 0.5 below the 6.5 requirement."
  ],
  "next_actions": [
    "Upload: transcripts, financial proof.",
    "Retake IELTS: need 0.5 more (6 -> 6.5)."
  ]
}
```

An SOP with unsupported claims has its component capped at 50 however
well it reads. Readiness measures preparation, not admission chances.

## Verified badge

`verified` only when all criteria hold (profile ≥90%, every required
document verified, SOP ≥70 with zero unsupported claims, known future
deadline, English requirement met); unmet criteria are named. It is a
UniQ-internal readiness signal — not issued or endorsed by any
university, and the payload states that.

## Scholarships

18 real schemes (Chevening, DAAD, Fulbright, Erasmus Mundus, …) with
official source URLs. No amounts/deadlines are copied (they change
every cycle); GPA figures are indicative competitiveness guides, not
official cutoffs; home-country eligibility points at the official
country list. Country + degree are hard gates; GPA/need/field shape
the match score with reasons and gaps.

## SOP evidence

Extends `modules/sop/services/reader_checks.py`: factual sentences are
mapped to the profile fact(s) supporting them (matched terms/numbers
shown), partially supported claims list unaccounted numbers/entities,
unsupported claims get the fix (add to profile, source, or delete),
aspirational sentences are labelled opinion and never flagged, and
reader_checks contradictions are merged in. Heuristic: "supported"
means matching profile evidence exists, not independent verification.

## Profile

`profile.py` is the single normalisation point (wizard camelCase and
SOP snake_case both accepted), scores completeness once, and issues a
stable fingerprint so every application provably uses the same profile.

Tests: `tests/backend/test_free_wins.py`.
