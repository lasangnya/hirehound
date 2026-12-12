"""Read-only Gmail access: the messages in one label, as HTML.

OAuth 2.0 in two parts:
- Once, by the user (api.sources.gmail_auth): they sign in to Google in the
  browser and allow read-only access; Google gives a *refresh token*, kept in
  .env as HIREHOUND_GMAIL_REFRESH_TOKEN (like a password: never committed).
- Each run (here): the refresh token is traded for an *access token* that
  lasts about an hour, sent as "Authorization: Bearer ...".

The scope is gmail.readonly: this code can't send, change or delete mail, and
it only lists the one label the user chose (HIREHOUND_GMAIL_LABEL).
REST calls used (https://developers.google.com/gmail/api/reference/rest):

    GET /gmail/v1/users/me/labels                         find the label's id
    GET /gmail/v1/users/me/messages?labelIds=..&q=..      message ids, paged
    GET /gmail/v1/users/me/messages/{id}?format=full      one message
"""

import asyncio
import base64
import logging
from collections.abc import AsyncIterator, Awaitable, Callable
from typing import Any

import httpx2
from pydantic import BaseModel, Field, SecretStr

logger = logging.getLogger(__name__)

SCOPE = "https://www.googleapis.com/auth/gmail.readonly"
TOKEN_URL = "https://oauth2.googleapis.com/token"
API = "https://gmail.googleapis.com/gmail/v1/users/me"
RETRY_STATUSES = {429, 500, 502, 503, 504}

Sleep = Callable[[float], Awaitable[None]]


class GmailError(Exception):
    pass


class GmailCredentials(BaseModel):
    client_id: str
    client_secret: SecretStr
    refresh_token: SecretStr


class _Part(BaseModel):
    mimeType: str = ""  # noqa: N815 (the API's field names)
    body: dict[str, Any] = Field(default_factory=dict)  # {"data": base64url, "size": n}
    parts: list["_Part"] = Field(default_factory=list)


class Message(BaseModel):
    id: str
    internalDate: str | None = None  # noqa: N815 (epoch ms, as a string)
    payload: _Part = Field(default_factory=_Part)

    def html(self) -> str | None:
        """The text/html body (alert emails have one), decoded."""
        return _find_body(self.payload, "text/html")


def _find_body(part: _Part, mime: str) -> str | None:
    if part.mimeType == mime and part.body.get("data"):
        data = part.body["data"]
        return base64.urlsafe_b64decode(data + "=" * (-len(data) % 4)).decode("utf-8", "replace")
    for child in part.parts:
        if (found := _find_body(child, mime)) is not None:
            return found
    return None


class GmailClient:
    def __init__(
        self,
        credentials: GmailCredentials,
        http: httpx2.AsyncClient | None = None,
        *,
        max_retries: int = 2,
        sleep: Sleep = asyncio.sleep,  # tests pass a fake
    ) -> None:
        self._credentials = credentials
        self._http = http or httpx2.AsyncClient(timeout=30)
        self._max_retries = max_retries
        self._sleep = sleep
        self._access_token: str | None = None

    async def __aenter__(self) -> "GmailClient":
        return self

    async def __aexit__(self, *exc: object) -> None:
        await self._http.aclose()

    async def label_id(self, name: str) -> str:
        labels = (await self._get("/labels")).get("labels", [])
        for label in labels:
            if label.get("name", "").casefold() == name.casefold():
                return str(label["id"])
        raise GmailError(f"no Gmail label named {name!r}")

    async def messages(self, label_id: str, *, days: int, limit: int) -> AsyncIterator[Message]:
        """The label's messages from the last `days` days, newest first, at most `limit`."""
        params = {"labelIds": label_id, "q": f"newer_than:{days}d", "maxResults": "100"}
        seen = 0
        while seen < limit:
            page = await self._get("/messages", params)
            for ref in page.get("messages", [])[: limit - seen]:
                yield Message.model_validate(await self._get(f"/messages/{ref['id']}",
                                                             {"format": "full"}))  # fmt: skip
                seen += 1
            if not (token := page.get("nextPageToken")):
                return
            params = params | {"pageToken": token}

    async def _token(self) -> str:
        """An access token, from the refresh token. Kept for the client's life
        (one fetch run takes far less than the hour a token lasts)."""
        if self._access_token is None:
            response = await self._http.post(
                TOKEN_URL,
                data={
                    "grant_type": "refresh_token",
                    "client_id": self._credentials.client_id,
                    "client_secret": self._credentials.client_secret.get_secret_value(),
                    "refresh_token": self._credentials.refresh_token.get_secret_value(),
                },
            )
            if response.status_code != 200:
                # Google's error code only ("invalid_grant"): never the request, it holds secrets
                error = response.json().get("error", "") if response.content else ""
                raise GmailError(
                    f"Google refused the refresh token (HTTP {response.status_code} {error}). "
                    "Run `python -m api.sources.gmail_auth` again for a new one."
                )
            self._access_token = str(response.json()["access_token"])
        return self._access_token

    async def _get(self, path: str, params: dict[str, str] | None = None) -> dict[str, Any]:
        """GET with retries on 429/5xx and network errors (1 s, 2 s, ...)."""
        for attempt in range(self._max_retries + 1):
            if attempt:
                await self._sleep(2**attempt / 2)
            headers = {"Authorization": f"Bearer {await self._token()}"}
            try:
                response = await self._http.get(API + path, params=params, headers=headers)
            except httpx2.TransportError as error:
                problem = f"{type(error).__name__}: {error}"
            else:
                if response.status_code == 200:
                    data: dict[str, Any] = response.json()
                    return data
                problem = f"HTTP {response.status_code} for {path.split('/')[1]}"
                if response.status_code not in RETRY_STATUSES:
                    raise GmailError(problem)
            logger.warning("gmail: %s (attempt %d)", problem, attempt + 1)
        raise GmailError(f"{problem}, after {self._max_retries + 1} attempts")
