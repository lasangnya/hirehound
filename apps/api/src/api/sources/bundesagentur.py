"""Bundesagentur fuer Arbeit job search (Germany's public job board).

There's no official public API; this uses the endpoints its own job search
uses, as documented by the community (https://github.com/bundesAPI/jobsuche-api),
with the published client id. Checked 2026-12-08:

    GET /pc/v6/jobs?was=...&wo=...&veroeffentlichtseit=1   search (no ad text)
    GET /pc/v4/jobdetails/{base64(referenznummer)}         details, with the text

So one search page, then one details call per new ad. Requests are sequential
with a short pause: it's a public service, be polite.
"""

import asyncio
import base64
import logging
from collections.abc import AsyncIterator, Awaitable, Callable
from datetime import UTC, date, datetime
from typing import Any

import httpx2
from pydantic import BaseModel, ConfigDict, Field

from api.models import JobSource, RemoteType
from api.sources.language import detect_language
from api.sources.schema import JobIn

logger = logging.getLogger(__name__)

BASE_URL = "https://rest.arbeitsagentur.de/jobboerse/jobsuche-service"
CLIENT_ID = "jobboerse-jobsuche"  # public, the same for everyone
JOB_PAGE = "https://www.arbeitsagentur.de/jobsuche/jobdetail/{refnr}"
PAGE_SIZE = 50
PAUSE_S = 0.3  # between requests
RETRY_STATUSES = {429, 500, 502, 503, 504}

Sleep = Callable[[float], Awaitable[None]]


class BundesagenturError(Exception):
    pass


# --- The parts of the responses we use. extra="allow": the rest stays in `raw`.


class _Address(BaseModel):
    ort: str | None = None


class _Location(BaseModel):
    adresse: _Address | None = None


class _Ad(BaseModel):
    """Fields shared by search results and details."""

    model_config = ConfigDict(extra="allow")

    referenznummer: str
    stellenangebotsTitel: str  # noqa: N815 (the API's field names)
    firma: str | None = None
    stellenlokationen: list[_Location] = Field(default_factory=list)
    homeofficemoeglich: bool | None = None
    homeofficeprozent: int | None = None
    verguetungsangabe: str | None = None  # JAHRESGEHALT, KEINE_ANGABEN, ...
    gehaltsspanneVon: float | None = None  # noqa: N815
    gehaltsspanneBis: float | None = None  # noqa: N815
    datumErsteVeroeffentlichung: date | None = None  # noqa: N815
    externeURL: str | None = None  # noqa: N815
    aenderungsdatum: str | None = None  # last change, e.g. "2026-12-07T07:50:43.587"


class _Details(_Ad):
    stellenangebotsBeschreibung: str | None = None  # noqa: N815 (Markdown)


class _SearchPage(BaseModel):
    ergebnisliste: list[_Ad] = Field(default_factory=list)
    maxErgebnisse: int = 0  # noqa: N815 (total hits for the query)


class BundesagenturClient:
    def __init__(
        self,
        http: httpx2.AsyncClient | None = None,
        *,
        max_retries: int = 2,
        sleep: Sleep = asyncio.sleep,  # tests pass a fake
    ) -> None:
        self._http = http or httpx2.AsyncClient(timeout=30)
        self._max_retries = max_retries
        self._sleep = sleep

    async def __aenter__(self) -> "BundesagenturClient":
        return self

    async def __aexit__(self, *exc: object) -> None:
        await self._http.aclose()

    async def search(
        self, term: str, *, location: str | None, radius_km: int, days: int, limit: int
    ) -> AsyncIterator[_Ad]:
        """Search results, page by page, at most `limit`."""
        params: dict[str, str | int] = {
            "was": term,
            "veroeffentlichtseit": days,
            "angebotsart": 1,  # 1 = regular employment (not training, not self-employed)
            "size": PAGE_SIZE,
        }
        if location:
            params |= {"wo": location, "umkreis": radius_km}

        seen = 0
        page_number = 1
        while seen < limit:
            data = await self._get("/pc/v6/jobs", params | {"page": page_number})
            page = _SearchPage.model_validate(data)
            for ad in page.ergebnisliste[: limit - seen]:
                yield ad
                seen += 1
            if len(page.ergebnisliste) < PAGE_SIZE or seen >= page.maxErgebnisse:
                return
            page_number += 1

    async def details(self, refnr: str) -> _Details:
        encoded = base64.b64encode(refnr.encode()).decode()
        return _Details.model_validate(await self._get(f"/pc/v4/jobdetails/{encoded}"))

    async def _get(self, path: str, params: dict[str, str | int] | None = None) -> Any:
        """GET with retries on 429/5xx and network errors (1 s, 2 s, ...)."""
        for attempt in range(self._max_retries + 1):
            await self._sleep(PAUSE_S if attempt == 0 else 2**attempt / 2)
            try:
                response = await self._http.get(
                    BASE_URL + path, params=params, headers={"X-API-Key": CLIENT_ID}
                )
            except httpx2.TransportError as error:
                problem = f"{type(error).__name__}: {error}"
            else:
                if response.status_code == 200:
                    return response.json()
                problem = f"HTTP {response.status_code} for {path}"
                if response.status_code not in RETRY_STATUSES:
                    raise BundesagenturError(problem)
            logger.warning("bundesagentur: %s (attempt %d)", problem, attempt + 1)
        raise BundesagenturError(f"{problem}, after {self._max_retries + 1} attempts")


def to_job(details: _Details) -> JobIn:
    """One ad in the common schema. Raises ValueError if it can't be mapped."""
    if not details.stellenangebotsBeschreibung:
        raise ValueError("no ad text in the details response")
    places = [loc.adresse.ort for loc in details.stellenlokationen if loc.adresse]
    yearly = details.verguetungsangabe == "JAHRESGEHALT"
    posted = details.datumErsteVeroeffentlichung
    return JobIn(
        source=JobSource.BUNDESAGENTUR,
        source_id=details.referenznummer,
        url=JOB_PAGE.format(refnr=details.referenznummer),
        title=details.stellenangebotsTitel,
        company=details.firma or "Unknown",
        location="; ".join(dict.fromkeys(p for p in places if p)),  # unique, in order
        remote=_remote(details),
        language=detect_language(details.stellenangebotsBeschreibung),
        salary_min=_whole(details.gehaltsspanneVon) if yearly else None,
        salary_max=_whole(details.gehaltsspanneBis) if yearly else None,
        salary_currency="EUR" if yearly and details.gehaltsspanneVon else None,
        posted_at=datetime(posted.year, posted.month, posted.day, tzinfo=UTC) if posted else None,
        description=details.stellenangebotsBeschreibung,
        raw=details.model_dump(mode="json"),
    )


def _remote(ad: _Ad) -> RemoteType:
    if ad.homeofficeprozent is not None and ad.homeofficeprozent >= 100:
        return RemoteType.REMOTE
    if ad.homeofficemoeglich is True:
        return RemoteType.HYBRID
    if ad.homeofficemoeglich is False:
        return RemoteType.ON_SITE
    return RemoteType.UNKNOWN


def _whole(value: float | None) -> int | None:
    return round(value) if value else None
