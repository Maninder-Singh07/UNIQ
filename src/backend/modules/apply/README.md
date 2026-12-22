# Application Automation module (Agent 4) — embedded in UniQ

This package is the **embedded** form of the original standalone
`application_agent` package. It is mounted into the host FastAPI app at
`/api/v1/apply/*` via a single `APIRouter` and reuses the host's real
profile / university / SOP / document-verification data through live
adapters.

For the full architectural documentation (orchestrator loop, statuses,
adapters, mode flags), see the embedding pattern described in
`docs/ARCHITECTURE.md` and the historical integration record at
`docs/reports/VERIFY_INTEGRATION.md`.

## What lives here

| Path | Purpose |
|---|---|
| `api/routers.py` | FastAPI router mounted by the host as `/api/v1/apply/*` |
| `container.py` | Composition root — wires the orchestrator + adapters + storage |
| `orchestrator/orchestrator.py` | Observe → Understand → Plan → Act → Verify → Recover → Continue loop |
| `core/` | State machine, audit, retry, security, tasks, notifications, schemas, statuses |
| `domain/` | Profile loader, requirement analyzer, readiness, document manager |
| `automation/` | Browser engine, field matcher, validation |
| `integrations/` | Adapters to the host's real services (`live.py`) and seed fixtures (`seed.py`) |
| `storage/data/` | Runtime JSON store + audit log — **git-ignored**, treated as user data |

## Public entry points

- HTTP: mounted by `src/backend/api/routes.py` at `/api/v1/apply`
- Agent: exposed through `src/backend/agents/apply_agent.py` (registered
  in the agent registry as the `apply` agent; see `docs/agents/AGENTS.md`)

To replace this module wholesale, see the recipe in
`docs/agents/AGENTS.md#replacing-an-agent`.