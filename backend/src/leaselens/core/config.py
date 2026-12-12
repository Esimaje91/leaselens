"""Application configuration loaded from environment variables and an optional .env file.

All settings use the ``LEASELENS_`` prefix, e.g. ``LEASELENS_LOG_LEVEL=DEBUG``.
Fields are added here only when a phase actually uses them.
"""

from enum import StrEnum
from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import Field, SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

LogLevel = Literal["DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"]


class Environment(StrEnum):
    """Deployment environment the application is running in."""

    LOCAL = "local"
    TEST = "test"
    PRODUCTION = "production"


class EmbeddingProvider(StrEnum):
    """Where chunk and query embeddings come from."""

    LOCAL = "local"  # an on-device model via fastembed; text never leaves the machine
    NONE = "none"  # no embeddings: keyword search only


class RerankerProvider(StrEnum):
    LOCAL = "local"  # an on-device cross-encoder via fastembed
    NONE = "none"


class LLMProvider(StrEnum):
    OLLAMA = "ollama"  # a model served by the local Ollama app
    NONE = "none"  # question answering and analysis switched off


class Settings(BaseSettings):
    """Validated application settings.

    Precedence (highest first): explicit init kwargs > environment variables > .env file > defaults.
    """

    model_config = SettingsConfigDict(
        env_prefix="LEASELENS_",
        env_file=".env",
        env_file_encoding="utf-8",
        # .env may later hold variables for other tools (e.g. docker compose); don't reject them.
        extra="ignore",
    )

    app_name: str = "LeaseLens"
    environment: Environment = Environment.LOCAL
    log_level: LogLevel = "INFO"
    # text: readable lines for development; json: one JSON object per line, for containers.
    log_format: Literal["text", "json"] = "text"
    api_prefix: str = Field(default="/api/v1", pattern=r"^/[A-Za-z0-9/_-]*[A-Za-z0-9_-]$")
    # Parsed from JSON in env vars, e.g. LEASELENS_CORS_ORIGINS='["http://localhost:5173"]'
    cors_origins: list[str] = Field(default_factory=list)

    # --- Database & storage (Phase 2) ---
    # Required, no default: a missing database URL should stop startup, not silently use a guess.
    # SecretStr keeps the password out of logs, reprs and tracebacks.
    database_url: SecretStr
    # The built React app (frontend/dist) to serve at "/", or None to serve the API only.
    frontend_dist: Path | None = None
    # Where original uploaded PDFs are kept. Relative paths resolve against the working directory.
    storage_dir: Path = Path("data/uploads")

    # --- Retrieval (Phase 3) ---
    embedding_provider: EmbeddingProvider = EmbeddingProvider.LOCAL
    embedding_model: str = Field(default="BAAI/bge-small-en-v1.5", min_length=1, max_length=128)
    # On by default: measured +0.07 hit@3 on the evaluation set (ADR 0009), ~0.5 s per search.
    reranker: RerankerProvider = RerankerProvider.LOCAL
    reranker_model: str = Field(default="Xenova/ms-marco-MiniLM-L-6-v2", min_length=1)
    # Downloaded model files (git-ignored). fastembed's own default is the system temp directory,
    # which the OS may clear, forcing a re-download.
    model_cache_dir: Path = Path("data/models")

    # --- Language model (Phase 4) ---
    llm_provider: LLMProvider = LLMProvider.OLLAMA
    llm_model: str = Field(default="qwen3.5:9b", min_length=1)
    ollama_host: str = Field(default="http://localhost:11434", pattern=r"^https?://")
    # Context window requested from Ollama, in tokens. Prompts that fill it are rejected
    # rather than silently truncated. More context needs more memory.
    # 32,768 fits a ~20-page lease in one request (key-term analysis).
    llm_num_ctx: int = Field(default=32768, ge=2048, le=262144)
    # Let reasoning models think before answering: slower, sometimes better.
    llm_think: bool = False
    llm_timeout_seconds: float = Field(default=300.0, gt=0)
    # auto: answer from the whole lease when it fits, else from retrieved chunks (ADR 0009).
    qa_context: Literal["auto", "retrieval", "whole_lease"] = "auto"
    # How many retrieved chunks a question is answered from, when retrieval is used.
    qa_top_k: int = Field(default=8, ge=1, le=20)

    # --- Document upload limits (Phase 1) ---
    max_upload_size_mb: int = Field(default=20, gt=0, le=100)
    max_pages: int = Field(default=100, gt=0, le=2000)

    @property
    def max_upload_bytes(self) -> int:
        return self.max_upload_size_mb * 1024 * 1024

    @field_validator("log_level", mode="before")
    @classmethod
    def _normalise_log_level(cls, value: object) -> object:
        """Accept ``debug`` as well as ``DEBUG``; anything else is validated by the Literal."""
        return value.upper() if isinstance(value, str) else value


@lru_cache
def get_settings() -> Settings:
    """Return the process-wide settings, read once from the environment."""
    return Settings()
