"""App settings, read from environment variables (and a local .env file).

Local and cloud differ only in their environment, never in code.
"""

from functools import lru_cache
from typing import Literal

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="HIREHOUND_",  # HIREHOUND_ENV=cloud sets `env`
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",  # other apps' variables in .env are fine
    )

    env: Literal["local", "cloud", "test"] = "local"
    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR"] = "INFO"


@lru_cache
def get_settings() -> Settings:
    """Build settings once and reuse them (FastAPI dependency)."""
    return Settings()
