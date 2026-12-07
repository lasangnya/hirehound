from fastapi.testclient import TestClient
from pydantic import SecretStr

from api.config import Settings, get_settings
from api.main import app


def test_health_returns_ok() -> None:
    # Replace the real settings so the test doesn't depend on your .env
    app.dependency_overrides[get_settings] = lambda: Settings(
        env="test", database_url=SecretStr("postgresql+psycopg://u:p@localhost/test")
    )
    try:
        response = TestClient(app).get("/health")
    finally:
        app.dependency_overrides.clear()

    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "ok"
    assert body["env"] == "test"
    assert body["version"]
