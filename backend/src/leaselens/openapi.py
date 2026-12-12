"""Write the API's OpenAPI description to a file, for generating the frontend's TypeScript types.

    uv run python -m leaselens.openapi ../frontend/openapi.json

Builds the app with placeholder settings (no database connection or model is used).
"""

import json
import sys
from pathlib import Path

from pydantic import SecretStr

from leaselens.core.config import EmbeddingProvider, LLMProvider, RerankerProvider, Settings
from leaselens.main import create_app


def main(path: str) -> None:
    settings = Settings(
        _env_file=None,
        database_url=SecretStr("postgresql+psycopg://unused@localhost/unused"),
        embedding_provider=EmbeddingProvider.NONE,
        llm_provider=LLMProvider.NONE,
        reranker=RerankerProvider.NONE,
        log_level="WARNING",
    )
    schema = create_app(settings).openapi()
    Path(path).write_text(json.dumps(schema, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(f"wrote {path}")


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else "openapi.json")
