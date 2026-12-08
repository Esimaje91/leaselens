"""Tests for the health endpoint and app factory wiring."""

from fastapi.testclient import TestClient
from pydantic import SecretStr

from leaselens import __version__
from leaselens.core.config import Environment, Settings
from leaselens.main import create_app


def test_health_returns_ok(client: TestClient) -> None:
    response = client.get("/api/v1/health")

    assert response.status_code == 200
    assert response.json() == {"status": "ok", "version": __version__, "environment": "test"}


def test_health_reflects_injected_settings(test_settings: Settings) -> None:
    settings = test_settings.model_copy(
        update={"environment": Environment.PRODUCTION, "api_prefix": "/api/v2"}
    )

    with TestClient(create_app(settings)) as client:
        assert client.get("/api/v2/health").json()["environment"] == "production"
        assert client.get("/api/v1/health").status_code == 404


def test_openapi_schema_is_served(client: TestClient) -> None:
    response = client.get("/openapi.json")

    assert response.status_code == 200
    assert "/api/v1/health" in response.json()["paths"]


def test_readiness_reports_database_ok(db_client: TestClient) -> None:
    response = db_client.get("/api/v1/health/ready")

    assert response.status_code == 200
    assert response.json() == {"status": "ok", "database": "ok"}


def test_readiness_returns_503_when_database_unreachable(test_settings: Settings) -> None:
    # Port 1 is never a Postgres server: the connection is refused immediately.
    unreachable = test_settings.model_copy(
        update={"database_url": SecretStr("postgresql+psycopg://x:y@127.0.0.1:1/none")}
    )
    with TestClient(create_app(unreachable)) as client:
        liveness = client.get("/api/v1/health")
        readiness = client.get("/api/v1/health/ready")

    assert liveness.status_code == 200  # liveness never depends on the database
    assert readiness.status_code == 503
    assert readiness.json()["error"]["code"] == "database_unavailable"
    assert "y@127" not in readiness.text  # connection details never leak to clients
