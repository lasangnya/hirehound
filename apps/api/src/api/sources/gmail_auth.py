"""One-time Gmail consent: get the refresh token the fetch uses.

    uv run python -m api.sources.gmail_auth

Needs HIREHOUND_GMAIL_CLIENT_ID and HIREHOUND_GMAIL_CLIENT_SECRET in .env
(a "Desktop app" OAuth client; see docs/GMAIL.md). Opens Google's consent page
in the browser; you sign in and allow read-only access; Google sends the
browser back to a one-off page on 127.0.0.1 served by this script, which trades
the code for a refresh token and prints it for your .env.

The OAuth "authorization code" flow for installed apps, with PKCE: the script
makes a random secret (the verifier) and sends only its hash in the browser
URL. Swapping the code for tokens needs the verifier itself, so a code that
leaks on its way back through the browser is useless to anyone else. `state`
is a second random value that must come back unchanged: a request this script
didn't start is refused.
"""

import asyncio
import base64
import hashlib
import secrets
import sys
import webbrowser
from http.server import BaseHTTPRequestHandler, HTTPServer
from typing import ClassVar
from urllib.parse import parse_qs, urlencode, urlsplit

import httpx2

from api.config import get_settings
from api.sources.gmail import SCOPE, TOKEN_URL

AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"


class _Callback(BaseHTTPRequestHandler):
    """Serves the one page Google redirects to, and remembers its query."""

    query: ClassVar[dict[str, list[str]]] = {}

    def do_GET(self) -> None:  # noqa: N802 (the name http.server calls)
        _Callback.query = parse_qs(urlsplit(self.path).query)
        self.send_response(200)
        self.send_header("Content-Type", "text/plain; charset=utf-8")
        self.end_headers()
        self.wfile.write(b"Done: you can close this tab and go back to the terminal.")

    def log_message(self, format: str, *args: object) -> None:
        pass  # the URL holds the code: keep it out of the terminal


def main() -> int:
    settings = get_settings()
    if not (settings.gmail_client_id and settings.gmail_client_secret):
        print(
            "Set HIREHOUND_GMAIL_CLIENT_ID and HIREHOUND_GMAIL_CLIENT_SECRET first (docs/GMAIL.md)."
        )
        return 1

    verifier = secrets.token_urlsafe(64)
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest())
    state = secrets.token_urlsafe(16)
    server = HTTPServer(("127.0.0.1", 0), _Callback)  # port 0: any free port
    redirect_uri = f"http://127.0.0.1:{server.server_port}"
    url = AUTH_URL + "?" + urlencode({
        "client_id": settings.gmail_client_id,
        "redirect_uri": redirect_uri,
        "response_type": "code",
        "scope": SCOPE,
        "access_type": "offline",  # ask for a refresh token
        "prompt": "consent",  # and a new one, even if allowed before
        "code_challenge": challenge.decode().rstrip("="),
        "code_challenge_method": "S256",
        "state": state,
    })  # fmt: skip

    print("Opening Google's consent page. If no browser opens, visit:\n" + url)
    webbrowser.open(url)
    server.handle_request()  # waits for exactly one request: Google's redirect
    server.server_close()

    query = _Callback.query
    if query.get("state") != [state]:
        print("The answer didn't come from this sign-in (state mismatch). Nothing saved.")
        return 1
    if "error" in query or "code" not in query:
        print(f"Google didn't give access: {query.get('error', ['no code'])[0]}")
        return 1

    response = asyncio.run(_exchange(query["code"][0], verifier, redirect_uri))
    if response.status_code != 200 or "refresh_token" not in response.json():
        print(f"Google refused the code (HTTP {response.status_code}): "
              f"{response.json().get('error', '')}")  # fmt: skip
        return 1
    print(
        "\nAccess allowed (read-only). Add this line to the repo's .env; treat it like a "
        "password:\n\nHIREHOUND_GMAIL_REFRESH_TOKEN=" + response.json()["refresh_token"]
    )
    return 0


async def _exchange(code: str, verifier: str, redirect_uri: str) -> httpx2.Response:
    settings = get_settings()
    assert settings.gmail_client_secret is not None  # checked in main()
    async with httpx2.AsyncClient(timeout=30) as http:
        return await http.post(
            TOKEN_URL,
            data={
                "grant_type": "authorization_code",
                "code": code,
                "code_verifier": verifier,
                "redirect_uri": redirect_uri,
                "client_id": settings.gmail_client_id,
                "client_secret": settings.gmail_client_secret.get_secret_value(),
            },
        )


if __name__ == "__main__":
    sys.exit(main())
