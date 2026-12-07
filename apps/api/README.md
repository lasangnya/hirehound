# Hirehound API

FastAPI backend and workers. Python 3.12, managed with [uv](https://docs.astral.sh/uv/).

```bash
uv sync                              # install dependencies into .venv
uv run fastapi dev src/api/main.py   # dev server on http://localhost:8000 (docs at /docs)
uv run pytest                        # tests
uv run ruff check . --fix && uv run ruff format .
uv run mypy src tests migrations
```

Settings come from environment variables with the `HIREHOUND_` prefix, or from a `.env` file (see `src/api/config.py`).

## Database migrations (Alembic)

Needs Postgres running (`docker compose up -d` from the repo root).

```bash
uv run alembic upgrade head                            # apply all migrations
uv run alembic revision --autogenerate -m "add x"      # after changing src/api/models.py
uv run alembic check                                   # models and migrations match?
uv run alembic downgrade -1                            # undo the last migration
```

Always read a generated migration before applying it: autogenerate can't see everything (extensions, renames look like drop + add).

Tests that need the database use a separate `hirehound_test` database, recreated on every run. Without a reachable database they are skipped locally (they fail in CI).
