# UniQ FastAPI backend — production image (Render / Railway / Fly.io / any Docker host).
# Frontend is deployed separately (see frontend/vercel.json + docs/DEPLOYMENT.md).
# Build:  docker build -t uniq-api .
# Run:    docker run -p 8000:8000 -e ENVIRONMENT=production -e UNIQ_API_KEY=... uniq-api
FROM python:3.12-slim

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PIP_NO_CACHE_DIR=1 \
    OMP_THREAD_LIMIT=1 \
    PORT=8000

# System deps: tesseract-ocr (pytesseract), poppler-utils (pdf2image),
# libglib2.0-0 (opencv-python-headless runtime), curl (healthcheck).
RUN apt-get update && apt-get install -y --no-install-recommends \
        tesseract-ocr poppler-utils libglib2.0-0 curl \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

# Dependencies first for layer caching. NOTE: this stack (opencv, PyMuPDF,
# numpy, Pillow) is heavy — expect a ~1.5-2.5 GB image and >512 MB RAM under
# OCR load. Free 512 MB tiers (Render/Railway) may OOM on verify uploads;
# see docs/DEPLOYMENT.md "RAM reality check".
COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt

COPY src ./src

# Runtime user-data dir (uploads/applications). Ephemeral on free tiers —
# data here does NOT survive redeploys/spin-downs. Move to object storage
# (Supabase Storage / R2) before real users; see docs/DEPLOYMENT.md.
RUN mkdir -p /app/storage/data \
        /app/src/backend/modules/apply/storage/data \
    && useradd --create-home uniq \
    && chown -R uniq:uniq /app
USER uniq

EXPOSE 8000

HEALTHCHECK --interval=30s --timeout=5s --start-period=40s --retries=3 \
    CMD curl -fsS "http://127.0.0.1:${PORT}/api/health" || exit 1

# Single worker: in-process state + low-RAM free tiers. Hosts inject $PORT
# (Render/Railway/Fly); default 8000 locally. Never add --reload in prod.
CMD ["sh", "-c", "uvicorn src.backend.main:app --host 0.0.0.0 --port ${PORT:-8000} --workers 1"]
