import os

import psycopg
import pytest
from api.config import Settings

from evals.matching import SYNTHETIC, precision_at_k, run_eval
from evals.replay import Mode


def test_precision_counts_picks_in_the_first_k() -> None:
    assert precision_at_k(["a", "x", "b"], {"a", "b"}, k=2) == 0.5
    assert precision_at_k(["a", "b", "c"], {"c"}, k=2) == 0.0


def test_precision_divides_by_k_even_with_fewer_results() -> None:
    assert precision_at_k(["a"], {"a"}, k=10) == 0.1


def _database_reachable() -> bool:
    try:
        url = Settings().database_url.get_secret_value()
    except Exception:  # no database_url configured
        return False
    dsn = url.replace("postgresql+psycopg://", "postgresql://", 1)
    try:
        psycopg.connect(dsn, connect_timeout=3).close()
    except psycopg.OperationalError:
        return False
    return True


@pytest.mark.skipif(
    not os.environ.get("CI") and not _database_reachable(),
    reason="no database: docker compose up -d",
)
async def test_synthetic_set_replays_from_the_committed_cache() -> None:
    """The cache matches the set, prompts and models: no miss, both runs scored.
    (Fails after changing a prompt, an ad or the CV until the cache is re-recorded.)"""
    report = await run_eval(SYNTHETIC, Mode.REPLAY)
    assert [run.name for run in report.runs] == ["search", "reranked"]
    assert all(len(run.ranked) == 10 for run in report.runs)
