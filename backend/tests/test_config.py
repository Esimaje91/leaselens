"""Tests for settings loading and validation."""

from pathlib import Path

import pytest
from pydantic import ValidationError

from leaselens.core.config import Environment, Settings, get_settings

DATABASE_URL = "postgresql+psycopg://user:s3cret-password@localhost:5432/db"


@pytest.fixture(autouse=True)
def required_settings(monkeypatch: pytest.MonkeyPatch) -> None:
    """Provide the settings that have no default, so each test can focus on one thing."""
    monkeypatch.setenv("LEASELENS_DATABASE_URL", DATABASE_URL)


def test_defaults() -> None:
    settings = Settings(_env_file=None)

    assert settings.environment is Environment.LOCAL
    assert settings.log_level == "INFO"
    assert settings.api_prefix == "/api/v1"
    assert settings.cors_origins == []
    assert settings.storage_dir == Path("data/uploads")
    assert settings.max_upload_bytes == 20 * 1024 * 1024


def test_database_url_is_required(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("LEASELENS_DATABASE_URL")

    with pytest.raises(ValidationError, match="database_url"):
        Settings(_env_file=None)


def test_database_password_is_hidden_from_repr_and_logs() -> None:
    settings = Settings(_env_file=None)

    assert "s3cret-password" not in repr(settings)
    assert "s3cret-password" not in str(settings.model_dump())
    assert settings.database_url.get_secret_value() == DATABASE_URL


def test_environment_variables_override_defaults(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("LEASELENS_ENVIRONMENT", "production")
    monkeypatch.setenv("LEASELENS_LOG_LEVEL", "debug")
    monkeypatch.setenv("LEASELENS_CORS_ORIGINS", '["http://localhost:5173"]')

    settings = Settings(_env_file=None)

    assert settings.environment is Environment.PRODUCTION
    assert settings.log_level == "DEBUG"
    assert settings.cors_origins == ["http://localhost:5173"]


def test_env_file_is_read(tmp_path: Path) -> None:
    env_file = tmp_path / ".env"
    env_file.write_text("LEASELENS_LOG_LEVEL=ERROR\nUNRELATED_VAR=ignored\n")

    assert Settings(_env_file=env_file).log_level == "ERROR"


@pytest.mark.parametrize(
    ("variable", "value"),
    [
        ("LEASELENS_LOG_LEVEL", "LOUD"),
        ("LEASELENS_ENVIRONMENT", "staging"),
        ("LEASELENS_API_PREFIX", "api/v1"),
        ("LEASELENS_API_PREFIX", "/api/v1/"),
        ("LEASELENS_MAX_UPLOAD_SIZE_MB", "0"),
        ("LEASELENS_MAX_PAGES", "-5"),
    ],
)
def test_invalid_values_are_rejected(
    monkeypatch: pytest.MonkeyPatch, variable: str, value: str
) -> None:
    monkeypatch.setenv(variable, value)

    with pytest.raises(ValidationError):
        Settings(_env_file=None)


def test_get_settings_is_cached() -> None:
    assert get_settings() is get_settings()
