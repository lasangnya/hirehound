# Evals

Tests check that the code does what it should. Evals measure how *good* the
results are: here, whether matching ranks the jobs the user would apply to at
the top.

## Eval sets

A set is a CV, a pool of job ads, and a label per ad saying what the user did
with it: `applied`, `interview`, `rejected` (all three are *picks*: jobs the
user chose) or `skipped`.

```
sets/synthetic/       committed: a fictional senior Android engineer, 38 made-up ads
  set.json            name, hard-filter settings for the search
  cv.json             the parsed CV
  jobs/<id>.md        one ad: a header between --- lines, then the ad text
  labels.csv          job,label,labelled_by,note
data/evals/real/      gitignored: the user's own jobs and labels, same format
```

The synthetic set has 12 picks and 26 skips. Many skips are traps that share
words with the CV but are the wrong job (Kotlin backend, Android platform C++,
junior Android, iOS, React web-only, QA, design). Three good fits are hidden by
the hard filters on purpose (German C1, Munich on site, 12+ years).

## Commands

```sh
uv run python -m evals.check sets/synthetic         # validate a set, show its labels
uv run python -m evals.export_real                  # snapshot your DB jobs + CV into data/evals/real
uv run python -m evals.check ../../data/evals/real
```

## Matching eval

```sh
uv run python -m evals.matching                    # synthetic set, replayed: no key, $0
uv run python -m evals.matching --record           # real models; updates sets/synthetic/replay.json
uv run python -m evals.matching ../../data/evals/real --record
uv run python -m evals.matching --write-baseline   # save the scores to baseline.json
uv run python -m evals.matching --check            # exit 1 below baseline.json (CI runs this)
```

Builds a fresh `<db>_eval` database, loads the ads through the app's own
`upsert_job` and `index_job`, and ranks them with `search_jobs`, without and with
the reranker. Score: precision at 10 (picks in the top 10, divided by 10).

LLM answers come from `replay.json` next to the set: recorded once with a key,
then replayed (CI has no key). Changing a prompt, an ad, the CV or a model
makes replay fail with "re-record": run `--record` locally and commit the file.

**Baseline:** `baseline.json` holds the scores a PR must not go below. CI runs
`--check` on every PR. A drop fails the build; a gain passes with a hint to
raise the baseline (`--write-baseline`, then commit it), so the gain is kept.
Replay is deterministic, so there is no tolerance: any drop is a real change.

`export_real` keeps existing ads and never touches `labels.csv`: label new
jobs there. `labelled_by` is `claude` for draft labels and `user` once you've
checked them.

## Letter eval

```sh
uv run python -m evals.letters                    # synthetic set, replayed: no key, $0
uv run python -m evals.letters --record           # real models (~$0.19); updates letters-replay.json
uv run python -m evals.letters --write-baseline   # save the scores under "synthetic-letters"
uv run python -m evals.letters --check            # exit 1 below the baseline (CI)
```

For every pick in the set, the app's own writing flow (`fact_check.write_checked`:
write, fact-check, redraft once) writes a cover letter from `cv.txt`. Then:

- **The judge** (`judge.py`, strong model) grades each letter 1 to 5 on four
  criteria with fixed anchors: grounded, specific, tone, form.
- **Code checks** beside it: no sentence left flagged by the fact check,
  200 to 300 words, none of a list of stock phrases.
- **Judge calibration:** `letter-calibration/*.md` are hand-written letters,
  each a copy of a good one (`defect: none`) with one planted defect
  (`defect: grounded | specific | tone | form`). The judge must score each
  one below its good twin on that criterion. A judge that stops catching
  invented facts fails CI, so its letter scores can't quietly be trusted.

A good letter must really be good: the judge scored my first hand-written
ones 3/5 on grounded for small embellishments ("so every change was checked
before it shipped"). Keep every sentence of a good letter a plain CV fact.
