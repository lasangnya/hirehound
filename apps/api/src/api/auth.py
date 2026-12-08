"""Single-user token auth: `Authorization: Bearer <HIREHOUND_API_TOKEN>`.

Every endpoint except /health needs it, because they read your CV and spend
money on LLM calls. Without a configured token the API refuses (503) rather
than running open.
"""

import secrets
from typing import Annotated

from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from api.config import Settings, get_settings

_bearer = HTTPBearer(auto_error=False)


def require_token(
    settings: Annotated[Settings, Depends(get_settings)],
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(_bearer)],
) -> None:
    if settings.api_token is None:
        raise HTTPException(
            status.HTTP_503_SERVICE_UNAVAILABLE,
            "HIREHOUND_API_TOKEN is not set: the API won't run without auth",
        )
    expected = settings.api_token.get_secret_value()
    # compare_digest takes the same time however much matches, so response
    # times don't reveal the token character by character
    if credentials is None or not secrets.compare_digest(credentials.credentials, expected):
        raise HTTPException(
            status.HTTP_401_UNAUTHORIZED,
            "missing or wrong token",
            headers={"WWW-Authenticate": "Bearer"},
        )
