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

`export_real` keeps existing ads and never touches `labels.csv`: label new
jobs there. `labelled_by` is `claude` for draft labels and `user` once you've
checked them.
