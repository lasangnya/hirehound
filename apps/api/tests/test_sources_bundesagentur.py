"""Bundesagentur client and mapping against a fake API: no network."""

from datetime import UTC, datetime
from typing import Any
from urllib.parse import parse_qs

import httpx2
import pytest

from api.models import JobSource, RemoteType
from api.sources.bundesagentur import (
    PAGE_SIZE,
    BundesagenturClient,
    BundesagenturError,
    _Details,
    to_job,
)
from tests.ba_samples import GERMAN_TEXT, ad, client_for, details, fake_api, search_page


async def collect(
    client: BundesagenturClient,
    location: str | None = None,
    radius_km: int = 50,
    limit: int = 500,
) -> list[str]:
    ads = client.search("AI Engineer", location=location, radius_km=radius_km, days=1, limit=limit)
    return [a.referenznummer async for a in ads]


async def test_search_sends_the_query_and_the_public_key() -> None:
    seen: list[httpx2.Request] = []
    client, _ = client_for(fake_api([search_page([ad("A-1")])], {}, seen))

    assert await collect(client) == ["A-1"]

    request = seen[0]
    assert request.url.path == "/jobboerse/jobsuche-service/pc/v6/jobs"
    assert request.headers["X-API-Key"] == "jobboerse-jobsuche"
    params = parse_qs(request.url.query.decode())
    assert params["was"] == ["AI Engineer"]
    assert params["veroeffentlichtseit"] == ["1"]
    assert "wo" not in params  # no location: all of Germany


async def test_search_with_a_location_adds_the_radius() -> None:
    seen: list[httpx2.Request] = []
    client, _ = client_for(fake_api([search_page([])], {}, seen))

    await collect(client, location="Berlin", radius_km=25)

    params = parse_qs(seen[0].url.query.decode())
    assert (params["wo"], params["umkreis"]) == (["Berlin"], ["25"])


async def test_search_follows_pages_until_the_last_one() -> None:
    first = [ad(f"A-{i}") for i in range(PAGE_SIZE)]  # a full page: there may be more
    pages = [search_page(first, total=PAGE_SIZE + 2), search_page([ad("B-1"), ad("B-2")])]
    client, _ = client_for(fake_api(pages, {}))

    refnrs = await collect(client)

    assert len(refnrs) == PAGE_SIZE + 2
    assert refnrs[-1] == "B-2"


async def test_search_stops_at_the_limit() -> None:
    pages = [search_page([ad(f"A-{i}") for i in range(PAGE_SIZE)], total=500)]
    client, _ = client_for(fake_api(pages, {}))

    assert len(await collect(client, limit=3)) == 3


async def test_details_are_fetched_by_base64_reference_number() -> None:
    seen: list[httpx2.Request] = []
    client, _ = client_for(fake_api([], {"10001-123-S": details("10001-123-S")}, seen))

    result = await client.details("10001-123-S")

    assert result.stellenangebotsBeschreibung is not None
    assert seen[0].url.path.endswith("/pc/v4/jobdetails/MTAwMDEtMTIzLVM=")


async def test_server_errors_are_retried_with_backoff() -> None:
    answers = iter([503, 503, 200])

    def handler(request: httpx2.Request) -> httpx2.Response:
        status = next(answers)
        return httpx2.Response(status, json=details("A-1") if status == 200 else {})

    client, sleeps = client_for(handler)

    assert (await client.details("A-1")).referenznummer == "A-1"
    assert sleeps[1:] == [1.0, 2.0]  # first entry is the polite pause


async def test_client_errors_are_not_retried() -> None:
    calls: list[httpx2.Request] = []
    client, _ = client_for(fake_api([], {"A-1": 403}, calls))

    with pytest.raises(BundesagenturError, match="HTTP 403"):
        await client.details("A-1")
    assert len(calls) == 1


async def test_network_errors_give_up_after_the_retries() -> None:
    def handler(request: httpx2.Request) -> httpx2.Response:
        raise httpx2.ConnectError("no route")

    client, _ = client_for(handler, max_retries=1)

    with pytest.raises(BundesagenturError, match="after 2 attempts"):
        await client.details("A-1")


def test_maps_an_ad_to_the_common_schema() -> None:
    raw = details(
        "A-1",
        stellenlokationen=[
            {"adresse": {"ort": "Berlin"}},
            {"adresse": {"ort": "München"}},
            {"adresse": {"ort": "Berlin"}},
        ],
        verguetungsangabe="JAHRESGEHALT",
        gehaltsspanneVon=55000.0,
        gehaltsspanneBis=75000.0,
    )

    job = to_job(_Details.model_validate(raw))

    assert job.source is JobSource.BUNDESAGENTUR
    assert job.source_id == "A-1"
    assert str(job.url) == "https://www.arbeitsagentur.de/jobsuche/jobdetail/A-1"
    assert job.company == "Example AI GmbH"
    assert job.location == "Berlin; München"  # unique, in order
    assert job.remote is RemoteType.HYBRID
    assert job.language == "en"
    assert (job.salary_min, job.salary_max, job.salary_currency) == (55000, 75000, "EUR")
    assert job.posted_at == datetime(2026, 12, 7, tzinfo=UTC)
    assert job.description.startswith("# Your Tasks")
    assert job.raw["referenznummer"] == "A-1"


@pytest.mark.parametrize(
    ("fields", "expected"),
    [
        ({"homeofficemoeglich": True, "homeofficeprozent": 100}, RemoteType.REMOTE),
        ({"homeofficemoeglich": True, "homeofficeprozent": 40}, RemoteType.HYBRID),
        ({"homeofficemoeglich": False}, RemoteType.ON_SITE),
        ({"homeofficemoeglich": None}, RemoteType.UNKNOWN),
    ],
)
def test_remote_from_home_office_fields(fields: dict[str, Any], expected: RemoteType) -> None:
    assert to_job(_Details.model_validate(details("A-1", **fields))).remote is expected


def test_salary_only_when_yearly() -> None:
    raw = details("A-1", verguetungsangabe="MONATSGEHALT", gehaltsspanneVon=4000.0)
    job = to_job(_Details.model_validate(raw))

    assert (job.salary_min, job.salary_currency) == (None, None)


def test_german_ad_is_marked_german() -> None:
    assert to_job(_Details.model_validate(details("A-1", text=GERMAN_TEXT))).language == "de"


def test_ad_without_text_cannot_be_mapped() -> None:
    with pytest.raises(ValueError, match="no ad text"):
        to_job(_Details.model_validate(details("A-1", text=None)))
