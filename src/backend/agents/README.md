# Agent wrappers

This folder holds the four **adapter wrappers** that expose UniQ's long-lived
capabilities through the `BaseAgent` contract. Each wrapper is one file
(thin adapter); the actual capability lives in the package listed below.

> The full agent index — including how to replace any agent — is at
> [`docs/agents/AGENTS.md`](../../../docs/agents/AGENTS.md). Read that first.

## Files

| File | Role |
|---|---|
| `base.py` | `BaseAgent` contract + `AgentRequest` / `AgentResponse` / `AgentStatus` dataclasses |
| `registry.py` | Process-wide `AgentRegistry` singleton: register / replace / dispatch / health |
| `__init__.py` | Re-exports the public surface (`BaseAgent`, `AgentRequest`, `AgentResponse`, `AgentStatus`, `AgentRegistry`, `get_registry`) |
| `university_agent.py` | Agent 1 — deterministic eligibility-first recommender (wraps `core/` + `services/`) |
| `sop_agent.py` | Agent 2 — Statement-of-Purpose generation (wraps `modules/sop/`) |
| `_sop_adapters.py` | Private converters used only by `sop_agent.py` |
| `verify_agent.py` | Agent 3 — document-verification pipeline (wraps `modules/verify/`) |
| `apply_agent.py` | Agent 4 — application automation orchestrator (wraps `modules/apply/`) |

## Public surface

```python
from backend.agents import (
    BaseAgent,          # abstract base class
    AgentRequest,       # request envelope
    AgentResponse,      # response envelope
    AgentStatus,        # health/capability snapshot
    AgentRegistry,      # registry class
    get_registry,       # process-wide singleton accessor
)
```

## Registering all four agents at startup

The host calls `register_default_agents(get_registry())` (typically from
`src/backend/api/routes.py`'s startup hook) to populate the singleton with
`UniversityAgent`, `SOPAgent`, `VerifyAgent`, and `ApplyAgent`.
