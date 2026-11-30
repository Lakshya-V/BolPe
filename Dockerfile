# ---------- Stage 1: build the PWA ----------
FROM node:20-alpine AS frontend-build
WORKDIR /workspace/frontend
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY frontend/ ./
# vite.config.js writes to ../backend/static
RUN npm run build

# ---------- Stage 2: slim Python runtime ----------
FROM python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    DATABASE_PATH=/app/data/bolpe.db
WORKDIR /app

# Unprivileged user with no login shell.
RUN groupadd --system --gid 10001 bolpe \
    && useradd --system --uid 10001 --gid bolpe --no-create-home --shell /usr/sbin/nologin bolpe

COPY backend/requirements.txt ./requirements.txt
RUN pip install -r requirements.txt
# Fail the build early if the demo neural-voice package is broken. At runtime it needs outbound
# HTTPS/WebSocket access to Microsoft's speech service; without it the browser voice is used.
RUN python -c "import edge_tts"

# App code stays root-owned (read-only to bolpe); only the data directory is writable.
COPY backend/app ./app
COPY --from=frontend-build /workspace/backend/static ./static
# A fresh named volume mounted here inherits this ownership.
RUN mkdir -p /app/data && chown bolpe:bolpe /app/data && chmod 700 /app/data

USER bolpe
EXPOSE 8000

HEALTHCHECK --interval=30s --timeout=5s --start-period=10s --retries=3 \
    CMD ["python", "-c", "import os, urllib.request; urllib.request.urlopen('http://localhost:%s/api/health' % os.environ.get('PORT', '8000'), timeout=3)"]

# Hosts such as Render set PORT; locally it is unset and 8000 is used. `exec` keeps uvicorn as
# PID 1 so it receives stop signals and shuts down cleanly.
CMD ["sh", "-c", "exec uvicorn app.main:app --host 0.0.0.0 --port ${PORT:-8000}"]
