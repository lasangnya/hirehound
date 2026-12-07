# Hirehound spec

Open-source, non-commercial job copilot. Finds fresh jobs, explains the fit with quotes from the ad, shows skill gaps, and helps apply with the user's approval. Runs locally with Docker Compose; the same containers deploy to GCP Cloud Run for testing.

## Components

| # | Component | Job | Tech |
| --- | --- | --- | --- |
| 1 | Ingestion workers | Fetch new job ads daily and normalise them | Python, scheduled jobs |
| 2 | Clip extension | Save the LinkedIn (or any) job the user is viewing, in one click | Chrome MV3, TypeScript |
| 3 | Database | Jobs, CV, matches, applications, embeddings | PostgreSQL + pgvector |
| 4 | Matching engine | Rank jobs against the CV with reasons and citations | Hybrid search + reranker + LLM |
| 5 | Apply agent | Tailor CV, draft cover letter, log the application, with approval | Tool-calling agent |
| 6 | LLM layer | One interface for Ollama and API providers; routing, fallback, cost | Python module |
| 7 | Backend API | Everything behind one API, streaming responses | FastAPI + Pydantic |
| 8 | Web app | Job feed, fit view, skill gaps, agent chat, tracker | Next.js + TypeScript |
| 9 | MCP server | Use Hirehound from Claude or ChatGPT | MCP SDK |

Data flow: sources (Bundesagentur API, Greenhouse/Ashby/Lever, LinkedIn alert emails, clip extension) -> ingestion -> database -> matching -> web app / MCP -> apply agent -> application tracker.

### 1. Ingestion workers
- Connectors: Bundesagentur fuer Arbeit job API; Greenhouse, Ashby, Lever public job boards (list of followed companies); LinkedIn alert emails via Gmail API (read-only, one label)
- Common job schema: title, company, location, remote, language, seniority, salary, posted date, full text, source URL
- Dedup across sources (company + title + location, then embedding similarity); prefer the company's original ad
- Filters before storing: Germany, Berlin/Munich/remote, English, posted in last N days (configurable)
- Scheduler: cron in Docker locally, Cloud Scheduler in cloud
- Retries and a run log (fetched, new, failed)

### 2. Clip extension
- Manifest V3, one button on job pages
- Reads only the page the user is on when they click (no background crawling)
- Sends title, company, text, URL to the backend; works on LinkedIn and any careers page
- Settings: backend URL (localhost or cloud) and API token
- Shows the fit score after saving

### 3. Database
- PostgreSQL 16 + pgvector; Alembic migrations
- Tables: jobs, job_chunks (text + embedding), profile (CV versions, skills), matches (score, reasons, citations), applications (status, dates, files), runs, llm_calls (model, tokens, cost, latency)
- Full-text index (keyword search) + HNSW vector index

### 4. Matching engine
- Parse the CV once into structured skills/experience (Pydantic structured output)
- Chunk each ad by section (requirements, nice-to-have, about) and embed
- Hybrid retrieval: keyword + vector, rank fusion, then reranker
- LLM fit verdict: score, matched requirements, missing skills, each with a quote from the ad
- Hard rules before the LLM: German required, years of experience, location
- Skill-gap report across top matches

### 5. Apply agent
- Tools: get_job, get_profile, tailor_cv, draft_cover_letter, save_application, set_reminder
- Step by step, streams progress; state saved so runs can resume
- Human approval before any write
- Writing rules: warm tone, no invented facts, every claim checked against the CV
- Output: tailored CV (Markdown or LaTeX), cover letter, tracker entry

### 6. LLM layer
- One interface for Ollama and OpenAI / Anthropic / Gemini
- Routing: small model for extraction and scoring, strong model for letters
- Fallback model on error/timeout; retries with backoff
- Pydantic-validated structured output with a repair retry
- Log tokens, cost, latency per call; monthly spending cap

### 7. Backend API
- FastAPI async, Pydantic models
- Endpoints: jobs, matches, profile, applications, clip, agent runs
- SSE for streaming answers and agent progress
- Single-user token auth
- Background tasks for ingestion and matching

### 8. Web app
- Next.js App Router, TypeScript, Tailwind, shadcn/ui
- Screens: job feed by fit, job detail with highlighted matching lines, skill gaps, agent chat with approval buttons, application tracker, settings (sources, model, keys)
- Accessible and responsive; design quality matters

### 9. MCP server
- Tools: search_jobs, explain_fit, start_application, list_applications
- stdio locally (Claude Desktop), HTTP for cloud
- Read-only by default; write tools need confirmation

## Cross-cutting

### Evals
- Golden set from the user's own application history (data/applications.csv, gitignored; ship a synthetic sample in the repo): applied, rejected, interview, skipped
- Matching: precision at 10 against real picks
- Letters: LLM-as-judge with a rubric (facts match CV, tone, length), repeated runs
- Fact check: every claim in a letter must appear in the CV
- GitHub Action runs evals on each PR and fails below baseline

### Guardrails
- Job ads are untrusted: injection test set (ads that say "ignore your instructions" or ask for personal data)
- Agent limited to listed tools; writes need approval
- Personal data never in URLs or logs; keys only in .env
- SECURITY.md stating what is and isn't defended

### Observability
- Langfuse traces for LLM calls and agent steps
- Cost/latency view from llm_calls
- Structured logs for ingestion runs

### Local and cloud
- Docker Compose: api, web, worker, postgres, ollama (optional), langfuse (optional)
- One .env decides local vs cloud
- Cloud: Cloud Run (api, web, worker), Cloud Scheduler, Neon or Supabase Postgres with pgvector
- "Deploy your own" guide in README

### Repository
- Monorepo as in CLAUDE.md; MIT licence
- README with demo GIF, architecture sketch, eval scores
- CI: lint, type check, tests, evals

## Out of scope
- LinkedIn scraping, multi-user accounts, payments, commercial hosting
