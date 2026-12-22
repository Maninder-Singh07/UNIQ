"""
Process-wide agent registry.

A single :class:`AgentRegistry` instance lives in this module. Agents register
themselves at startup (see :mod:`.manifest`) and are looked up by name or by
supported action. Replacing an agent — e.g. swapping the SOP service for an
HTTP client to a remote microservice — is a one-line ``unregister`` +
``register`` call; the rest of the application continues to call
:meth:`get_registry` and never notices.

The registry is intentionally NOT thread-safe (it's expected to be populated
at module load and queried per-request). If you need to mutate it at runtime
from multiple threads, wrap calls in your own lock.
"""

from __future__ import annotations

from typing import Dict, List, Optional

from .base import AgentRequest, AgentResponse, AgentStatus, BaseAgent


class AgentRegistry:
    """In-memory store of agents keyed by :attr:`BaseAgent.name`."""

    def __init__(self) -> None:
        self._agents: Dict[str, BaseAgent] = {}

    # ---- Registration -------------------------------------------------
    def register(self, agent: BaseAgent) -> None:
        """Register ``agent`` under its :attr:`BaseAgent.name`.

        Raises ``ValueError`` if an agent with the same name is already
        registered. Use :meth:`unregister` first to replace.
        """
        existing = self._agents.get(agent.name)
        if existing is not None and existing is not agent:
            raise ValueError(
                f"Agent '{agent.name}' is already registered "
                f"(version {existing.version}); unregister first to replace."
            )
        self._agents[agent.name] = agent

    def unregister(self, name: str) -> bool:
        """Remove the agent registered as ``name``. Returns True if removed."""
        return self._agents.pop(name, None) is not None

    def replace(self, agent: BaseAgent) -> None:
        """Register ``agent`` and overwrite any previous agent with the same name."""
        self._agents[agent.name] = agent

    # ---- Lookup -------------------------------------------------------
    def get(self, name: str) -> Optional[BaseAgent]:
        """Return the agent registered as ``name`` or ``None``."""
        return self._agents.get(name)

    def get_for_action(self, action: str) -> Optional[BaseAgent]:
        """Return the first agent that declares ``action`` as supported.

        Iteration order is registration order, so the manifest can intentionally
        give precedence to a specific implementation.
        """
        for agent in self._agents.values():
            if agent.can_handle(action):
                return agent
        return None

    def list_names(self) -> List[str]:
        """Sorted list of registered agent names."""
        return sorted(self._agents)

    def list_agents(self) -> List[BaseAgent]:
        """Snapshot list of all registered agents."""
        return list(self._agents.values())

    # ---- Diagnostics --------------------------------------------------
    async def status_all(self) -> List[AgentStatus]:
        """Run :meth:`BaseAgent.status` against every registered agent."""
        out: List[AgentStatus] = []
        for agent in self._agents.values():
            out.append(await agent.status())
        return out

    async def health_check_all(self) -> Dict[str, bool]:
        """``{agent_name: healthy_bool}`` for every registered agent."""
        out: Dict[str, bool] = {}
        for name, agent in self._agents.items():
            try:
                out[name] = await agent.health_check()
            except Exception:  # pragma: no cover - defensive
                out[name] = False
        return out

    async def dispatch(self, request: AgentRequest) -> AgentResponse:
        """Route ``request`` to the agent that can handle ``request.action``.

        Returns an :class:`AgentResponse` with ``success=False`` and a clear
        ``error`` if no agent claims the action — callers never have to
        special-case ``None``.
        """
        agent = self.get_for_action(request.action)
        if agent is None:
            return AgentResponse(
                success=False,
                error=(
                    f"No registered agent handles action '{request.action}'. "
                    f"Registered: {', '.join(self.list_names()) or '(none)'}."
                ),
            )
        return await agent.execute(request)


# ---- Singleton accessor -----------------------------------------------------
_registry: Optional[AgentRegistry] = None


def get_registry() -> AgentRegistry:
    """Return the process-wide :class:`AgentRegistry`, creating it on demand."""
    global _registry
    if _registry is None:
        _registry = AgentRegistry()
    return _registry


def reset_registry() -> None:
    """Drop the cached singleton. Test-only helper."""
    global _registry
    _registry = None
