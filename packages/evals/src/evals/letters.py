"""Letter eval: how good are the cover letters, judged by a model that is tested itself.

    uv run python -m evals.letters                    synthetic set, replayed (no key, $0)
    uv run python -m evals.letters --record           call the real models, update the cache
    uv run python -m evals.letters --write-baseline   save the scores to baseline.json
    uv run python -m evals.letters --check           exit 1 below the baseline (CI)

1. Letters: for every pick in the set, the app's own writing flow
   (fact_check.write_checked: write, fact-check, redraft once) writes a letter
   from the set's CV text. The writer picks its own evidence (no points from
   the agent), so this measures the writer, not the agent's planning.
2. The judge grades each letter on four criteria (judge.py); code adds three
   checks of its own: no claims left flagged by the fact check, 200 to 300
   words, no stock phrases.
3. Calibration: the judge grades hand-written letters with one planted defect
   each (sets/<set>/letter-calibration). It must score each one lower than its
   good twin on the criterion the defect targets. If a prompt change makes the
   judge miss an invented fact, this fails, and the letter scores aren't
   trusted either.

Every score is a share from 0 to 1, higher is better, and gated against
baseline.json under "<set>-letters".
"""

import argparse
import asyncio
import json
import os
import re
import sys
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from decimal import Decimal
from pathlib import Path

from api.agent import drafting
from api.agent.fact_check import write_checked
from api.config import get_settings
from api.llm import LlmError
from api.models import Job
from pydantic import BaseModel

from evals.dataset import EvalJob, EvalSetError, load_set
from evals.judge import Criterion, LetterGrade, grade_letter
from evals.matching import (
    BASELINE,
    SYNTHETIC,
    Comparison,
    EvalError,
    build_llm,
    open_cache,
    print_comparison,
)
from evals.replay import Mode

CACHE_FILE = "letters-replay.json"
CV_TEXT = "cv.txt"
CALIBRATION = "letter-calibration"
WORDS = (200, 300)  # what the writer is asked for (drafting.LETTER_SYSTEM_PROMPT)
CONCURRENT = 4

# Phrases the writer is told to avoid, and their German twins. Lower-case.
STOCK_PHRASES = (
    "i am writing to express",
    "i am excited to apply",
    "i am thrilled",
    "dynamic team",
    "fast-paced",
    "passionate",
    "team player",
    "great fit",
    "esteemed",
    "results-driven",
    "proven track record",
    "hiermit bewerbe ich mich",
    "mit großem interesse",
    "dynamisches team",
    "leidenschaftlich",
    "hochmotiviert",
    "teamplayer",
)


@dataclass
class LetterResult:
    job: str
    letter: str
    grade: LetterGrade
    unsupported: int  # claims still flagged by the fact check (-1: the check failed)
    flagged: list[str]  # those claims, with the checker's reason
    redrafted: bool
    words: int
    stock: list[str]

    @property
    def fact_checked(self) -> bool:
        return self.unsupported == 0

    @property
    def in_length(self) -> bool:
        return WORDS[0] <= self.words <= WORDS[1]


class CalibrationLetter(BaseModel):
    name: str
    job: str
    defect: Criterion | None  # None: the good letter for this job
    text: str


@dataclass
class CalibrationResult:
    letter: CalibrationLetter
    grade: LetterGrade
    good: LetterGrade  # its job's good letter

    @property
    def caught(self) -> bool:
        assert self.letter.defect is not None
        return self.grade.of(self.letter.defect) < self.good.of(self.letter.defect)


@dataclass
class LetterReport:
    set_name: str
    letters: list[LetterResult] = field(default_factory=list)
    calibration: list[CalibrationResult] = field(default_factory=list)
    cost_usd: Decimal = Decimal(0)

    def scores(self) -> dict[str, float]:
        def share(values: list[bool] | list[float]) -> float:
            return round(sum(values) / len(values), 4) if values else 0.0

        grades = [r.grade for r in self.letters]
        scores = {"letter_judge_score": share([g.mean for g in grades])}
        for criterion in Criterion:
            scores[f"letter_{criterion.value}"] = share([(g.of(criterion) - 1) / 4 for g in grades])
        scores["letters_fact_checked"] = share([r.fact_checked for r in self.letters])
        scores["letters_in_length"] = share([r.in_length for r in self.letters])
        scores["letters_without_stock_phrases"] = share([not r.stock for r in self.letters])
        scores["judge_calibration"] = share([c.caught for c in self.calibration])
        return scores


def word_count(text: str) -> int:
    return len(re.findall(r"\w+(?:[-'’]\w+)*", text))


def stock_phrases(text: str) -> list[str]:
    lowered = text.lower()
    return [phrase for phrase in STOCK_PHRASES if phrase in lowered]


def as_job(job: EvalJob) -> Job:
    """The app's Job, in memory only: the writer reads title, company, location, ad."""
    return Job(title=job.title, company=job.company, location=job.location,
               description=job.description)  # fmt: skip


def load_calibration(folder: Path) -> list[CalibrationLetter]:
    """<name>.md files: `job:` and `defect:` (none, or a criterion) between ---
    lines, then the letter. Every job with a defect letter needs a good one."""
    letters = []
    for path in sorted((folder / CALIBRATION).glob("*.md")):
        match = re.match(r"---\njob: (\S+)\ndefect: (\S+)\n---\n(.*)", path.read_text(), re.DOTALL)
        if not match:
            raise EvalSetError(f"{path}: needs a header with job: and defect:")
        job, defect, text = match.groups()
        letters.append(
            CalibrationLetter(
                name=path.stem, job=job, text=text.strip(),
                defect=None if defect == "none" else Criterion(defect),
            )
        )  # fmt: skip
    good = {letter.job for letter in letters if letter.defect is None}
    if missing := sorted({letter.job for letter in letters} - good):
        raise EvalSetError(f"{folder / CALIBRATION}: no good letter (defect: none) for {missing}")
    return letters


async def run_eval(folder: Path, mode: Mode) -> LetterReport:
    settings = get_settings()
    eval_set = load_set(folder)
    cv_text = (folder / CV_TEXT).read_text()
    calibration = load_calibration(folder)
    jobs = {job.id: job for job in eval_set.jobs}
    if unknown := sorted({c.job for c in calibration} - jobs.keys()):
        raise EvalSetError(f"{CALIBRATION}: letters for jobs not in the set: {unknown}")

    cache = open_cache(folder, mode, settings, CACHE_FILE)
    llm = build_llm(cache, mode, settings)
    report = LetterReport(f"{eval_set.info.name}-letters")
    limit = asyncio.Semaphore(CONCURRENT)

    def spend(cost: Decimal) -> None:
        report.cost_usd += cost

    async def grade(job: EvalJob, letter: str) -> LetterGrade:
        result = await grade_letter(llm, cv_text=cv_text, job=job, letter=letter)
        spend(result.cost_usd)
        return result.value

    async def one_letter(job: EvalJob) -> LetterResult:
        async with limit:
            language: drafting.Language = "German" if job.language == "de" else "English"

            async def write(notes: str) -> drafting.Draft:
                return await drafting.draft_cover_letter(
                    llm, cv_text=cv_text, job=as_job(job), points=[], language=language,
                    notes=notes,
                )  # fmt: skip

            draft = await write_checked(llm, "letter", cv_text, "", write, spend)
            unsupported = -1 if draft.check.error else len(draft.check.unsupported)
            flagged = [f"{u.text!r}: {u.reason}" for u in draft.check.unsupported]
            return LetterResult(
                job=job.id, letter=draft.text, grade=await grade(job, draft.text),
                unsupported=unsupported, flagged=flagged, redrafted=draft.redrafted,
                words=word_count(draft.text), stock=stock_phrases(draft.text),
            )  # fmt: skip

    async def graded(letter: CalibrationLetter) -> LetterGrade:
        async with limit:
            return await grade(jobs[letter.job], letter.text)

    picks = [jobs[job_id] for job_id in sorted(eval_set.picks)]
    report.letters = await _gather(one_letter, picks)
    calibration_grades = await _gather(graded, calibration)
    pairs = list(zip(calibration, calibration_grades, strict=True))
    good = {letter.job: grade for letter, grade in pairs if letter.defect is None}
    report.calibration = [
        CalibrationResult(letter, grade, good[letter.job])
        for letter, grade in pairs
        if letter.defect is not None
    ]

    if cache.misses:
        # A replay miss inside write_checked's fact check would only mark a
        # letter "unchecked" and quietly lower the score: an error instead
        raise EvalError(f"not in the replay cache: {cache.misses}. Re-record with --record.")
    if mode is Mode.RECORD:
        cache.save()
    return report


async def _gather[T, R](run: Callable[[T], Awaitable[R]], items: list[T]) -> list[R]:
    """In parallel (CONCURRENT at a time), results in the items' order."""
    return list(await asyncio.gather(*(run(item) for item in items)))


def print_report(report: LetterReport) -> None:
    print(f"Set {report.set_name!r}: {len(report.letters)} letters")
    for r in report.letters:
        g = r.grade
        flags = [f"{r.words} words"]
        if r.unsupported:
            flags.append("check failed" if r.unsupported < 0 else f"{r.unsupported} flagged")
        if r.redrafted:
            flags.append("redrafted")
        if r.stock:
            flags.append(f"stock: {', '.join(r.stock)}")
        print(
            f"  {r.job:40} G{g.grounded.score} S{g.specific.score} T{g.tone.score} "
            f"F{g.form.score}  {'; '.join(flags)}"
        )
        _print_reasons(g)
        for claim in r.flagged:
            print(f"      fact check: {claim}")
    print("\nJudge calibration (each planted defect must score below its good twin):")
    goods = {c.letter.job: c.good for c in report.calibration}
    for job, good in goods.items():
        g = good
        print(f"  good letter for {job}: G{g.grounded.score} S{g.specific.score} "
              f"T{g.tone.score} F{g.form.score}")  # fmt: skip
        _print_reasons(good)
    for c in report.calibration:
        assert c.letter.defect is not None
        mark = "✓" if c.caught else "✗ MISSED"
        defect = c.letter.defect
        print(
            f"  {mark} {c.letter.name:22} {defect.value}: {c.grade.of(defect)} "
            f"vs good {c.good.of(defect)}  ({getattr(c.grade, defect.value).reason})"
        )
    print("\nScores:")
    for metric, score in report.scores().items():
        print(f"  {metric:32} {score:.2f}")
    print(f"LLM cost: ${report.cost_usd:.4f} (replayed calls cost nothing; this is the live price)")


def _print_reasons(grade: LetterGrade) -> None:
    """Why a criterion lost points (a 5 needs no explanation)."""
    for criterion in Criterion:
        score = getattr(grade, criterion.value)
        if score.score < 5:
            print(f"      {criterion.value}: {score.reason}")


def write_baseline(report: LetterReport, path: Path = BASELINE) -> None:
    baseline = json.loads(path.read_text()) if path.exists() else {}
    baseline[report.set_name] = report.scores()
    path.write_text(json.dumps(baseline, indent=2, sort_keys=True) + "\n")


def compare_with_baseline(report: LetterReport, path: Path = BASELINE) -> list[Comparison]:
    baselines = json.loads(path.read_text()) if path.exists() else {}
    if report.set_name not in baselines:
        raise EvalError(f"no baseline for {report.set_name!r} in {path}: run --write-baseline")
    saved = baselines[report.set_name]
    return [
        Comparison(metric, score, saved.get(metric)) for metric, score in report.scores().items()
    ]


def job_summary(report: LetterReport, comparisons: list[Comparison]) -> str:
    """Markdown for the GitHub Actions run page ($GITHUB_STEP_SUMMARY)."""
    lines = [f"### Letter eval: {report.set_name}", "", "| Metric | Score | Baseline | |",
             "|---|---|---|---|"]  # fmt: skip
    for item in comparisons:
        baseline = "–" if item.baseline is None else f"{item.baseline:.2f}"
        lines.append(
            f"| {item.metric} | {item.score:.2f} | {baseline} | {'✅' if item.passed else '❌'} |"
        )
    return "\n".join(lines) + "\n"


def main(folder: Path, mode: Mode, save_baseline: bool, check: bool) -> int:
    try:
        report = asyncio.run(run_eval(folder, mode))
        comparisons = compare_with_baseline(report) if check else []
    except (EvalError, EvalSetError, LlmError) as error:
        print(f"eval failed: {type(error).__name__}: {error}")
        return 1
    print_report(report)
    if save_baseline:
        write_baseline(report)
        print(f"\nSaved to {BASELINE}")
    if check:
        print_comparison(comparisons)
        if summary := os.environ.get("GITHUB_STEP_SUMMARY"):
            with open(summary, "a") as file:
                file.write(job_summary(report, comparisons))
        if not all(item.passed for item in comparisons):
            return 1
    return 0


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Letter eval: an LLM judge, calibrated.")
    parser.add_argument("folder", nargs="?", type=Path, default=SYNTHETIC)
    parser.add_argument("--record", action="store_true", help="call the real models")
    parser.add_argument("--write-baseline", action="store_true", help="save to baseline.json")
    parser.add_argument("--check", action="store_true", help="exit 1 if below baseline.json")
    options = parser.parse_args()
    if options.check and options.write_baseline:
        parser.error("--check and --write-baseline together would always pass")
    mode = Mode.RECORD if options.record else Mode.REPLAY
    sys.exit(main(options.folder, mode, options.write_baseline, options.check))
