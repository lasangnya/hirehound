# Hirehound

[![CI](https://github.com/lasangnya/hirehound/actions/workflows/ci.yml/badge.svg)](https://github.com/lasangnya/hirehound/actions/workflows/ci.yml)

Open-source job copilot. It finds fresh job ads, explains why each one fits your CV (with quotes from the ad), shows your skill gaps, and helps you apply with a tailored CV and cover letter, only with your approval.

> **Status:** early development. It fetches jobs from the Bundesagentur für Arbeit and from the Greenhouse, Lever and Ashby boards of companies you follow, lists the jobs in your LinkedIn alert emails (Gmail, read-only; [setup](docs/GMAIL.md)), clips ads from any page, ranks them against your CV with quoted reasons, drafts a fact-checked CV and cover letter with your approval, and tracks your applications. Matching and letter quality are measured with evals in CI. Progress is tracked in [docs/TASKS.md](docs/TASKS.md).

## What it will do

- Fetch new jobs daily (Bundesagentur für Arbeit, Greenhouse, Ashby, Lever) and save any job page with a one-click browser extension
- Rank jobs against your CV with reasons and quotes from the ad
- Show skill gaps across your best matches
- Draft a tailored CV and cover letter that use only facts from your CV, and log the application after you approve it
- Run locally with Docker Compose, with a free local model (Ollama) or your own API key

## Evals

Matching is measured, not just tested. Every pull request runs the matching eval and fails if a score drops below the baseline.

| Eval set | Metric | Search only | With LLM reranker |
|---|---|---|---|
| Synthetic (38 ads, 12 picks) | Precision at 10 | 0.90 | 1.00 |

- **Precision at 10:** of the top 10 jobs shown, the share the candidate would apply to. The feed shows 10 jobs, so every wrong one costs reading time and a paid verdict.
- **Synthetic set:** a fictional senior Android engineer and 38 made-up ads, labelled by hand. Most of the 26 skips are traps that share words with the CV but are the wrong job (Kotlin backend, Android platform C++, junior Android, iOS, React web-only, QA). Three good fits break a hard filter (German C1, on site in Munich, 12+ years) and must be hidden.
- **The reranker earns its call:** search alone lets the junior Android trap reach #7; the reranker moves it out. 1.00 is the ceiling, so the reranked score now guards against regressions; the set will need harder traps to show further gains.
- **No API key in CI:** model answers were recorded once and are replayed, so the eval is free and gives the same result every run. A changed prompt or ad makes the replay fail until it's re-recorded.
- **Your own set:** `packages/evals` can snapshot your jobs and CV into `data/` (never committed) and score matching against your own labels.

### Cover letters

The apply agent's letters are graded by an LLM judge on a rubric, and the judge is tested too. Every pull request replays both and fails if a score drops.

| Eval set | Judge score | Grounded | Specific | Tone | Form | Fact-checked | Judge calibration |
|---|---|---|---|---|---|---|---|
| Synthetic (12 letters) | 0.98 | 1.00 | 0.98 | 0.96 | 1.00 | 0.83 | 1.00 |

- **The judge:** the strong model grades each letter from 1 to 5 on four criteria with fixed anchors: *grounded* (every claim is in the CV), *specific* (the evidence fits this ad), *tone* (no stock phrases), *form* (structure, length, the ad's language). It writes its reason before its score.
- **Testing the judge:** hand-written letters, each a copy of a good one with one planted defect (invented facts, stock phrases, a generic letter, the wrong language). The judge must score each below its good twin on the right criterion: 6 of 6. Writing the good letters showed how strict it is: it caught three small embellishments of my own before the good letters scored 5/5.
- **Fact-checked:** the share of letters with no sentence left flagged by the app's own fact check after its one redraft. The two flags left are pedantic (an offer to talk about "what I learned"; "the booking flow's crash rate" for a CV line about the booking flow's migration), while the judge rates both letters fully grounded: the checker errs on the strict side.

Details: [packages/evals](packages/evals/README.md).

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
