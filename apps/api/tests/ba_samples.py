"""Synthetic Bundesagentur responses, shaped like the real API (checked
2026-12-08). Made-up companies and text: no real ads in the repo."""

import base64
import json
from collections.abc import Callable
from typing import Any
from urllib.parse import parse_qs

import httpx2

from api.sources.bundesagentur import BundesagenturClient

ENGLISH_TEXT = (
    "# Your Tasks\n\nYou will build AI features for our product with the team. "
    "We are looking for an engineer who has experience with Python and React, "
    "and you will be part of a small team that ships to production every week."
)
GERMAN_TEXT = (
    "# Ihre Aufgaben\n\nSie entwickeln mit uns die Plattform und arbeiten eng mit dem "
    "Team zusammen. Wir bieten Ihnen eine moderne Umgebung, die sich auf Qualität und "
    "Verantwortung stützt, und Sie sind auch bei der Architektur der Lösung dabei."
)


def ad(refnr: str, **overrides: Any) -> dict[str, Any]:
    """One search result (no ad text)."""
    return {
        "stellenangebotsart": "ARBEIT",
        "stellenangebotsTitel": f"Full Stack AI Engineer {refnr} (m/w/d)",
        "firma": "Example AI GmbH",
        "stellenlokationen": [
            {"adresse": {"plz": "10115", "ort": "Berlin", "land": "DEUTSCHLAND"}},
        ],
        "homeofficemoeglich": True,
        "homeofficetyp": "NACH_VEREINBARUNG",
        "verguetungsangabe": "KEINE_ANGABEN",
        "datumErsteVeroeffentlichung": "2026-12-07",
        "aenderungsdatum": "2026-12-07T07:50:43.587",
        "referenznummer": refnr,
    } | overrides


def details(refnr: str, text: str | None = ENGLISH_TEXT, **overrides: Any) -> dict[str, Any]:
    """The details response: the search fields plus the ad text (Markdown)."""
    return ad(refnr, stellenangebotsBeschreibung=text, **overrides)


def search_page(ads: list[dict[str, Any]], total: int | None = None) -> dict[str, Any]:
    return {
        "ergebnisliste": ads,
        "maxErgebnisse": len(ads) if total is None else total,
        "page": 1,
        "size": 50,
        "facetten": {},
    }


Handler = Callable[[httpx2.Request], httpx2.Response]


def fake_api(
    pages: list[dict[str, Any]],
    details_by_refnr: dict[str, dict[str, Any] | int],
    seen: list[httpx2.Request] | None = None,
) -> Handler:
    """Search returns `pages` in order (by the page param); details come from
    the dict, where an int means "answer with this HTTP status"."""

    def handler(request: httpx2.Request) -> httpx2.Response:
        if seen is not None:
            seen.append(request)
        path = request.url.path
        if path.endswith("/pc/v6/jobs"):
            page = int(parse_qs(request.url.query.decode())["page"][0])
            return httpx2.Response(200, json=pages[page - 1])
        if "/pc/v4/jobdetails/" in path:
            refnr = base64.b64decode(path.rsplit("/", 1)[1]).decode()
            found = details_by_refnr.get(refnr, 404)
            if isinstance(found, int):
                return httpx2.Response(found, json={"message": "test"})
            return httpx2.Response(200, content=json.dumps(found))
        return httpx2.Response(404)

    return handler


def client_for(handler: Handler, max_retries: int = 2) -> tuple[BundesagenturClient, list[float]]:
    sleeps: list[float] = []

    async def fake_sleep(seconds: float) -> None:
        sleeps.append(seconds)

    http = httpx2.AsyncClient(transport=httpx2.MockTransport(handler))
    return BundesagenturClient(http, max_retries=max_retries, sleep=fake_sleep), sleeps
