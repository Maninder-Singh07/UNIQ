"""
Agent abstraction layer.

Every long-lived capability in this backend is exposed as an *agent*: a named,
versioned, replaceable unit that conforms to the :class:`BaseAgent` contract.

The four agents wired into the platform today are:

  * ``UniversityAgent``  — eligibility-first recommendation engine
                            (``src.backend.core.models``)
  * ``SOPAgent``          — Statement-of-Purpose generation
                            (``src.backend.modules.sop``)
  * ``VerifyAgent``       — document verification pipeline
                            (``src.backend.modules.verify``)
  * ``ApplyAgent``        — application automation / readiness
                            (``src.backend.modules.apply``)

Adding a new capability = write one subclass of ``BaseAgent`` and register it
in :func:`manifest.register_default_agents`. The FastAPI routers in
``src/backend/api/routes.py`` and the apply module's ``integrations/live.py``
keep working untouched — they still talk to the underlying modules. The
abstraction exists so any agent can be swapped (e.g. a remote microservice,
a different LLM provider, a test double) without editing call sites.

Public surface:
  * :class:`BaseAgent` — the contract every agent must implement.
  * :class:`AgentRequest` / :class:`AgentResponse` — uniform I/O envelopes.
  * :class:`AgentStatus` — capability / health flag bundle.
  * :class:`AgentRegistry` — singleton, runtime agent lookup & health-check.
  * :func:`get_registry` — accessor for the process-wide registry instance.
  * :func:`register_default_agents` — populates the registry with the four
    built-in agents. Called once at backend startup.
"""

from .base import AgentRequest, AgentResponse, AgentStatus, BaseAgent
from .registry import AgentRegistry, get_registry

__all__ = [
    "BaseAgent",
    "AgentRequest",
    "AgentResponse",
    "AgentStatus",
    "AgentRegistry",
    "get_registry",
]
