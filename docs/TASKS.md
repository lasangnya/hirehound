# Hirehound task list

Every task builds the real app. "(learn: ...)" marks the concept the owner learns in that task: explain it the first time. Work top to bottom; tick boxes when done. About 8 weeks part-time.

## Phase 0: Setup
- [x] Repo: MIT licence, .gitignore (Python, Node, .env, data/), README stub, monorepo folders (folders and `apps/api` uv init already exist)
- [x] apps/api: add dependencies (fastapi[standard], pydantic-settings, sqlalchemy, alembic, psycopg[binary], pgvector; dev: ruff, mypy, pytest), FastAPI health endpoint, settings from .env, first test (learn: uv, pyproject, pytest)
- [x] docker-compose.yml with Postgres + pgvector; .env.example committed, .env ignored
- [x] CI: ruff, mypy and pytest on every push

## Phase 1: Backend and LLM layer
- [x] Alembic migrations and first tables: jobs, profile, llm_calls (learn: SQLAlchemy, Alembic)
- [ ] LLM layer: one interface for Ollama + one API provider, Pydantic-validated output, retries, fallback, token/cost/latency logging (learn: structured output, tool calling) — OpenAI done; Ollama provider still to add (OpenAI-compatible, via HIREHOUND_OPENAI_BASE_URL); tool calling built with the apply agent in Phase 5
- [ ] CV parser: CV into structured skills and experience
- [ ] Bundesagentur API connector and common job schema
- [ ] Milestone: `docker compose up`, real jobs in the database

## Phase 2: Matching with RAG
- [ ] Chunk job ads by section, embed, add vector and full-text indexes (learn: embeddings, pgvector)
- [ ] Hybrid search + rank fusion + reranker
- [ ] Fit verdict: score, matched and missing skills, each with a quote from the ad
- [ ] Hard filters: German required, years, location
- [ ] Matches endpoint with SSE streaming
- [ ] Milestone: top 10 jobs with reasons and quotes

## Phase 3: Web app and clip extension
- [ ] apps/web with Next.js, Tailwind, shadcn/ui; job feed sorted by fit (learn: App Router)
- [ ] Job detail with highlighted matching lines and a streaming verdict
- [ ] Skill-gap view across top matches
- [ ] Clip extension: save the job being viewed, show its fit score (learn: Manifest V3)
- [ ] Milestone: clip a LinkedIn job and see its fit

## Phase 4: Evals
- [ ] Labelled set from data/applications.csv (gitignored) + synthetic sample set committed
- [ ] Matching eval (precision at 10) and a baseline score
- [ ] GitHub Action that fails below the baseline
- [ ] Milestone: eval score in the README

## Phase 5: Apply agent
- [ ] Agent loop with tools: get_job, get_profile, tailor_cv, draft_cover_letter, save_application (learn: agent loops, state, resume)
- [ ] Approval before every write, streamed progress in the web app
- [ ] Fact check: every claim in a letter must appear in the CV
- [ ] Letter-quality eval with an LLM judge, added to CI
- [ ] Application tracker page
- [ ] Milestone: pick a job, approve the drafts, see it in the tracker

## Phase 6: More sources and cloud
- [ ] Greenhouse, Ashby and Lever connectors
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
