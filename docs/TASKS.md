# Hirehound task list

Every task builds the real app. "(learn: ...)" marks the concept the owner learns in that task: explain it the first time. Work top to bottom; tick boxes when done. About 8 weeks part-time.

## Phase 0: Setup
- [x] Repo: MIT licence, .gitignore (Python, Node, .env, data/), README stub, monorepo folders (folders and `apps/api` uv init already exist)
- [x] apps/api: add dependencies (fastapi[standard], pydantic-settings, sqlalchemy, alembic, psycopg[binary], pgvector; dev: ruff, mypy, pytest), FastAPI health endpoint, settings from .env, first test (learn: uv, pyproject, pytest)
- [x] docker-compose.yml with Postgres + pgvector; .env.example committed, .env ignored
- [x] CI: ruff, mypy and pytest on every push

## Phase 1: Backend and LLM layer
- [x] Alembic migrations and first tables: jobs, profile, llm_calls (learn: SQLAlchemy, Alembic)
- [x] LLM layer: one interface for Ollama + one API provider, Pydantic-validated output, retries, fallback, token/cost/latency logging (learn: structured output, tool calling) — tool calling is built with the apply agent in Phase 5
- [x] CV parser: CV into structured skills and experience
- [x] Bundesagentur API connector and common job schema
- [x] Milestone: `docker compose up`, real jobs in the database

## Phase 2: Matching with RAG
- [x] Chunk job ads by section, embed, add vector and full-text indexes (learn: embeddings, pgvector)
- [x] Hybrid search + rank fusion + reranker
- [x] Fit verdict: score, matched and missing skills, each with a quote from the ad
- [x] Hard filters: German required, years, location
- [x] Matches endpoint with SSE streaming
- [x] Milestone: top 10 jobs with reasons and quotes (test run with the current CV; real run after the CV update)

## Phase 3: Web app and clip extension
- [x] apps/web with Next.js, Tailwind, shadcn/ui; job feed sorted by fit (learn: App Router)
- [x] Job detail with highlighted matching lines and a streaming verdict
- [x] Skill-gap view across top matches
- [x] Clip extension: save the job being viewed, show its fit score (learn: Manifest V3)
- [x] Milestone: clip a LinkedIn job and see its fit

## Phase 4: Evals
- [x] Labelled set from data/applications.csv (gitignored) + synthetic sample set committed — real set lives in data/evals/real (same format as the synthetic one); labels drafted by Claude, checked by Lasan
- [x] Matching eval (precision at 10) and a baseline score — synthetic: 0.90 search only, 1.00 with reranker; replayed from a committed cache
- [x] GitHub Action that fails below the baseline — `evals.matching --check` in the CI evals job, scores on the run's summary page
- [x] Milestone: eval score in the README — a test keeps the README table equal to baseline.json

## Phase 5: Apply agent
- [x] Agent loop with tools: get_job, get_profile, tailor_cv, draft_cover_letter, save_application (learn: agent loops, state, resume) — terminal runner for now (`python -m api.agent.run`); approval in the web app is the next task
- [x] Approval before every write, streamed progress in the web app — Application panel on the job page; a closed page leaves the run resumable
- [x] Fact check: every claim in a letter must appear in the CV — the tailored CV too; one automatic redraft, then flagged sentences are highlighted and approving them is a deliberate click
- [x] Letter-quality eval with an LLM judge, added to CI — 12 letters judged on 4 criteria (0.98), the judge itself calibrated on planted defects (6/6), replayed in CI
- [x] Application tracker page — `/applications` grouped into to send, in progress and closed, with a status menu per row; each application's page has the approved letter and CV to copy or download, status, applied date and notes
- [x] Milestone: pick a job, approve the drafts, see it in the tracker — Rheinmetall (German ad): the 2 flagged sentences removed by a change request, clean redraft approved, in the tracker as ready to send; $0.065 for the whole run

## Phase 6: More sources and cloud
- [x] Greenhouse, Ashby and Lever connectors — companies to follow in `HIREHOUND_JOBS_BOARDS`; one request per board, ad HTML turned into text, only jobs in Germany or remote in Europe kept, unchanged jobs not rewritten; checked live on 6 public boards
- [ ] LinkedIn alert emails via the Gmail API, read-only
- [ ] Deduplication across sources, prefer the original ad
- [ ] Deploy to Cloud Run with Neon or Supabase Postgres and a daily Cloud Scheduler fetch (learn: GCP basics)
- [ ] Spending limit on the API key
- [ ] Milestone: the cloud version fetches jobs every morning

## Phase 7: Guardrails, tracing, MCP, launch
- [ ] Injection test set (malicious job ads) in the evals; SECURITY.md (learn: OWASP Top 10 for LLM apps)
- [ ] Langfuse traces for LLM calls and agent steps
- [ ] MCP server: search_jobs, explain_fit, start_application, list_applications
- [ ] README: demo GIF, architecture sketch, eval scores, run locally, deploy your own
- [ ] 60-second demo video, portfolio case study, LinkedIn post
