# Learnings

One short entry per task: what I learned, what I decided and why.

## Phase 0: Repo setup (2026-12-07)

- **Learned:** git tracks files, not folders, so empty folders need a placeholder (`.gitkeep`). A `.gitignore` only stops untracked files from being added; a file already committed stays tracked.
- **Decided:** commit with the GitHub noreply email and turn on "Block command line pushes that expose my email", so a personal address can't leak into this public repo.
- **Decided:** `data/` and `.env*` are ignored (except `.env.example`); lockfiles (`uv.lock`, pnpm) and `.python-version` are committed so every machine and CI uses the same versions.
- **Decided:** MIT licence, as in the spec.

## Phase 0: API skeleton, settings, first test (2026-12-07)

- **uv:** `uv add` edits `pyproject.toml` (like package.json), pins exact versions in `uv.lock`, and installs into `.venv`. It also downloaded Python 3.12 on its own because `.python-version` asks for it. `uv run <cmd>` runs inside that venv, so there's no "activate" step.
- **pyproject.toml:** also holds the tool config (ruff, mypy, pytest), so there's one file instead of many dotfiles. Dev-only tools go in `[dependency-groups] dev`.
- **pydantic-settings:** `Settings` is a typed model filled from env vars (prefix `HIREHOUND_`) or `.env`. A bad value (`HIREHOUND_ENV=prod`) fails at startup with a clear error instead of misbehaving later.
- **FastAPI dependencies:** `Depends(get_settings)` injects settings into the endpoint (like Hilt/Koin injection). Tests swap it with `app.dependency_overrides`, so they never read the real `.env`.
- **pytest:** plain functions named `test_*` with bare `assert`; `TestClient` calls the app in-process, no server needed.
- **Decided:** mypy in strict mode with the pydantic plugin from day one (cheaper than adding types later); the return type annotation doubles as FastAPI's response model.
