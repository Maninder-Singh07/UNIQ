"""Application Automation module (Agent 4), embedded in the host platform.

This package is self-contained and follows the exact same embedding pattern as
the sibling ``sop`` and ``verify`` modules: it exposes a FastAPI router that the
host mounts under ``/api/v1/apply`` in ``src/backend/api/routes.py``.

Two things differ from the standalone Agent 4 app:

  * Adapters — the seed integrations are replaced with LIVE adapters
    (``integrations/live.py``) that read the host's real profile, university,
    SOP, and document-verification data.
  * Composition root — ``container.py`` builds the orchestrator from those live
    adapters instead of the seed ones. Everything else (orchestrator, domain,
    automation, core state/retry/audit/security/storage) is identical to the
    standalone application_agent engine, so the workflow, pause/resume, and
    audit behaviour match exactly.

Cloned subpackages: ``core``, ``domain``, ``automation``, ``orchestrator``,
``integrations/base.py`` (protocols). Only ``integrations/seed.py`` is dropped
(replaced by ``integrations/live.py``) and a host-specific ``api/`` router is
added.
"""
