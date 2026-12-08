# Hirehound API image. One image, several commands (like Cloud Run later):
#   default             the API (uvicorn on $PORT, default 8000)
#   alembic upgrade head            migrations
#   python -m api.sources.worker    local daily fetch loop
#   python -m api.sources.fetch     one fetch (Cloud Run job)
#
# Build:  docker build -t hirehound-api apps/api

# --- Stage 1: install dependencies and the app into /app/.venv with uv
FROM python:3.12-slim-trixie AS build
COPY --from=ghcr.io/astral-sh/uv:0.13.13 /uv /bin/uv
# Compile .pyc now (faster start), copy files out of the cache, use the image's Python
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy UV_PYTHON_DOWNLOADS=0
WORKDIR /app

# Dependencies first, in their own layer: rebuilt only when uv.lock changes,
# not on every code change
COPY pyproject.toml uv.lock ./
RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --locked --no-dev --no-install-project

# Then the app itself, installed as a normal (non-editable) package
COPY README.md alembic.ini ./
COPY src ./src
COPY migrations ./migrations
RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --locked --no-dev --no-editable

# --- Stage 2: the runtime image: Python + the venv, no uv, no build tools
FROM python:3.12-slim-trixie
# Run as an unprivileged user, not root
RUN useradd --create-home --uid 10001 app
WORKDIR /app
COPY --from=build --chown=app:app /app/.venv /app/.venv
COPY --from=build --chown=app:app /app/alembic.ini ./
COPY --from=build --chown=app:app /app/migrations ./migrations
ENV PATH="/app/.venv/bin:$PATH" \
    PYTHONUNBUFFERED=1 \
    PORT=8000
USER app
EXPOSE 8000
# Shell form so $PORT is expanded (Cloud Run sets it); exec so signals reach uvicorn
CMD ["sh", "-c", "exec uvicorn api.main:app --host 0.0.0.0 --port ${PORT}"]
