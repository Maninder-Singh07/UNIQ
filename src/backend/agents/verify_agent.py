"""Wrapper that adapts the document-verification pipeline to :class:`BaseAgent`.

The 5-step pipeline lives in
``src/backend/modules/verify/pipeline/orchestrator.py`` and is exposed to
FastAPI by ``src/backend/modules/verify/api/routers/verify.py``. This wrapper
simply dispatches :class:`AgentRequest` calls into the pipeline's
``run_application_pipeline`` function (and a small set of catalogue lookups)
so other layers of the platform can talk to the Verify capability uniformly.

Supported actions:

  ``verify.health``       -> ``GET /api/v1/verify/health``
  ``verify.universities`` -> ``GET /api/v1/verify/universities``
  ``verify.applications`` -> ``GET /api/v1/verify/applications``
  ``verify.run``          -> ``POST /api/v1/verify/verify`` (file_paths +
                             applicant_record in the payload - no HTTP upload).
"""

from __future__ import annotations

import json
import os
from typing import Any, Dict, List

from .base import AgentRequest, AgentResponse, BaseAgent