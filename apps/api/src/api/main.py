"""FastAPI entry point. Run with: uv run fastapi dev src/api/main.py"""

from importlib.metadata import version
from typing import Annotated, Literal

from fastapi import Depends, FastAPI
from pydantic import BaseModel

from api.config import Settings, get_settings
from api.routes import agent, applications, clip, gaps, jobs, leads, matches

app = FastAPI(title="Hirehound API", version=version("api"))
app.include_router(matches.router)
app.include_router(jobs.router)
app.include_router(gaps.router)
app.include_router(clip.router)
app.include_router(agent.router)
app.include_router(applications.router)
app.include_router(leads.router)


class HealthResponse(BaseModel):
    status: Literal["ok"]
    env: str
    version: str


@app.get("/health")
def health(settings: Annotated[Settings, Depends(get_settings)]) -> HealthResponse:
    """Liveness check for Docker and Cloud Run."""
    return HealthResponse(status="ok", env=settings.env, version=app.version)
