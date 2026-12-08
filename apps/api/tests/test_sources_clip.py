from typing import Any

import httpx2
import pytest
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from api.main import app
from api.models import Job, JobChunk, JobSource
from api.sources.clip import ClipIn, clip_identity, clip_to_job
from tests.test_matching_verdict import VerdictProvider, client
from tests.test_routes_matches import AUTH, overrides, use_llm

__all__ = ["overrides"]  # a fixture: imported so pytest finds it here

TEXT = (
    "About the role\nWe build a job copilot.\n\nYour profile\n"
    "- 3+ years with Python and TypeScript\n- Experience with Postgres and pgvector\n"
)


@pytest.mark.parametrize(
    "url",
    [
        "https://www.linkedin.com/jobs/view/4012345678/",
        "https://de.linkedin.com/jobs/view/ai-engineer-at-acme-4012345678?trk=public_jobs",
        "https://www.linkedin.com/jobs/search/?currentJobId=4012345678&keywords=ai",
        "https://www.linkedin.com/jobs/collections/recommended/?currentJobId=4012345678",
    ],
)
def test_one_linkedin_job_has_one_identity(url: str) -> None:
    assert clip_identity(url) == (
        "linkedin:4012345678",
        "https://www.linkedin.com/jobs/view/4012345678/",
    )


def test_other_pages_drop_tracking_and_fragment() -> None:
    plain = clip_identity("https://jobs.example.com/ai-engineer?id=7")
    tracked = clip_identity("https://Jobs.example.com/ai-engineer?id=7&utm_source=x&gh_src=y#apply")
    assert plain == tracked
    assert plain[1] == "https://jobs.example.com/ai-engineer?id=7"
    assert clip_identity("https://jobs.example.com/ai-engineer?id=8") != plain


def test_clip_becomes_a_job() -> None:
    clip = ClipIn(
        url="https://jobs.example.com/ai-engineer",
        title=" AI Engineer ",
        company="ACME",
        text=TEXT,
    )
    job = clip_to_job(clip)
    assert (job.source, job.title, job.location, job.language) == (
        JobSource.CLIP,
        "AI Engineer",
        "",
        "en",
    )


async def post(
    path: str, body: dict[str, Any], headers: dict[str, str] | None = None
) -> httpx2.Response:
    transport = httpx2.ASGITransport(app=app)
    async with httpx2.AsyncClient(transport=transport, base_url="http://test") as http:
        return await http.post(path, json=body, headers=headers)


BODY = {
    "url": "https://www.linkedin.com/jobs/view/4012345678/?trk=x",
    "title": "AI Engineer",
    "company": "ACME",
    "location": "Berlin",
    "text": TEXT,
}


async def test_clip_saves_and_indexes_the_job(
    session: AsyncSession, overrides: dict[Any, Any]
) -> None:
    use_llm(overrides, client(VerdictProvider({})))

    response = await post("/clip", BODY, AUTH)

    assert response.status_code == 201
    body = response.json()
    assert body["created"] and body["indexed"]
    job = await session.get_one(Job, body["job_id"])
    assert (job.source, job.source_id) == (JobSource.CLIP, "linkedin:4012345678")
    chunks = await session.scalar(select(func.count()).where(JobChunk.job_id == job.id))
    assert chunks and chunks > 1  # overview + sections


async def test_clipping_again_updates_the_same_job(
    session: AsyncSession, overrides: dict[Any, Any]
) -> None:
    use_llm(overrides, client(VerdictProvider({})))
    first = (await post("/clip", BODY, AUTH)).json()

    again = await post("/clip", BODY | {"url": BODY["url"] + "&refId=abc", "title": "AI Eng"}, AUTH)

    assert again.status_code == 200
    assert again.json()["job_id"] == first["job_id"] and not again.json()["created"]
    jobs = await session.scalar(select(func.count()).select_from(Job))
    assert jobs == 1


async def test_too_little_text_is_refused(overrides: dict[Any, Any]) -> None:
    use_llm(overrides, client(VerdictProvider({})))  # CI has no API key: never the real one
    response = await post("/clip", BODY | {"text": "Apply now"}, AUTH)
    assert response.status_code == 422


async def test_clip_needs_the_token(overrides: dict[Any, Any]) -> None:
    assert (await post("/clip", BODY)).status_code == 401


def test_parameters_that_may_be_the_id_are_kept() -> None:
    _, url = clip_identity("https://jobs.example.com/apply?reference=JOB123&source=careers")
    assert url == "https://jobs.example.com/apply?reference=JOB123&source=careers"
