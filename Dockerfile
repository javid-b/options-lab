# Options Lab backend + desktop web UI (/) + phone web app (/m/) as one container.
# Build:  docker build -t options-lab .
# Run:    docker run -p 8000:8000 -e OPTIONS_LAB_API_TOKEN=change-me options-lab

# --- 1. build the desktop web UI -------------------------------------------------
FROM node:20-slim AS web
WORKDIR /web
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY frontend/ ./
RUN npm run build

# --- 1b. build the phone interface (shares frontend/src/lib and charts) ----------
FROM node:20-slim AS mobile
WORKDIR /build/mobile
COPY mobile/package.json mobile/package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY frontend/src /build/frontend/src
COPY mobile/ ./
RUN npm run build

# --- 2. Python API ---------------------------------------------------------------
FROM python:3.13-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1 \
    OPTIONS_LAB_DATA=/app/data OPTIONS_LAB_KEYS_FROM_ENV_ONLY=1 OPTIONS_LAB_OPTIONS_SOURCE=modelled \
    OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 MKL_NUM_THREADS=1
WORKDIR /app
COPY backend/requirements.txt backend/requirements.txt
RUN pip install -r backend/requirements.txt
COPY backend/ backend/
COPY --from=web /web/dist frontend/dist
COPY --from=mobile /build/mobile/dist mobile/dist
RUN useradd --create-home appuser && mkdir -p /app/data && chown -R appuser /app
USER appuser
WORKDIR /app/backend
EXPOSE 8000
# One worker: simulation sessions and caches live in this process. Hosts set $PORT.
CMD ["sh", "-c", "exec uvicorn app.main:app --host 0.0.0.0 --port ${PORT:-8000} --workers 1 --proxy-headers --forwarded-allow-ips='*'"]
