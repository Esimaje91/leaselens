# LeaseLens: one image serving the API and the built React app.
#   docker compose up -d         (see README "Run with Docker")
# Stages: build the frontend (Node), install Python dependencies (uv), then a slim runtime image
# that contains neither Node nor build tools.

# --- 1. Frontend build --------------------------------------------------------------------------
FROM node:26-slim AS frontend
WORKDIR /frontend
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY frontend/ ./
RUN npm run build

# --- 2. Python dependencies ---------------------------------------------------------------------
FROM python:3.12-slim AS backend
COPY --from=ghcr.io/astral-sh/uv:0.13.13 /uv /bin/uv
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy UV_PYTHON_DOWNLOADS=never
WORKDIR /app
# Dependencies first, so code changes don't re-download them.
COPY backend/pyproject.toml backend/uv.lock ./
RUN uv sync --frozen --no-dev --no-install-project
COPY backend/src ./src
RUN uv sync --frozen --no-dev --no-editable

# --- 3. Runtime ---------------------------------------------------------------------------------
FROM python:3.12-slim
RUN useradd --create-home --uid 1000 leaselens \
    && mkdir -p /data && chown leaselens:leaselens /data
WORKDIR /app
COPY --from=backend /app/.venv /app/.venv
COPY backend/alembic.ini ./
COPY backend/migrations ./migrations
COPY --from=frontend /frontend/dist ./frontend
COPY docker/app/entrypoint.sh /usr/local/bin/entrypoint.sh

ENV PATH="/app/.venv/bin:$PATH" \
    PYTHONUNBUFFERED=1 \
    LEASELENS_ENVIRONMENT=production \
    LEASELENS_LOG_FORMAT=json \
    LEASELENS_FRONTEND_DIST=/app/frontend \
    LEASELENS_STORAGE_DIR=/data/uploads \
    LEASELENS_MODEL_CACHE_DIR=/data/models \
    HF_HOME=/data/huggingface

USER leaselens
EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s --start-period=30s --retries=3 \
    CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/api/v1/health', timeout=3)"
ENTRYPOINT ["entrypoint.sh"]
