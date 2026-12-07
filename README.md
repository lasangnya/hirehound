# Hirehound

[![CI](https://github.com/lasangnya/hirehound/actions/workflows/ci.yml/badge.svg)](https://github.com/lasangnya/hirehound/actions/workflows/ci.yml)

Open-source job copilot. It finds fresh job ads, explains why each one fits your CV (with quotes from the ad), shows your skill gaps, and helps you apply with a tailored CV and cover letter, only with your approval.

> **Status:** early development. Nothing runs yet. Progress is tracked in [docs/TASKS.md](docs/TASKS.md).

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

## Run locally (so far)

Needs Docker and [uv](https://docs.astral.sh/uv/).

```bash
cp .env.example .env          # then change the passwords
docker compose up -d          # Postgres 16 + pgvector on localhost:5432
cd apps/api && uv run fastapi dev src/api/main.py   # http://localhost:8000/docs
```

## Privacy

Hirehound is a single-user tool you run yourself. Your CV, applications and API keys stay in `data/` and `.env`, which are never committed.

## License

[MIT](LICENSE)
