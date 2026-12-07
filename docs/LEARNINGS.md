# Learnings

One short entry per task: what I learned, what I decided and why.

## Phase 0: Repo setup (2026-12-07)

- **Learned:** git tracks files, not folders, so empty folders need a placeholder (`.gitkeep`). A `.gitignore` only stops untracked files from being added; a file already committed stays tracked.
- **Decided:** commit with the GitHub noreply email and turn on "Block command line pushes that expose my email", so a personal address can't leak into this public repo.
- **Decided:** `data/` and `.env*` are ignored (except `.env.example`); lockfiles (`uv.lock`, pnpm) and `.python-version` are committed so every machine and CI uses the same versions.
- **Decided:** MIT licence, as in the spec.
