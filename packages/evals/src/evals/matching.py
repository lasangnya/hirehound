"""Matching eval: precision at 10 on a labelled set.

    uv run python -m evals.matching                       synthetic set, replayed (no key, $0)
    uv run python -m evals.matching --record              call the real models, update the cache
    uv run python -m evals.matching ../../data/evals/real --record
    uv run python -m evals.matching --write-baseline      save the scores to baseline.json
    uv run python -m evals.matching --check               exit 1 below the baseline (CI)

Runs the app's own code on a fresh database (`<db>_eval`): the set's ads go in
through upsert_job and index_job, then search_jobs ranks them for the set's CV
with the set's hard filters, twice: search only, and with the LLM reranker.

Precision at 10 = picks in the top 10 / 10. Why this metric: the feed shows
10 jobs, and every non-pick there costs the user reading time and a verdict.
A set with fewer than 10 picks can't reach 1.0; compare a set's scores with
each other (and the baseline), not across sets.
"""

import argparse
import asyncio
import json
import os
import sys
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from decimal import Decimal
from pathlib import Path

import api
import psycopg
from alembic import command
from alembic.config import Config
from api.config import Settings, get_settings
from api.db import get_sessionmaker
from api.llm import LlmClient, LlmError
from api.llm.call_log import CallLog, CallRecord, DbCallLog
from api.llm.client import build_providers
from api.llm.providers.base import Provider
from api.llm.routing import ProviderName, parse_model
from api.matching.filters import FilterPrefs
from api.matching.indexing import index_job
from api.matching.search import Filters, search_jobs
from api.models import Job
from api.sources.store import upsert_job
from psycopg import sql
from sqlalchemy import URL, make_url, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from evals.dataset import EvalSet, load_set
from evals.replay import CacheFile, Mode, Models, ReplayCache, ReplayProvider

K = 10
EVALS_DIR = Path(__file__).resolve().parents[2]  # packages/evals
SYNTHETIC = EVALS_DIR / "sets" / "synthetic"
BASELINE = EVALS_DIR / "baseline.json"
API_DIR = Path(api.__file__).resolve().parents[2]  # apps/api: alembic.ini, migrations
CACHE_FILE = "replay.json"  # in the set's folder: committed for synthetic, gitignored for real


class EvalError(Exception):
    pass


@dataclass
class RunScore:
    name: str  # "search" or "reranked"
    precision: float
    ranked: list[str]  # eval job ids, best first


@dataclass
class EvalReport:
    eval_set: EvalSet
    runs: list[RunScore] = field(default_factory=list)
    hidden: list[str] = field(default_factory=list)  # hidden by the hard filters
    cost_usd: Decimal = Decimal(0)  # what the calls cost (or would have, when replayed)

    def score(self, name: str) -> float:
        return next(run.precision for run in self.runs if run.name == name)


def precision_at_k(ranked: list[str], picks: set[str], k: int = K) -> float:
    """Picks among the first k, divided by k (not by len(ranked): returning
    fewer results doesn't make a ranking more precise)."""
    return sum(job in picks for job in ranked[:k]) / k


class NullCallLog:
    """Replayed calls cost nothing and aren't logged."""

    async def record(self, record: CallRecord) -> None:
        return None

    async def spent_this_month(self) -> Decimal:
        return Decimal(0)


def settings_models(settings: Settings) -> Models:
    return Models(
        small=settings.llm_small_model,
        strong=settings.llm_strong_model,
        fallback=settings.llm_fallback_model,
        embedding=settings.llm_embedding_model,
    )


def build_llm(cache: ReplayCache, mode: Mode, settings: Settings) -> LlmClient:
    models = cache.data.models
    providers: dict[ProviderName, Provider]
    call_log: CallLog
    if mode is Mode.RECORD:
        # Real calls: logged with their cost in the app's llm_calls, like any other
        real = build_providers(settings)
        providers = {name: ReplayProvider(cache, mode, inner) for name, inner in real.items()}
        call_log = DbCallLog(get_sessionmaker(), store_payloads=False)
    else:
        names = {parse_model(m).provider for m in models.model_dump().values() if m}
        providers = {name: ReplayProvider(cache, mode) for name in names}
        call_log = NullCallLog()
    return LlmClient(
        providers,
        call_log,
        small_model=models.small,
        strong_model=models.strong,
        fallback_model=models.fallback,
        embedding_model=models.embedding,
        monthly_budget_usd=settings.llm_monthly_budget_usd,
        max_retries=settings.llm_max_retries if mode is Mode.RECORD else 0,
        timeout_s=settings.llm_timeout_s,
        max_output_tokens=settings.llm_max_output_tokens,
    )


def open_cache(
    folder: Path, mode: Mode, settings: Settings, file_name: str = CACHE_FILE
) -> ReplayCache:
    path = folder / file_name
    if mode is Mode.REPLAY:
        if not path.exists():
            raise EvalError(f"no {path}: record it first (--record, needs an API key)")
        return ReplayCache.load(path)
    models = settings_models(settings)
    if path.exists():
        cache = ReplayCache.load(path)
        if cache.data.models == models:
            return cache  # reuse what's still valid; only new requests are paid for
    return ReplayCache(path, CacheFile(models=models))


@asynccontextmanager
async def eval_database(settings: Settings) -> AsyncIterator[async_sessionmaker[AsyncSession]]:
    """A fresh `<db>_eval` database, migrated to head (like the tests' `_test` one)."""
    url = make_url(settings.database_url.get_secret_value())
    url = url.set(database=f"{url.database}_eval")
    await asyncio.to_thread(_recreate_and_migrate, url)
    engine = create_async_engine(url)
    try:
        yield async_sessionmaker(engine, expire_on_commit=False)
    finally:
        await engine.dispose()


def _recreate_and_migrate(url: URL) -> None:
    admin_dsn = url.set(drivername="postgresql", database="postgres")
    name = sql.Identifier(str(url.database))
    with psycopg.connect(
        admin_dsn.render_as_string(hide_password=False), autocommit=True, connect_timeout=5
    ) as admin:
        admin.execute(sql.SQL("DROP DATABASE IF EXISTS {} WITH (FORCE)").format(name))
        admin.execute(sql.SQL("CREATE DATABASE {}").format(name))
    config = Config(API_DIR / "alembic.ini")
    config.set_main_option("script_location", str(API_DIR / "migrations"))
    config.set_main_option(
        "sqlalchemy.url", url.render_as_string(hide_password=False).replace("%", "%%")
    )
    config.attributes["configure_logger"] = False
    command.upgrade(config, "head")


async def run_eval(folder: Path, mode: Mode) -> EvalReport:
    settings = get_settings()
    eval_set = load_set(folder)
    cache = open_cache(folder, mode, settings)
    llm = build_llm(cache, mode, settings)
    report = EvalReport(eval_set)
    filters = eval_set.info.filters
    search_filters = Filters(
        FilterPrefs(tuple(filters.locations), filters.remote_ok, filters.years_tolerance),
        german_level=filters.german_level,
    )

    async with eval_database(settings) as sessionmaker, sessionmaker() as session:
        for job in eval_set.jobs:
            await upsert_job(session, job.to_job_in())
        # Same order every run, so the database (and its index) is built the same way
        for stored in await session.scalars(select(Job).order_by(Job.source_id)):
            _, _, cost = await index_job(session, llm, stored)
            report.cost_usd += cost
        await session.commit()
        eval_ids = {
            job_id: source_id.removeprefix("eval:")
            for job_id, source_id in await session.execute(select(Job.id, Job.source_id))
        }

        for name, use_reranker in (("search", False), ("reranked", True)):
            result = await search_jobs(
                session, llm, eval_set.cv, limit=K, use_reranker=use_reranker,
                filters=search_filters,
            )  # fmt: skip
            # search_jobs keeps the search order if the reranker fails: here that
            # would quietly lower the score, so it's an error instead
            if cache.misses or (use_reranker and not result.reranked):
                raise EvalError(
                    "the reranker failed"
                    + (f": not in the replay cache: {cache.misses}" if cache.misses else "")
                    + ". Re-record with --record."
                )
            ranked = [eval_ids[match.job_id] for match in result.matches]
            report.runs.append(RunScore(name, precision_at_k(ranked, eval_set.picks), ranked))
            report.cost_usd += result.cost_usd
            if name == "search":
                report.hidden = sorted(eval_ids[job.job_id] for job in result.filtered)

    if mode is Mode.RECORD:
        cache.save()
    return report


def print_report(report: EvalReport) -> None:
    eval_set = report.eval_set
    print(f"Set {eval_set.info.name!r}: {len(eval_set.jobs)} jobs, {len(eval_set.picks)} picks")
    for run in report.runs:
        print(f"\n{run.name}: precision@{K} = {run.precision:.2f}")
        for rank, job in enumerate(run.ranked, start=1):
            label = eval_set.labels[job]
            mark = "✓" if label.label.is_pick else "✗"
            print(f"  {rank:2d}. {mark} {job:40} {label.label.value:9} {label.note[:50]}")
        missed = sorted(eval_set.picks - set(run.ranked[:K]) - set(report.hidden))
        if missed:
            print(f"  picks not in the top {K}: {', '.join(missed)}")
    hidden_picks = sorted(set(report.hidden) & eval_set.picks)
    print(f"\nHidden by hard filters: {len(report.hidden)}" + (
        f" (picks among them: {', '.join(hidden_picks)})" if hidden_picks else ""
    ))  # fmt: skip
    print(f"LLM cost: ${report.cost_usd:.4f} (replayed calls cost nothing; this is the live price)")


def write_baseline(report: EvalReport, path: Path = BASELINE) -> None:
    baseline = json.loads(path.read_text()) if path.exists() else {}
    baseline[report.eval_set.info.name] = {
        f"{run.name}_precision_at_{K}": round(run.precision, 4) for run in report.runs
    }
    path.write_text(json.dumps(baseline, indent=2, sort_keys=True) + "\n")


@dataclass(frozen=True)
class Comparison:
    metric: str
    score: float
    baseline: float | None  # None: no baseline for this metric yet

    @property
    def passed(self) -> bool:
        # Replay is deterministic, so no tolerance: any drop is a real change.
        # round(): 0.1 * 9 isn't exactly 0.9 in floating point.
        return self.baseline is None or round(self.score, 4) >= self.baseline


def compare_with_baseline(report: EvalReport, path: Path = BASELINE) -> list[Comparison]:
    """One comparison per run. A set with no baseline at all is an error (a
    typo in the set name would otherwise pass every check)."""
    baselines = json.loads(path.read_text()) if path.exists() else {}
    name = report.eval_set.info.name
    if name not in baselines:
        raise EvalError(f"no baseline for set {name!r} in {path}: run with --write-baseline")
    return [
        Comparison(metric, run.precision, baselines[name].get(metric))
        for run in report.runs
        for metric in [f"{run.name}_precision_at_{K}"]
    ]


def print_comparison(comparisons: list[Comparison]) -> None:
    print("\nAgainst the baseline:")
    for item in comparisons:
        baseline = "none" if item.baseline is None else f"{item.baseline:.2f}"
        if not item.passed:
            verdict = "FAIL: below the baseline"
        elif item.baseline is not None and round(item.score, 4) > item.baseline:
            verdict = "better: raise the baseline (--write-baseline) to keep the gain"
        else:
            verdict = "ok"
        print(f"  {item.metric:28} {item.score:.2f} (baseline {baseline})  {verdict}")


def job_summary(report: EvalReport, comparisons: list[Comparison]) -> str:
    """Markdown for the GitHub Actions run page ($GITHUB_STEP_SUMMARY)."""
    lines = [
        f"### Matching eval: {report.eval_set.info.name} set",
        "",
        "| Metric | Score | Baseline | |",
        "|---|---|---|---|",
    ]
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
    except (EvalError, LlmError) as error:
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
    parser = argparse.ArgumentParser(description="Matching eval: precision at 10.")
    parser.add_argument("folder", nargs="?", type=Path, default=SYNTHETIC)
    parser.add_argument("--record", action="store_true", help="call the real models")
    parser.add_argument("--write-baseline", action="store_true", help="save to baseline.json")
    parser.add_argument("--check", action="store_true", help="exit 1 if below baseline.json")
    options = parser.parse_args()
    if options.check and options.write_baseline:
        parser.error("--check and --write-baseline together would always pass")
    mode = Mode.RECORD if options.record else Mode.REPLAY
    sys.exit(main(options.folder, mode, options.write_baseline, options.check))
