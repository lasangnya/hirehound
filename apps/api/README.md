# Hirehound API

FastAPI backend and workers. Python 3.12, managed with [uv](https://docs.astral.sh/uv/).

```bash
uv sync                              # install dependencies into .venv
uv run fastapi dev src/api/main.py   # dev server on http://localhost:8000 (docs at /docs)
uv run pytest                        # tests
uv run ruff check . --fix && uv run ruff format .
uv run mypy src tests
```

Settings come from environment variables with the `HIREHOUND_` prefix, or from a `.env` file (see `src/api/config.py`).
