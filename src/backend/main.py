"""
Main application entry point.

Run the application with:
    uvicorn src.backend.main:app --port 8000

Or use the startup scripts in the scripts/ directory.

NOTE: do not add --reload when running from a Dropbox-synced folder. The
reloader watches the working directory, and Dropbox touching files (.next,
node_modules, conflict copies) restarts the server mid-request, which surfaces
in the frontend as intermittent "Connection problem" errors. The launcher in
scripts/start-backend.bat omits it for this reason.
"""

from .api.routes import app

__all__ = ["app"]

if __name__ == "__main__":
    import uvicorn
    import os

    host = os.getenv("API_HOST", "127.0.0.1")
    port = int(os.getenv("API_PORT", "8000"))
    reload = os.getenv("API_RELOAD", "false").lower() == "true"

    uvicorn.run(
        "src.backend.main:app",
        host=host,
        port=port,
        reload=reload,
    )
