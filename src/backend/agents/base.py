"""
Base agent contract.

Every capability in the platform that can answer an action (rank universities,
write an SOP, verify a document, run an application) implements
:class:`BaseAgent`. The contract is intentionally narrow so any agent — local
in-process object, HTTP client to a remote service, or test double — can
satisfy it.

Design rules
------------
* The application depends on this contract, not on concrete classes.
* Every agent has a unique ``name`` (e.g. ``"university"``) and ``version``.
* Every agent declares the set of ``supported_actions`` it can handle so the
  registry can route an incoming ``AgentRequest`` to the right agent.
* :meth:`execute` is the single entry point. It returns an :class:`AgentResponse`
  with a success flag and a JSON-serialisable ``data`` payload. Any error must
  be captured in ``error`` (string) rather than raised past the boundary, so
  callers stay uniform.
* :meth:`health_check` is a non-throwing liveness probe — the registry calls it
  on every registered agent during readiness checks.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional


@dataclass
class AgentRequest:
    """Standardised envelope every agent accepts.

    Attributes:
        action:  Dot-namespaced action name, e.g. ``"university.search"`` or
                 ``"sop.generate"``. The agent decides whether ``action`` is
                 in its :attr:`BaseAgent.supported_actions` set.
        payload: Action-specific arguments. Must be JSON-serialisable so the
                 same envelope can cross an HTTP boundary.
        context: Optional metadata (request id, trace id, caller). Never
                 inspected by an agent's logic, only forwarded to logs.
    """

    action: str
    payload: Dict[str, Any] = field(default_factory=dict)
    context: Optional[Dict[str, Any]] = None


@dataclass
class AgentResponse:
    """Standardised envelope every agent returns.

    Attributes:
        success: True iff the agent handled the request without error.
        data:    JSON-serialisable result. Shape is action-specific; callers
                 that need a strict schema should narrow it themselves.
        error:   Human-readable failure reason. Never raised — the contract
                 guarantees ``execute`` returns, not raises, on application
                 errors. Empty/None on success.
        metadata: Action-specific extras (timings, model id, etc.). Always
                 JSON-serialisable.
    """

    success: bool
    data: Optional[Dict[str, Any]] = None
    error: Optional[str] = None
    metadata: Optional[Dict[str, Any]] = None


@dataclass
class AgentStatus:
    """Lightweight health/capability snapshot for an agent."""

    name: str
    version: str
    description: str
    supported_actions: List[str]
    healthy: bool
    extra: Dict[str, Any] = field(default_factory=dict)


class BaseAgent(ABC):
    """Abstract base class every agent must subclass.

    Subclasses set :attr:`name`, :attr:`version`, :attr:`description`,
    :attr:`supported_actions` and implement :meth:`execute` and
    :meth:`health_check`. The default :meth:`can_handle` and
    :meth:`status` implementations are sufficient for almost all agents.
    """

    # ---- Identity ----------------------------------------------------
    @property
    @abstractmethod
    def name(self) -> str:
        """Stable, unique agent identifier (e.g. ``"sop"``)."""

    @property
    @abstractmethod
    def version(self) -> str:
        """Semver-ish string identifying this implementation."""

    @property
    @abstractmethod
    def description(self) -> str:
        """One-line human-readable description of what the agent does."""

    @property
    @abstractmethod
    def supported_actions(self) -> List[str]:
        """Action names this agent can serve.

        Examples for the four built-in agents::

            "university.search"     "university.validate"
            "sop.generate"          "sop.revise"
            "verify.run"            "verify.universities"
            "apply.readiness"       "apply.run"
        """

    # ---- Behaviour ---------------------------------------------------
    @abstractmethod
    async def execute(self, request: AgentRequest) -> AgentResponse:
        """Run ``request.action`` with ``request.payload`` and return a result.

        Must NOT raise for application errors — return
        ``AgentResponse(success=False, error="...")`` instead. Only raise for
        truly exceptional conditions (programming bugs), which the registry
        will translate to a 500-style envelope.
        """

    @abstractmethod
    async def health_check(self) -> bool:
        """Return ``True`` iff the agent is ready to serve requests.

        Should be cheap (<= a couple of ms). The default behaviour is to
        attempt a no-op probe; concrete agents may override for deeper checks.
        """

    # ---- Convenience -------------------------------------------------
    def can_handle(self, action: str) -> bool:
        """Return True iff this agent has declared ``action`` as supported."""
        return action in self.supported_actions

    async def status(self) -> AgentStatus:
        """Snapshot of identity + health for diagnostics and ``/api/health``."""
        try:
            healthy = await self.health_check()
        except Exception:  # pragma: no cover - health probe must not raise
            healthy = False
        return AgentStatus(
            name=self.name,
            version=self.version,
            description=self.description,
            supported_actions=list(self.supported_actions),
            healthy=healthy,
        )
