# syntax=docker/dockerfile:1.6
# ─────────────────────────────────────────────────────────────────────
# Camdy Engine — production container
# Target: Cloud Run, Hugging Face Spaces (Docker SDK), any container host.
# Cloud Run injects PORT; we listen on it.
# ─────────────────────────────────────────────────────────────────────
FROM python:3.11-slim AS base

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    PORT=8000

# Native deps:
#   libgl1, libglib2.0-0      → trimesh / pyrender / OCCT mesh display
#   libglu1-mesa, libosmesa6  → headless OpenGL for pyrender
#   libxrender1, libxext6     → CadQuery / OCCT runtime
#   libgomp1                  → manifold3d, numpy threading
#   curl, ca-certificates     → diagnostics + ADC token fetch fallback
RUN apt-get update && apt-get install -y --no-install-recommends \
        libgl1 \
        libglib2.0-0 \
        libglu1-mesa \
        libosmesa6 \
        libxrender1 \
        libxext6 \
        libgomp1 \
        curl \
        ca-certificates \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

# Install Python deps first for cacheability.
COPY pyproject.toml ./
COPY README.md ./
# A stub package layout so `pip install -e .` resolves; real source copied below.
RUN mkdir -p src && touch src/__init__.py
RUN pip install --upgrade pip setuptools wheel \
    && pip install -e .

# Now copy the actual source.
COPY src/   ./src/
COPY web/   ./web/
COPY tests/ ./tests/

# Cloud Run health probe friendliness — short start period via small import surface.
EXPOSE 8000

# Single-worker uvicorn is intentional: Camdy state lives in process-local
# dicts (manifests, plans). Scale horizontally by deploying multiple instances
# behind a sticky-session load balancer rather than forking workers.
CMD ["sh", "-c", "exec uvicorn src.server:app --host 0.0.0.0 --port ${PORT:-8000} --proxy-headers --forwarded-allow-ips=*"]
