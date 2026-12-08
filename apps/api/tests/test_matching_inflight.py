import asyncio
import json
from decimal import Decimal

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from api.matching.inflight import InFlight
from api.matching.verdict import fit_verdict_once
from api.models import Job
from tests.test_matching_verdict import client, setup, verdict


class Slow:
    """A computation that runs until the test lets it finish."""

    def __init__(self) -> None:
        self.calls = 0
        self.release = asyncio.Event()
        self.cancelled = False

    async def __call__(self) -> str:
        self.calls += 1
        try:
            await self.release.wait()
        except asyncio.CancelledError:
            self.cancelled = True
            raise
        return "result"


async def test_two_callers_share_one_call() -> None:
    running: InFlight[str, str] = InFlight()
    slow = Slow()
    first = asyncio.create_task(running.run("job", slow))
    second = asyncio.create_task(running.run("job", slow))
    await asyncio.sleep(0)
    slow.release.set()

    assert await first == ("result", False)  # started it
    assert await second == ("result", True)  # joined it
    assert slow.calls == 1
    assert len(running) == 0  # forgotten once done


async def test_different_keys_run_separately() -> None:
    running: InFlight[str, str] = InFlight()
    slow = Slow()
    slow.release.set()
    await asyncio.gather(running.run("a", slow), running.run("b", slow))
    assert slow.calls == 2


async def test_one_caller_leaving_keeps_the_call_for_the_other() -> None:
    running: InFlight[str, str] = InFlight()
    slow = Slow()
    leaving = asyncio.create_task(running.run("job", slow))
    staying = asyncio.create_task(running.run("job", slow))
    await asyncio.sleep(0)

    leaving.cancel()
    await asyncio.sleep(0)
    slow.release.set()

    assert await staying == ("result", True)
    assert not slow.cancelled
    with pytest.raises(asyncio.CancelledError):
        await leaving


async def test_the_last_caller_leaving_cancels_the_call() -> None:
    running: InFlight[str, str] = InFlight()
    slow = Slow()
    only = asyncio.create_task(running.run("job", slow))
    await asyncio.sleep(0)

    only.cancel()
    with pytest.raises(asyncio.CancelledError):
        await only
    await asyncio.sleep(0)

    assert slow.cancelled  # nobody waits for it: stop paying
    assert len(running) == 0


async def test_an_error_reaches_every_caller() -> None:
    running: InFlight[str, str] = InFlight()

    async def failing() -> str:
        await asyncio.sleep(0)
        raise RuntimeError("503")

    results = await asyncio.gather(
        running.run("job", failing), running.run("job", failing), return_exceptions=True
    )
    assert [type(r) for r in results] == [RuntimeError, RuntimeError]


async def test_same_verdict_asked_twice_at_once_is_one_llm_call(session: AsyncSession) -> None:
    profile, provider = await setup(session, {"Android Engineer": json.dumps(verdict())})
    job = (await session.scalars(select(Job).where(Job.title == "Android Engineer"))).one()
    llm = client(provider)
    calls = len(provider.prompts)

    feed, page = await asyncio.gather(
        fit_verdict_once(llm, profile, job), fit_verdict_once(llm, profile, job)
    )

    assert len(provider.prompts) == calls + 1
    assert feed.verdict == page.verdict
    assert feed.cost_usd > 0 and page.cost_usd == Decimal(0)  # spent once, reported once
