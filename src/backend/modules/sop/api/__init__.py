"""
HTTP transport layer -- the only place that knows about FastAPI.

The business logic in `services/` and `domain/` is deliberately framework-free.
This package is the seam: it converts wire-format JSON into domain objects,
calls `SOPService`, and converts the result back.
"""
