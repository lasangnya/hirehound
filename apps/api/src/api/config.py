"""App settings, read from environment variables (and a local .env file).

Local and cloud differ only in their environment, never in code.
"""

from datetime import time
from decimal import Decimal
from functools import lru_cache
from pathlib import Path
from typing import Literal
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import BaseModel, Field, SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

# config.py -> api -> src -> apps/api -> apps -> repo root
REPO_ROOT = Path(__file__).resolve().parents[4]


class Board(BaseModel):
    """A company's job board you follow (Greenhouse, Lever or Ashby)."""

    ats: Literal["greenhouse", "lever", "ashby"]
    # The board's name in its URL: boards.greenhouse.io/<board>, jobs.lever.co/<board>,
    # jobs.ashbyhq.com/<board>. It goes into an API path, so only safe characters.
    board: str = Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9._-]{0,99}$")
    company: str = Field(min_length=1, max_length=200)  # Lever and Ashby don't send it
    eu: bool = False  # Lever only: the company's account is on Lever's EU instance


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
    # Bearer token for every endpoint except /health (single user). Required: the
    # API refuses requests (503) until it's set. Make one: openssl rand -hex 32
    api_token: SecretStr | None = None
    # Save full LLM prompts/responses (they contain CV text). On locally for
    # debugging and evals; keep off in the cloud.
    llm_store_payloads: bool = False

    # --- LLM (see api/llm). Model prices live in api/llm/pricing.py.
    # A model name picks its provider: "gpt-6-luna" is OpenAI, "ollama/qwen3:8b"
    # is local Ollama (free). Providers can be mixed across the three models.
    openai_api_key: SecretStr | None = None  # needed only if a model is an OpenAI one
    openai_base_url: str | None = None  # another OpenAI-compatible server (proxy, Azure)
    ollama_base_url: str = "http://localhost:11434/v1"
    llm_small_model: str = "gpt-6-luna"  # extraction, scoring
    llm_strong_model: str = "gpt-6.2-sol"  # letters, tailored CVs
    llm_fallback_model: str | None = "gpt-6.1-terra"  # when the main model keeps failing
    # Fixed: the database column has this model's vector size (api/models.py,
    # EMBEDDING_DIMENSIONS). Changing it means a migration and re-embedding.
    llm_embedding_model: str = "text-embedding-3-small"
    llm_monthly_budget_usd: Decimal = Field(default=Decimal("5"), ge=0)
    llm_max_retries: int = Field(default=2, ge=0, le=5)
    llm_timeout_s: float = Field(default=60, gt=0)
    # A ceiling, not a target. Reasoning models (gpt-6-luna) count their hidden
    # thinking here too, so leave room: a CV parse needed more than 4096.
    llm_max_output_tokens: int = Field(default=16384, gt=0)

    # --- Job search (see api/sources)
    jobs_search_terms: list[str] = ["Full Stack AI Engineer"]  # env: JSON list
    jobs_location: str | None = None  # None: all of Germany
    jobs_radius_km: int = Field(default=50, ge=0, le=200)  # only used with a location
    jobs_posted_within_days: int = Field(default=1, ge=0, le=100)
    jobs_max_per_term: int = Field(default=100, ge=1, le=1000)  # caps detail requests
    # English ads are preferred, not required: German ones are kept unless this is true
    jobs_english_only: bool = False
    # Local worker schedule (Docker Compose). In the cloud, Cloud Scheduler decides.
    jobs_fetch_at: time = time(7, 0)  # daily, in jobs_timezone
    jobs_timezone: str = "Europe/Berlin"
    jobs_fetch_on_start: bool = True  # also fetch right away when the worker starts
    # Company job boards you follow, fetched with the search above. env: JSON list,
    # [{"ats": "greenhouse", "board": "n26", "company": "N26"}, ...]
    jobs_boards: list[Board] = []
    # A board lists the company's jobs everywhere: only jobs in Germany are kept
    # (country code, "Germany" / "Deutschland", or one of these places), plus remote
    # ones with no region or a European one
    jobs_board_locations: list[str] = ["Berlin", "Munich", "München", "Hamburg", "Frankfurt",
                                       "Cologne", "Köln", "Stuttgart", "Bremen"]  # fmt: skip

    # --- LinkedIn job alert emails, read from Gmail (read-only; see docs/GMAIL.md).
    # Off until all three secrets and the label are set.
    gmail_client_id: str | None = None
    gmail_client_secret: SecretStr | None = None
    gmail_refresh_token: SecretStr | None = None  # from `python -m api.sources.gmail_auth`
    gmail_label: str | None = None  # the label a Gmail filter puts LinkedIn alerts in
    gmail_days: int = Field(default=7, ge=1, le=60)  # look at alerts this recent
    gmail_max_messages: int = Field(default=50, ge=1, le=500)

    # --- Apply agent (see api/agent): limits per run, so a confused model
    # can't loop forever or spend much
    agent_max_steps: int = Field(default=12, ge=1, le=50)  # model turns
    agent_max_cost_usd: Decimal = Field(default=Decimal("0.50"), gt=0)

    # --- Hard filters before any LLM call (see api/matching/filters.py)
    match_locations: list[str] = []  # env: JSON list, e.g. ["Berlin", "München"]; empty: anywhere
    match_remote_ok: bool = True  # remote jobs pass the location filter
    match_years_tolerance: int = Field(default=2, ge=0, le=10)  # stretch roles stay in
    # Your German level (CEFR, e.g. "B1") if the CV doesn't say; overrides the CV
    match_german_level: str | None = None

    @field_validator(
        "api_token",
        "openai_api_key",
        "openai_base_url",
        "llm_fallback_model",
        "jobs_location",
        "match_german_level",
        "gmail_client_id",
        "gmail_client_secret",
        "gmail_refresh_token",
        "gmail_label",
        mode="before",
    )
    @classmethod
    def empty_means_unset(cls, value: object) -> object:
        """`HIREHOUND_OPENAI_API_KEY=` (empty, as in .env.example) means "not set"."""
        return None if value == "" else value

    @field_validator("match_german_level")
    @classmethod
    def cefr_level(cls, value: str | None) -> str | None:
        if value is not None and value.upper() not in ("A1", "A2", "B1", "B2", "C1", "C2"):
            raise ValueError(f"German level {value!r} isn't a CEFR level (A1 to C2)")
        return value.upper() if value else None

    @field_validator("jobs_timezone")
    @classmethod
    def known_timezone(cls, value: str) -> str:
        try:
            ZoneInfo(value)
        except ZoneInfoNotFoundError:  # a KeyError: pydantic only reports ValueErrors
            raise ValueError(f"unknown timezone {value!r}, use e.g. 'Europe/Berlin'") from None
        return value


@lru_cache
def get_settings() -> Settings:
    """Build settings once and reuse them (FastAPI dependency)."""
    return Settings()
