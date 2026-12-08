"""Tests for the health endpoint and app factory wiring."""

from fastapi.testclient import TestClient

from leaselens import __version__
from leaselens.core.config import Environment, Settings
from leaselens.main import create_app


def test_health_returns_ok(client: TestClient) -> None:
    response = client.get("/api/v1/health")

    assert response.status_code == 200
    assert response.json() == {"status": "ok", "version": __version__, "environment": "test"}


def test_health_reflects_injected_settings() -> None:
    settings = Settings(_env_file=None, environment=Environment.PRODUCTION, api_prefix="/api/v2")

    with TestClient(create_app(settings)) as client:
        assert client.get("/api/v2/health").json()["environment"] == "production"
        assert client.get("/api/v1/health").status_code == 404


def test_openapi_schema_is_served(client: TestClient) -> None:
    response = client.get("/openapi.json")

    assert response.status_code == 200
    assert "/api/v1/health" in response.json()["paths"]
