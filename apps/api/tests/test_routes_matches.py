"""GET /matches over HTTP (in-process, same event loop as the test database):
auth, the streamed events and their order."""

import json
from collections.abc import AsyncIterator, Iterator
from decimal import Decimal
from typing import Any

import httpx2
import pytest
from pydantic import SecretStr
from sqlalchemy.ext.asyncio import AsyncSession

from api.config import Settings, get_settings
from api.db import get_session
from api.llm import BudgetExceededError, LlmClient, TransientLlmError
from api.main import app
from api.routes.matches import get_llm
from tests.test_llm_client import MemoryCallLog
from tests.test_matching_verdict import VerdictProvider, client, setup, verdict

TOKEN = "test-token"
AUTH = {"Authorization": f"Bearer {TOKEN}"}


def make_settings(api_token: str | None = TOKEN) -> Settings:
    """Not named test_*: pytest would collect it. Overrides take no parameters
    (FastAPI reads a dependency's signature), so they wrap this in a lambda."""
    return Settings(
        env="test",
        database_url=SecretStr("postgresql+psycopg://u:p@localhost/test"),
        api_token=SecretStr(api_token) if api_token else None,
    )


@pytest.fixture
def overrides(session: AsyncSession) -> Iterator[dict[Any, Any]]:
    async def test_session() -> AsyncIterator[AsyncSession]:
        yield session

    app.dependency_overrides[get_session] = test_session
    app.dependency_overrides[get_settings] = lambda: make_settings()
    yield app.dependency_overrides
    app.dependency_overrides.clear()


async def get(path: str, headers: dict[str, str] | None = None) -> httpx2.Response:
    transport = httpx2.ASGITransport(app=app)
    async with httpx2.AsyncClient(transport=transport, base_url="http://test") as http:
        return await http.get(path, headers=headers)


def events(body: str) -> list[tuple[str, Any]]:
    """(event, data) pairs from an SSE body; keep-alive comments are skipped."""
    parsed = []
    for block in body.strip().split("\n\n"):
        fields = dict(
            line.split(": ", 1) for line in block.splitlines() if not line.startswith(":")
        )
        if fields:
            parsed.append((fields["event"], json.loads(fields["data"])))
    return parsed


def use_llm(overrides: dict[Any, Any], llm: LlmClient) -> None:
    overrides[get_llm] = lambda: llm


async def test_matches_streams_jobs_then_verdicts(
    session: AsyncSession, overrides: dict[Any, Any]
) -> None:
    replies: dict[str, str | Exception] = {
        "Android Engineer": json.dumps(verdict()),
        "Kotlin Backend Dev": json.dumps(verdict(score=55, matched=[], missing=[])),
    }
    _, provider = await setup(session, replies)
    use_llm(overrides, client(provider))

    response = await get("/matches?top=5&rerank=false", AUTH)

    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/event-stream")
    stream = events(response.text)
    names = [name for name, _ in stream]
    assert names == ["job", "job", "filtered", "verdict", "verdict", "done"]
    first_job = stream[0][1]
    assert first_job["rank"] == 1 and first_job["verdict"] is None  # arrives later
    assert first_job["evidence"]
    verdicts = {
        data["job_id"]: data["verdict"]["score"] for name, data in stream if name == "verdict"
    }
    assert sorted(verdicts.values()) == [55, 82]
    done = stream[-1][1]
    assert (done["jobs"], done["verdicts_computed"], done["verdicts_failed"]) == (2, 2, 0)


async def test_cached_verdicts_come_with_the_jobs(
    session: AsyncSession, overrides: dict[Any, Any]
) -> None:
    replies: dict[str, str | Exception] = {
        "Android Engineer": json.dumps(verdict()),
        "Kotlin Backend Dev": json.dumps(verdict(score=55)),
    }
    _, provider = await setup(session, replies)
    use_llm(overrides, client(provider))
    await get("/matches?rerank=false", AUTH)

    stream = events((await get("/matches?rerank=false", AUTH)).text)

    assert [name for name, _ in stream] == ["job", "job", "filtered", "done"]
    assert all(data["verdict"]["cached"] for name, data in stream if name == "job")


async def test_a_failed_verdict_is_its_own_event(
    session: AsyncSession, overrides: dict[Any, Any]
) -> None:
    replies: dict[str, str | Exception] = {
        "Android Engineer": json.dumps(verdict()),
        "Kotlin Backend Dev": TransientLlmError("503"),
    }
    _, provider = await setup(session, replies)
    use_llm(overrides, client(provider))

    stream = events((await get("/matches?rerank=false", AUTH)).text)

    assert sorted(name for name, _ in stream if name.startswith("verdict")) == [
        "verdict",
        "verdict_failed",
    ]
    assert stream[-1][1]["verdicts_failed"] == 1


async def test_budget_used_up_ends_with_an_error_event(
    session: AsyncSession, overrides: dict[Any, Any]
) -> None:
    _, provider = await setup(session, {})
    broke = LlmClient(
        {"openai": provider},
        MemoryCallLog(),
        small_model="gpt-6-luna",
        strong_model="gpt-6.2-sol",
        fallback_model=None,
        monthly_budget_usd=Decimal(0),  # this month's budget is used up
        embedding_model="text-embedding-3-small",
    )
    use_llm(overrides, broke)

    stream = events((await get("/matches", AUTH)).text)

    assert stream == [("error", {"message": stream[0][1]["message"]})]
    assert BudgetExceededError.__name__ in stream[0][1]["message"]


async def test_no_cv_is_a_409_before_streaming(overrides: dict[Any, Any]) -> None:
    use_llm(overrides, client(VerdictProvider({})))

    response = await get("/matches", AUTH)

    assert response.status_code == 409
    assert "import" in response.json()["detail"]


@pytest.mark.parametrize(
    ("headers", "status"),
    [(None, 401), ({"Authorization": "Bearer wrong"}, 401), ({"Authorization": "Basic x"}, 401)],
)
async def test_token_is_required(
    overrides: dict[Any, Any], headers: dict[str, str] | None, status: int
) -> None:
    assert (await get("/matches", headers)).status_code == status


async def test_no_token_configured_refuses_to_run(overrides: dict[Any, Any]) -> None:
    overrides[get_settings] = lambda: make_settings(api_token=None)

    response = await get("/matches", AUTH)

    assert response.status_code == 503
    assert "HIREHOUND_API_TOKEN" in response.json()["detail"]


async def test_health_needs_no_token(overrides: dict[Any, Any]) -> None:
    assert (await get("/health")).status_code == 200
