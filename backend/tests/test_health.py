"""Tests for the health endpoint and app factory wiring."""

from typing import Any

from fastapi.testclient import TestClient
from pydantic import SecretStr

from fakes import FailingChatModel
from leaselens import __version__
from leaselens.core.config import Environment, Settings
from leaselens.main import create_app
from leaselens.retrieval.embeddings import HashingEmbedder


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


def test_readiness_reports_each_part(db_client: TestClient) -> None:
    response = db_client.get("/api/v1/health/ready")

    assert response.status_code == 200
    disabled = {"status": "disabled", "model": None, "detail": None}
    assert response.json() == {
        "status": "ok",
        "database": "ok",
        "llm": disabled,  # switched off in test settings
        "embeddings": disabled,
    }


def test_readiness_is_degraded_but_up_when_the_model_is_unavailable(db_client: TestClient) -> None:
    app: Any = db_client.app
    app.state.chat_model = FailingChatModel({}, model_id="qwen3.5:9b")
    app.state.embedder = HashingEmbedder()

    body = db_client.get("/api/v1/health/ready").json()

    assert body["status"] == "degraded"
    assert body["llm"] == {
        "status": "unavailable",
        "model": "qwen3.5:9b",
        "detail": "The local AI (Ollama) isn't running. Open the Ollama app.",
    }
    assert body["embeddings"]["status"] == "ok"


def test_every_response_carries_a_request_id(client: TestClient) -> None:
    generated = client.get("/api/v1/health")
    echoed = client.get("/api/v1/health", headers={"X-Request-ID": "abc-123"})
    unsafe = client.get("/api/v1/health", headers={"X-Request-ID": "bad id\nwith newline"})

    assert len(generated.headers["x-request-id"]) == 16
    assert echoed.headers["x-request-id"] == "abc-123"
    assert unsafe.headers["x-request-id"] != "bad id\nwith newline"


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
