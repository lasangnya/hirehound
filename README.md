# Hirehound

[![CI](https://github.com/lasangnya/hirehound/actions/workflows/ci.yml/badge.svg)](https://github.com/lasangnya/hirehound/actions/workflows/ci.yml)

Open-source job copilot. It finds fresh job ads, explains why each one fits your CV (with quotes from the ad), shows your skill gaps, and helps you apply with a tailored CV and cover letter, only with your approval.

> **Status:** early development. It fetches fresh jobs from the Bundesagentur für Arbeit and parses your CV; matching and the web app come next. Progress is tracked in [docs/TASKS.md](docs/TASKS.md).

## What it will do

- Fetch new jobs daily (Bundesagentur für Arbeit, Greenhouse, Ashby, Lever) and save any job page with a one-click browser extension
- Rank jobs against your CV with reasons and quotes from the ad
- Show skill gaps across your best matches
- Draft a tailored CV and cover letter that use only facts from your CV, and log the application after you approve it
- Run locally with Docker Compose, with a free local model (Ollama) or your own API key

## Stack

FastAPI · PostgreSQL + pgvector · Next.js · Chrome extension (MV3) · MCP server · Docker · GCP Cloud Run

## Repository layout

```
apps/api        FastAPI backend and workers
apps/web        Next.js web app
apps/extension  Chrome clip extension
apps/mcp        MCP server
packages/evals  Eval sets and runners
infra           Docker, Cloud Run and scheduler config
docs            Spec, task list, learnings
```

See [docs/SPEC.md](docs/SPEC.md) for the full design.

## Run locally

Needs Docker.

```bash
cp .env.example .env              # then change the password, search terms and LLM key
docker compose up -d --build      # database, migrations, API, job worker and web app
```

- Web app: http://localhost:3000. "Find matches" streams your best jobs, each fit verdict filling in as it's ready, sorted by fit. It costs a little per run (about $0.015 for 10 new verdicts; verdicts already computed are reused). Click a job for its detail page: the full ad with the verdict's quotes marked (what you match, what's missing) and the verdict next to it. **Skill gaps** (`/gaps`) counts what your 20 best-fitting jobs ask for that your CV doesn't show, most wanted first, each with the ads' own words. The **clip extension** (`apps/extension`, see its README) saves the job ad you're reading, on LinkedIn or any careers page, and shows its fit.

- API: http://localhost:8000/docs. Every endpoint except `/health` needs `Authorization: Bearer <HIREHOUND_API_TOKEN>` (set it in `.env`).
- Matches for your CV, streamed as they're ready: `curl -N -H "Authorization: Bearer $TOKEN" localhost:8000/matches`
- The worker fetches jobs right away, then every day at 07:00 (Berlin). Watch it with `docker compose logs -f worker`.
- What to search for is set in `.env` (`HIREHOUND_JOBS_*`).
- Optional local LLM: `docker compose --profile ollama up -d` (on a Mac, the native Ollama app is faster).

Import your CV (keep it in `data/`, which is never committed). For development work on the API you also need [uv](https://docs.astral.sh/uv/):

```bash
cd apps/api
uv run python -m api.cv.import_cv ../../data/cv.pdf --dry-run   # check the result first
uv run fastapi dev src/api/main.py                              # API with auto-reload
```

## Privacy

Hirehound is a single-user tool you run yourself. Your CV, applications and API keys stay in `data/` and `.env`, which are never committed.

## License

[MIT](LICENSE)
