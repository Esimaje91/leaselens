"""Shared pytest fixtures."""

import os
from collections.abc import Iterator

import pytest
from fastapi.testclient import TestClient

from leaselens.core.config import Environment, Settings, get_settings
from leaselens.main import create_app


@pytest.fixture(autouse=True)
def isolate_environment(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """Stop the developer's shell env and the settings cache from leaking into tests."""
    for key in list(os.environ):
        if key.startswith("LEASELENS_"):
            monkeypatch.delenv(key)
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()


@pytest.fixture
def test_settings() -> Settings:
    # _env_file=None: never read the developer's local .env during tests.
    return Settings(_env_file=None, environment=Environment.TEST, log_level="WARNING")


@pytest.fixture
def client(test_settings: Settings) -> Iterator[TestClient]:
    with TestClient(create_app(test_settings)) as test_client:
        yield test_client
