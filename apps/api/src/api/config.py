"""App settings, read from environment variables (and a local .env file).

Local and cloud differ only in their environment, never in code.
"""

from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict

# config.py -> api -> src -> apps/api -> apps -> repo root
REPO_ROOT = Path(__file__).resolve().parents[4]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="HIREHOUND_",  # HIREHOUND_ENV=cloud sets `env`
        # Shared .env at the repo root (also used by docker compose).
        # Missing files are skipped; real env vars always win (Cloud Run).
        env_file=REPO_ROOT / ".env",
        env_file_encoding="utf-8",
        extra="ignore",  # POSTGRES_* etc. in .env are for compose, not us
    )

    env: Literal["local", "cloud", "test"] = "local"
    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR"] = "INFO"
    # Required, no default: fail at startup if missing. SecretStr hides the
    # password in logs and reprs; call .get_secret_value() to use it.
    database_url: SecretStr
    # Save full LLM prompts/responses (they contain CV text). On locally for
    # debugging and evals; keep off in the cloud.
    llm_store_payloads: bool = False


@lru_cache
def get_settings() -> Settings:
    """Build settings once and reuse them (FastAPI dependency)."""
    return Settings()
