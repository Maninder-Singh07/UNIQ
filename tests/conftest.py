"""Pytest configuration for the backend test suite.

Puts the repository root on ``sys.path`` so tests can import the backend as
``src.backend.*`` — the same import path Uvicorn uses for
``src.backend.main:app``. This keeps the tests honest: they exercise the real
package layout rather than a test-only shim.
"""

import os
import sys
from pathlib import Path

# Phase 0 beta gate is closed by default in the app. The legacy suite
# exercises SOP/verify/apply flows, so tests explicitly open it here;
# test_phase0_safety.py closes it again to prove the default behaviour.
os.environ.setdefault('UNIQ_ENABLE_DOCUMENT_UPLOAD_SOP', 'true')

REPO_ROOT = Path(__file__).resolve().parent.parent

if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))
