import pytest
from pydantic import ValidationError

from api.config import Settings

URL = "postgresql+psycopg://user:s3cret@localhost:5432/hirehound"


def test_reads_prefixed_env_vars(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("HIREHOUND_ENV", "cloud")
    monkeypatch.setenv("HIREHOUND_DATABASE_URL", URL)

    settings = Settings(_env_file=None)  # ignore any real .env

    assert settings.env == "cloud"
    assert settings.database_url.get_secret_value() == URL


def test_database_url_is_required(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("HIREHOUND_DATABASE_URL", raising=False)

    with pytest.raises(ValidationError, match="database_url"):
        Settings(_env_file=None)


def test_database_password_not_in_repr(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("HIREHOUND_DATABASE_URL", URL)

    assert "s3cret" not in repr(Settings(_env_file=None))


def test_empty_api_key_means_not_set(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("HIREHOUND_DATABASE_URL", URL)
    monkeypatch.setenv("HIREHOUND_OPENAI_API_KEY", "")

    assert Settings(_env_file=None).openai_api_key is None
