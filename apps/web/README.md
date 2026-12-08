# Hirehound web app

Next.js (App Router) + Tailwind + shadcn/ui. The job feed: your best matches,
streamed from the API, sorted by fit as the verdicts arrive.

The browser only talks to this app. Its server calls the Hirehound API with
the API token (`src/lib/server/api.ts`, server-only), so the token never
reaches the browser. `/api/matches` passes the API's Server-Sent Events
stream through.

```bash
pnpm install
pnpm dev          # http://localhost:3000 (reads the repo-root .env)
pnpm lint && pnpm typecheck && pnpm test && pnpm build
```

Needs `HIREHOUND_API_TOKEN` (and `HIREHOUND_API_URL` if the API isn't on
localhost:8000). With Docker Compose from the repo root, it runs as `web`.

`AGENTS.md` is written by Next.js itself (guidance for coding agents); keep it.
