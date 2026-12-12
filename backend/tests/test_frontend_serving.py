"""Serving the built frontend from FastAPI (one container for the whole app)."""

from collections.abc import Iterator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from leaselens.core.config import Settings
from leaselens.main import create_app


@pytest.fixture
def dist(tmp_path: Path) -> Path:
    root = tmp_path / "dist"
    (root / "assets").mkdir(parents=True)
    (root / "index.html").write_text("<html>LeaseLens app</html>")
    (root / "assets" / "app-1234.js").write_text("console.log('app')")
    (root / "favicon.svg").write_text("<svg/>")
    (tmp_path / "secret.txt").write_text("outside the build")
    return root


@pytest.fixture
def app_client(test_settings: Settings, dist: Path) -> Iterator[TestClient]:
    with TestClient(create_app(test_settings.model_copy(update={"frontend_dist": dist}))) as client:
        yield client


def test_app_shell_is_served_at_root_and_for_client_side_routes(app_client: TestClient) -> None:
    for path in ("/", "/leases/0b8f5c2e-1111-2222-3333-444455556666", "/anything/else"):
        response = app_client.get(path)
        assert response.status_code == 200
        assert response.text == "<html>LeaseLens app</html>"
        assert response.headers["cache-control"] == "no-cache"


def test_build_files_are_served(app_client: TestClient) -> None:
    assert app_client.get("/assets/app-1234.js").text == "console.log('app')"
    assert app_client.get("/favicon.svg").text == "<svg/>"


def test_api_paths_are_never_answered_with_the_app(app_client: TestClient) -> None:
    assert app_client.get("/api/v1/health").json()["status"] == "ok"
    missing = app_client.get("/api/v1/does-not-exist")
    assert missing.status_code == 404
    assert missing.json()["error"]["code"] == "not_found"
    assert app_client.get("/openapi.json").status_code == 200


def test_files_outside_the_build_are_not_reachable(app_client: TestClient) -> None:
    response = app_client.get("/..%2Fsecret.txt")

    assert "outside the build" not in response.text


def test_missing_build_fails_at_startup(test_settings: Settings, tmp_path: Path) -> None:
    with pytest.raises(RuntimeError, match="Frontend build not found"):
        create_app(test_settings.model_copy(update={"frontend_dist": tmp_path / "nope"}))
