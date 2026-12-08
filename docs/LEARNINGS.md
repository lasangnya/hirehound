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

## Phase 0: Docker Compose + Postgres/pgvector, .env.example (2026-12-07)

- **Compose:** one file describes the local services. `${VAR:?msg}` makes compose refuse to start if a value is missing from `.env`; `$${VAR}` passes a literal `$` through to the container's shell.
- **Named volume (`db-data`):** data survives stopping and restarting; only `docker compose down -v` deletes it.
- **Healthcheck:** `pg_isready` marks the container "healthy" only when Postgres accepts connections; later the api service will wait on it.
- **Decided:** one `.env` at the repo root for both compose and the API (config.py finds it by path, so it works from any folder). Real env vars override it, which is how Cloud Run will work.
- **Decided:** `database_url` is a required `SecretStr`: missing means a clear startup error; the password shows as `**********` in logs.
- **Decided:** port bound to `127.0.0.1` so the database isn't reachable from the local network. The `vector` extension will be created in the first Alembic migration, not by hand.

## Phase 0: CI with GitHub Actions (2026-12-07)

- **GitHub Actions:** a YAML file in `.github/workflows/` runs on GitHub's machines on every push to `main` and every PR. A job is a fresh VM; steps are shell commands or reusable actions (like Gradle plugins).
- **`uv sync --locked`:** fails if `uv.lock` doesn't match `pyproject.toml`, so a forgotten lock update can't slip through. `ruff format --check` fails instead of rewriting files.
- **Decided:** actions pinned to commit SHAs (tags can be moved to other code: a supply-chain risk); `permissions: contents: read` so the workflow token can't write to the repo; `concurrency` cancels outdated runs.
- **Decided:** tests must run without a `.env` or database (CI has neither); tests that need Postgres will get a service container later.

## Phase 1: Alembic migrations and first tables (2026-12-08)

- **SQLAlchemy 2 models:** a class per table, `Mapped[str | None]` decides the column type *and* whether it's nullable (like a Room `@Entity` with Kotlin nullability). `server_default` is set by Postgres; `default` by Python.
- **Async sessions:** `flush()` sends SQL inside the transaction (you get ids/defaults back), `commit()` makes it permanent. `expire_on_commit=False` because async code can't lazy-load attributes after a commit.
- **Alembic:** `revision --autogenerate` diffs models against the database and writes a migration; always read it, since it can't see extensions and treats renames as drop + add. `alembic check` fails if models changed without a migration (now in CI).
- **Naming convention on `MetaData`:** constraints get predictable names (`uq_jobs_source_source_id`), so migrations are stable and errors are readable.
- **Test database pattern:** a fresh `hirehound_test` is created and migrated once per run; every test runs in a transaction rolled back at the end (savepoints let the code under test call `commit()`). CI gets Postgres from a `services:` container.
- **Decided:** UUID ids (safe to create in the extension/cloud, don't leak row counts); enums stored as plain text (new sources need no migration); money as `Numeric(10, 6)`, never float; `raw` JSONB keeps the original ad for re-parsing.
- **Decided:** `llm_calls` holds only cost/speed; full prompts and responses go to `llm_call_payloads`, written only when `HIREHOUND_LLM_STORE_PAYLOADS=true` (local yes, cloud no) because they contain CV text. Langfuse comes in Phase 7.
- **Decided:** one active CV enforced by the database (partial unique index `WHERE is_active`), not just by app code.

## Phase 1: LLM layer, OpenAI first (2026-12-08)

- **Structured output:** we send a JSON Schema (built from a Pydantic model) with the request, and OpenAI's "strict" mode constrains the model to produce JSON matching it: every field required (optional ones become `type | null`), no extra fields. We still validate with Pydantic; if that fails, one *repair* call shows the model its answer plus the validation errors.
- **Tool calling (concept, built in Phase 5):** you describe functions (name, JSON Schema of arguments); the model can answer "call `get_job(id=...)`" instead of text; your code runs it and sends the result back; repeat until it answers. That loop *is* an agent. The model never runs anything itself: our code decides which tools exist, which is how "agent limited to listed tools" and "approval before writes" are enforced.
- **Provider interface (`Protocol`):** the client only knows `Provider.complete()`; OpenAI's SDK is hidden in one file, and its errors are translated into ours (`TransientLlmError` → retry, `ConfigLlmError` → stop, others → try fallback). Tests use a scripted fake provider, and the real SDK is tested against a fake HTTP transport: no network, no cost.
- **Retries:** exponential backoff (1 s, 2 s, ...) plus random jitter so clients don't retry in lockstep. The SDK's own retries are off so every attempt is logged.
- **Decided:** Chat Completions API (not the newer Responses API) because Ollama speaks the same format, so Ollama later = `HIREHOUND_OPENAI_BASE_URL`. Defaults: `gpt-6-luna` (small, $0.10/$0.50 per 1M), `gpt-6.2-sol` (strong, $2/$10), fallback `gpt-6.1-terra`; all in settings, prices in `pricing.py`, startup fails if a model has no price.
- **Decided:** every attempt is logged with its cost, including failed validations (they're paid for too); each log write is its own transaction so it survives the caller's rollback. Monthly budget is checked before each call (default $5), on top of the budget set in the OpenAI project.

## Phase 1: LLM layer, Ollama provider (2026-12-08)

- **Routing by model name:** `ollama/qwen3:8b` goes to Ollama, a bare name like `gpt-6-luna` (or `openai/...`) goes to OpenAI. The client holds one provider per prefix, so one setup can mix them: a free local small model, with OpenAI for letters and as the fallback when Ollama is down. Only a known prefix is split off, because Ollama names can contain `/` too (`hf.co/org/model`).
- **One SDK, two servers:** Ollama serves the OpenAI Chat Completions API at `/v1`, so `OllamaProvider` subclasses `OpenAIProvider` and changes only three things: no API key, `max_tokens` instead of `max_completion_tokens`, and error messages that say what to do ("is it running?", "run `ollama pull`"). Python note: class attributes (`name`, `token_limit_field`) work like overridable `open val`s in Kotlin.
- **Decided:** local models cost $0 in `pricing.py` but are still logged with tokens and latency, so speed is comparable. The OpenAI key is only required when a configured model is an OpenAI one, and startup fails if a model has no provider.
- **Decided:** Ollama in Compose is optional (`--profile ollama`); plain `docker compose up -d` still starts only Postgres. On a Mac the native Ollama app is preferred, because Docker can't use the Apple GPU.

## Phase 1: CV parser (2026-12-08)

- **Schema design for extraction:** the Pydantic schema is sent as JSON Schema, so `Field(description=...)` is part of the prompt ("years ONLY if stated, never estimate"). Nullable fields (`int | None`) give the model an honest way to say "not in the CV"; without them it fills gaps by guessing. Enums (`SkillCategory`) and regex patterns (`YYYY-MM`) are enforced by strict mode and checked again by Pydantic.
- **Quotes as evidence:** each skill carries an exact quote, and experience bullets must be copied word for word. Code then checks every quote against the CV text and drops (and reports) the ones it can't find. A model can't be trusted to "not invent", but a substring check can be. The comparison keeps only lowercase letters and digits, because PDF text has broken lines, hyphens and odd bullets.
- **PDF text:** `pypdf` reads the text layer page by page. A scanned CV has no text layer, so very little text means "export it as a text PDF" (no OCR for now). More than 5 pages is refused before any text is read: it's probably the wrong file, and it would cost tokens.
- **Decided:** no contact details in the parsed CV (matching doesn't need them). Years only when stated, never estimated from dates. The newest import becomes the active profile; old versions stay in `profiles`. Parsing goes through a command (`python -m api.cv.import_cv`, with `--dry-run`); an API endpoint comes with the web app.
- **Decided:** tests build a small PDF in memory from a synthetic CV (a fictional person), so the repo has no binary fixture and no real CV.

## Phase 1: Bundesagentur connector and common job schema (2026-12-08)

- **Common schema (`JobIn`):** every source maps its ads to one Pydantic model, so storage and matching never see a source's own format. Each connector keeps the original payload in `raw`, so we can re-map later without fetching again.
- **The API:** the Bundesagentur has no official public API; its own job search uses endpoints documented by the community (bundesAPI on GitHub), with a published client id. Checked live: the old `/pc/v4/jobs` path now returns 403; search is `/pc/v6/jobs` (no ad text), and the full text (Markdown) comes from `/pc/v4/jobdetails/{base64(refnr)}`, so it's one details call per ad. Requests are sequential with a short pause (it's a public service). If an endpoint refuses us, we stop and look for the documented way; we don't disguise the client.
- **httpx client:** `httpx2.AsyncClient` with a timeout; retries only on 429/5xx and network errors (a 403/404 won't get better). Tests use `MockTransport`, a fake server inside the test, so the real client code runs with no network.
- **Upsert:** `INSERT ... ON CONFLICT (source, source_id) DO UPDATE` is one atomic statement, so two runs at once can't create duplicates (a "select, then insert" can). `RETURNING (xmax = 0)` tells whether the row was inserted (true) or updated.
- **Run log (`ingest_runs`):** every run records fetched / new / updated / unchanged / skipped / failed and its status. Each job is committed on its own, so one bad ad doesn't lose the rest. An ad already stored with the same `aenderungsdatum` (last-changed time) is "unchanged" and its details aren't downloaded again.
- **Decided:** search "Full Stack AI Engineer", all of Germany, posted in the last day (all settings). English is preferred, not required: each job gets a detected language (a count of common English and German words, no library) and German ads are kept; `HIREHOUND_JOBS_ENGLISH_ONLY=true` drops them. Remote: `homeofficeprozent` 100 → remote, home office possible → hybrid. Salary only when it's a yearly figure. The job URL is the Bundesagentur page; the employer's own link stays in `raw` for deduplication later.
- **Seen in the first real run:** search is loose ("Java Entwickler" matches "Full Stack AI Engineer"), so ranking will have to sort out relevance. Each request takes a few seconds, so a run with 5 new ads took about 28 s.

## Phase 1 milestone: Docker image, Compose stack, job worker (2026-12-08)

- **Two-stage Dockerfile:** stage 1 has uv and installs everything into `/app/.venv`; stage 2 copies only the venv, the migrations and `alembic.ini` into a clean `python:3.12-slim` image, with no uv or build tools. Both stages use the same base image, so the venv's Python paths match. Dependencies are installed before the code is copied, so that Docker layer is rebuilt only when `uv.lock` changes, not on every code change. The image runs as a non-root user. It's 433 MB: the slim Python image plus about 180 MB of dependencies (openai, SQLAlchemy, uvloop and psycopg are the biggest).
- **One image, many commands:** the API, `alembic upgrade head`, the worker and a one-off fetch are all the same image with a different command. Cloud Run works the same way (a service for the API, a job for the fetch).
- **Start order in Compose:** `depends_on` with `condition: service_healthy` (wait for Postgres to accept connections) and `service_completed_successfully` (wait for `migrate` to exit with 0). So the API and worker never start against an old schema. A YAML anchor (`x-api: &api`) shares the build, env and dependencies between the three services.
- **Hostnames:** inside Compose the database is `db`, not `localhost`, so Compose sets its own `HIREHOUND_DATABASE_URL` and `.env` stays right for running outside Docker. `host.docker.internal` reaches the Mac itself (the native Ollama app).
- **Python datetime trap:** subtracting two aware datetimes with the *same* `tzinfo` uses wall-clock time and ignores the offset change, so across a daylight-saving switch it says 24 h instead of 23 h. Convert to UTC before subtracting. `ZoneInfo("Berlin")` raises a `KeyError` subclass, which Pydantic doesn't report as a validation error, so the validator turns it into a `ValueError`.
- **Decided:** the worker is a small Python loop (fetch at start-up, then daily at 07:00 Europe/Berlin, both settings) instead of cron in the container: no extra software, and the scheduling is easy to test. A crashed fetch is logged and the loop carries on. In the cloud, Cloud Scheduler will start `api.sources.fetch` directly.
- **Decided:** CI also builds the image and imports the app inside it, so a broken Dockerfile fails the PR. Checked the milestone from an empty database in a separate Compose project (other ports, removed afterwards): migrated, 5 real jobs fetched, API healthy.

## Phase 2: Chunks, embeddings, vector and full-text indexes (2026-12-08)

- **Embeddings:** an embedding model turns a text into a fixed-length list of numbers (1536 for `text-embedding-3-small`), placed so that texts with similar meaning are close together, even across languages and with no words in common. **Cosine similarity** (the angle between two vectors) measures closeness; these vectors come back with length 1, so it's a plain dot product. First real test: "Experience with Jetpack Compose" vs "Android UI development in Kotlin" 0.46, vs the German "Erfahrung mit Android-Entwicklung in Kotlin" 0.43, vs "Wir bieten 30 Tage Urlaub" 0.05.
- **Why chunks:** one vector for a whole ad blurs tasks, requirements and benefits together. One per section keeps them sharp, lets matching compare CV skills with *requirements* (not with "free fruit"), and gives the fit verdict a section to quote. Each chunk is embedded with its context ("job title – heading\ntext"), but stored exactly as in the ad, so quotes can be checked later.
- **Chunking by rules, not an LLM:** headings come in many styles (Markdown `#`, bold, ALL CAPS, plain short lines like "Das bringst du mit"); an English and German phrase list maps them to a section. The order of the list matters ("von Vorteil" is nice-to-have, "Vorteile" are benefits). Contact and how-to-apply sections are dropped: names, phone numbers and emails don't help matching and shouldn't sit in vectors. Long sections are split at about 1,500 characters, repeating one line as overlap. Checked on the 5 real ads, which found two heading bugs (a "..." ending, a vague phrase "the team").
- **pgvector:** a `vector(1536)` column, and an **HNSW** index (a graph of near neighbours) so "ORDER BY embedding <=> query LIMIT k" doesn't compare against every row. `<=>` is cosine distance (1 − similarity). The index is approximate: much faster, and it may very rarely miss a true neighbour, which is fine for ranking.
- **Full-text search:** a generated `tsvector` column (Postgres keeps it up to date) with a **GIN** index (word → rows). German sections use the German dictionary, so "Entwicklungsumgebung" finds "Entwicklungsumgebungen" (same stem). First real query showed why both are needed: "python fastapi" as keywords found nothing (no ad has both words), while vector search ranked the LLM/ML role first by meaning.
- **Embeddings never fall back to another model:** different models put vectors in different spaces, so a fallback vector would silently be incomparable with the stored ones. Transient errors are retried; then the job is marked failed and retried at the next run.
- **Alembic and pgvector:** autogenerate wrote `pgvector.sqlalchemy.vector.VECTOR(...)` without an import; a `render_item` hook in `migrations/env.py` now writes `Vector(1536)` and adds the import, so future migrations need no hand edits.
- **Python notes:** a lambda in a loop captures the *variable*, not its current value (ruff B023); `functools.partial` binds the values now. A name bound by `except ... as error` is deleted when the block ends, so don't reuse it afterwards. `now()` in Postgres is the transaction's start time, so tests that need "later" add an interval.
- **Decided:** `text-embedding-3-small` through OpenCode ($0.02 per 1M tokens; the 5 real jobs = 31 chunks, 5,723 tokens, $0.000114). `jobs.indexed_at` vs `updated_at` decides what needs (re)indexing; the worker indexes after every fetch; `python -m api.matching.indexing [--all]` does it by hand. The vector size is a constant (`EMBEDDING_DIMENSIONS`) checked at indexing time, with a clear error if a new model doesn't fit.

## Phase 2: Hybrid search, rank fusion, reranker (2026-12-08)

- **Queries from the CV:** a summary (headline + top skills), one per skill, and the most recent experience bullets, all embedded in one call (fractions of a cent). Skills also go to keyword search, since exact terms ("Kotlin", "FastAPI") are where keywords beat vectors; whole sentences only go to vector search.
- **Two searches per query:** vector search (`<=>` cosine distance, HNSW index) and full-text search (`@@` with `ts_rank_cd`). Chunks were indexed with English or German stemming, so the keyword query is built both ways and joined with `||` (OR). Only sections that describe the job are searched (overview, responsibilities, requirements, nice-to-have, other): benefits and "about us" would match on noise ("Kotlin workshops" under benefits isn't a Kotlin job).
- **Reciprocal rank fusion (RRF):** every result list ranks jobs; a job gets `1 / (60 + rank)` from each list it appears in, and the sums decide. It combines *ranks*, not raw scores, because cosine similarity and `ts_rank` are on different scales. Within one list a job counts once (its best chunk), so an ad with many similar sections can't push others down. Pure function, so its maths is unit-tested.
- **Reranker:** one small-model call reads the CV summary and each top candidate's requirements side by side and scores 0-100. Search finds texts that *look* alike; the reranker can judge fit ("needs 5 years of Go" vs a CV with 1). Its scores are absolute, so they also say when *nothing* fits, which RRF can't. The prompt marks ads as untrusted; job numbers the model invents are ignored, skipped jobs keep their search order, and a reranker error falls back to the search order.
- **Decided:** an LLM reranker instead of a cross-encoder model (would add PyTorch, gigabytes) or a rerank API (another key and provider). It costs about $0.0003 for 5 candidates, about $0.001 for 25. `--no-rerank` skips it.
- **Evidence:** the strongest hits per job, one per distinct section (three queries matching the same section are one piece of evidence), kept for the fit verdict and the UI.
- **Seen on real data (synthetic Android CV, 5 jobs):** fusion scores were nearly equal (0.063–0.065), because with 5 jobs every job is in every list; RRF needs a bigger pool. The reranker scored all 5 at 25 or below (correct: none is an Android job) and moved the ML role to last. Total cost $0.000276.
- **Python notes:** `list.sort()` is stable, also with `reverse=True`, so equal keys keep their earlier order; that's how skipped jobs stay in search order.

## Phase 2: Fit verdict with quotes (2026-12-08)

- **Verdict schema (`FitVerdict`):** a score from 0 to 100, a two-sentence summary, `matched` requirements (ad quote + CV quote) and `missing` ones (ad quote + must/nice). One small-model call per job, with the parsed CV (no contact details) and the ad (marked untrusted).
- **Quotes are checked by code, again:** every ad quote must be in the ad, every CV quote in the CV; failing items are dropped and stored in `matches.dropped` with the quote that failed. The check moved to a shared `api/quotes.py` (used by the CV parser too) and now needs at least 3 letters or digits, so "Go" can't "appear" inside "good". Limit: it proves a quote *exists*, not that it's the *right* quote for that requirement.
- **Only quote what's verified:** in the prompt, text in double quotes is verified to be in the CV (skill evidence, bullets, and education or languages *when written that way in the CV*); the model may only cite those. Found on real data: the model quoted my rendered line "Languages: German (B1)", which isn't in the CV in that form, so a true fact was dropped. Quoting verified language/education lines fixed it.
- **Prompt lesson from real data:** the first prompt said "requirements" and the model also listed the ad's *tasks* ("you will build APIs") as missing requirements (14 items). Saying what a requirement is, with an example of each, cut it to 9 real ones.
- **Caching in `matches`:** one verdict per (job, profile), reused until the ad changes (`jobs.updated_at > computed_at`) or a new CV is imported (new profile). An upsert replaces an outdated verdict.
- **SQLAlchemy identity map:** a session keeps one Python object per row. The cache lookup had loaded a `Match`; the upsert's `RETURNING` then gave back *that* object with its old values. `execution_options(populate_existing=True)` makes it take the new ones. A test caught it (the old score 82 instead of the new 90).
- **Parallel LLM calls:** verdicts run with `asyncio.gather`, at most 4 at once (`asyncio.Semaphore`). A session can't be shared between concurrent tasks, so the calls don't touch the database and the results are saved one by one afterwards. One failed verdict doesn't stop the others.
- **Seen on real data (synthetic Android CV):** Zalando backend 15/100, NT-ware full stack 28/100, with C#/.NET, Java and frontend as missing must-haves. About $0.001 per verdict with `gpt-6-luna`.

## Phase 2: Hard filters before the LLM (2026-12-08)

- **Why rules, not the LLM:** they're free, instant and predictable, so jobs that clearly don't fit never cost a reranker or verdict call. They run after rank fusion and before the reranker.
- **Conservative by design:** a job is only hidden when the ad says so clearly, an unknown candidate value (no German level, no dates) never filters, and every hidden job keeps the sentence that caused it ("requires German C2, you have B1 ← '…fluent German language skills (min. level C2)'"). A wrong filter is then easy to spot instead of silently losing a job.
- **German:** a sentence counts when it mentions German *and* a language word (fluent, Kenntnisse, Niveau, C1…), isn't nice-to-have ("von Vorteil", "a plus") and isn't under benefits or nice-to-have. The level is a CEFR code or a level word (verhandlungssicher → C1, Muttersprache → C2, gute → B2); "German skills" with no level counts as B2. Only the German clause is read, so "English C1, German B1" means B1. Your level comes from the CV, or from `HIREHOUND_MATCH_GERMAN_LEVEL`.
- **Years:** "3+ years", "Mind. 3 Jahre", "more than five years" (number words too), only in sentences about experience; filtered only above your years plus a tolerance (default 2), so stretch roles stay. Your years are the CV's stated total, else counted from your first role's start date (labelled as such).
- **Location:** chosen cities (Munich = München) or remote; empty means anywhere (your setting: all of Germany).
- **Sentences, not lines:** found on a real ad: the "five years" sat in a long paragraph and the quote showed its unrelated start. Splitting into sentences (only before a capital letter, so "Mind. 3 Jahre" stays whole) makes the quote exact, and stops "a plus" in one sentence from cancelling a requirement in the next. Whitespace is normalised, which also removes the ads' non-breaking spaces.
- **Seen on real data (synthetic CV, German B1):** the Java ad requiring German C2 is hidden; with 1 year stated and "Berlin or remote", the ML role (5+ years, Munich) and two other non-Berlin jobs are hidden too.

## Phase 2: Matches endpoint with SSE streaming (2026-12-08)

- **Server-Sent Events (SSE):** one long HTTP response (`text/event-stream`) where the server writes `event: name` / `data: {json}` blocks as things happen; the browser reads them with `EventSource` (or `fetch` + a stream reader, which can send an auth header). Simpler than WebSockets when only the server talks. FastAPI 0.165 has it built in: a path operation that `yield`s `ServerSentEvent`s with `response_class=EventSourceResponse`. It also sends a `: ping` comment every 15 s while idle (so proxies don't close a quiet connection) and keeps dependencies (the DB session) open until the stream ends.
- **Event design:** `job` events for the ranked list straight after search (with any cached verdict), `filtered` with the hidden jobs and reasons, then one `verdict` (or `verdict_failed`) per job *as each finishes*, then `done` with counts and cost, or `error` (e.g. budget used up). The UI can show the list in about 3 s and fill in verdicts as they arrive. Payloads are Pydantic models, reusing the verdict's own models.
- **Async generator + `as_completed`:** `stream_matches()` yields events; verdict calls run as tasks (at most 4 at once) and `asyncio.as_completed` hands them back in finishing order, each saved and yielded right away. A `finally` cancels unfinished tasks, so a client that disconnects stops further LLM spending. The command's `match_jobs()` just collects the same events, so there's one implementation.
- **Errors before vs during the stream:** once streaming starts, the status (200) is already sent, so problems become an `error` event. Checks that can fail early (no CV → 409, auth → 401/503) are dependencies, resolved before the first byte.
- **Auth:** single-user bearer token (`HIREHOUND_API_TOKEN`) on every endpoint except `/health`, because they read the CV and spend money. No token configured → 503 instead of running open. `secrets.compare_digest` takes the same time however much of the token matches, so timing can't reveal it.
- **Testing the endpoint:** `httpx2.ASGITransport` calls the app in-process on the *same* event loop as the async test DB session (`TestClient` runs its own loop). Two traps: pytest collects any function named `test_*` (a helper `test_settings` became a "test"), and FastAPI reads a dependency override's signature (`**values` turned into query parameters → 422); overrides should take no parameters.
- **Seen for real (synthetic CV, temporary profile, deleted afterwards):** job list after 3.2 s, verdicts at 7.9, 11.1, 17.0 and 17.4 s, done at 17.4 s, $0.004; the same request with cached verdicts took 3.3 s (search + reranker only).

## Phase 2 milestone: first run with the real CV (2026-12-08)

- **Reasoning models count their thinking as output.** `gpt-6-luna` spent part of its budget on hidden reasoning (17 of 30 tokens in a tiny test), so parsing a 2-page CV needed about 5,000 output tokens and hit the 4,096 limit. Default raised to 16,384 (a ceiling, not a target).
- **Failed calls cost money too.** A cut-off answer had been logged as 0 tokens / $0 although it was billed (19.5 s, 4,096 tokens), so the budget check undercounted. `OutputTruncatedError` now carries the usage and the client logs its cost.
- **Validate formats strictly.** The model turned "01/2027" into `0107`, which `\d{4}` accepted; years must now be 19xx/20xx, so a bad date triggers the repair call instead of being saved.
- **The quote check needs quotable text in the right shape.** Degree and university sit on separate CV lines, so the model's joined quote wasn't found and a requirement the CV *does* meet was dropped in 5 of 10 verdicts. The prompt now offers them as separate quotes.
- **Reposts:** employers post one ad per city (3× PwC, 4× ERNI); one result per company and title (city and gender tag like "(m/w/d)" ignored), with the other locations listed, so they don't take several slots and several paid verdicts.
- **Output language:** summaries and requirement names are always English; quotes stay in the ad's language.
- **Run:** 42 jobs (7-day fetch, $0.0009 to index), 11 hidden by the German filter (the CV lists no German), top 10 with verdicts, $0.017 including the CV parse. No strong fit for this CV among them (best 58/100); the search term finds DevOps and data roles too. Open for the real run: German level, more search terms, and sorting the final list by fit score.
