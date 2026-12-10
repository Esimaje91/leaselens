"""Shared pytest fixtures.

Database tests run against a real PostgreSQL test database (``leaselens_test``, created by the
Docker init script), never the development database. Start it with ``docker compose up -d``.
"""

import os
from collections.abc import Iterator
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from pydantic import SecretStr
from sqlalchemy import Engine, create_engine, text
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session, sessionmaker

from leaselens.core.config import (
    EmbeddingProvider,
    Environment,
    LLMProvider,
    RerankerProvider,
    Settings,
    get_settings,
)
from leaselens.main import create_app

# Read once at import, before the autouse fixture below clears LEASELENS_* variables.
TEST_DATABASE_URL = os.environ.get(
    "LEASELENS_TEST_DATABASE_URL",
    "postgresql+psycopg://leaselens:leaselens@localhost:5432/leaselens_test",
)
BACKEND_DIR = Path(__file__).resolve().parents[1]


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
def test_settings(tmp_path: Path) -> Settings:
    # _env_file=None: never read the developer's local .env during tests.
    return Settings(
        _env_file=None,
        environment=Environment.TEST,
        log_level="WARNING",
        database_url=SecretStr(TEST_DATABASE_URL),
        storage_dir=tmp_path / "uploads",
        # Tests never load real models; tests that need embeddings inject a fake embedder.
        embedding_provider=EmbeddingProvider.NONE,
        llm_provider=LLMProvider.NONE,
        reranker=RerankerProvider.NONE,
        model_cache_dir=tmp_path / "models",
    )


@pytest.fixture
def client(test_settings: Settings) -> Iterator[TestClient]:
    """Client for endpoints that don't touch the database."""
    with TestClient(create_app(test_settings)) as test_client:
        yield test_client


# --- Database fixtures --------------------------------------------------------------------------


@pytest.fixture(scope="session")
def db_engine() -> Iterator[Engine]:
    """Engine for the migrated test database. Migrations run down and up once per test session,
    which also exercises every migration's downgrade path."""
    engine = create_engine(TEST_DATABASE_URL)
    try:
        with engine.connect():
            pass
    except OperationalError:
        pytest.fail(
            "Cannot reach the test database. "
            "Start it with `docker compose up -d` from the repo root.",
            pytrace=False,
        )

    config = Config(str(BACKEND_DIR / "alembic.ini"))
    config.set_main_option("script_location", str(BACKEND_DIR / "migrations"))
    config.attributes["database_url"] = TEST_DATABASE_URL
    config.attributes["configure_logger"] = False
    command.downgrade(config, "base")
    command.upgrade(config, "head")

    yield engine
    engine.dispose()


@pytest.fixture
def database(db_engine: Engine) -> Iterator[Engine]:
    """Use in any test that writes to the database; empties all tables afterwards."""
    yield db_engine
    with db_engine.begin() as connection:
        connection.execute(text("TRUNCATE documents CASCADE"))


@pytest.fixture
def db_session(database: Engine) -> Iterator[Session]:
    factory = sessionmaker(bind=database, expire_on_commit=False)
    with factory() as session:
        yield session


@pytest.fixture
def db_client(database: Engine, client: TestClient) -> TestClient:
    """Client for endpoints that use the database."""
    return client
