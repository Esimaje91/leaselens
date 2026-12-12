"""A ``ChatModel`` wrapper that stores replies on disk, keyed by everything that affects them.

Re-running an evaluation with an unchanged model, prompt and options costs nothing, so metric
changes can be re-scored instantly and only changed configurations call the model. Temperature is
0, so a cached reply is what the model would (nearly) say again.
"""

import hashlib
import json
from pathlib import Path

from leaselens.llm.base import ChatModel, LLMUsage, StructuredResponse, T


class CachingChatModel:
    def __init__(self, inner: ChatModel, cache_dir: Path, *, options: dict[str, object]) -> None:
        """``options``: settings of ``inner`` that change its replies (think, num_ctx...)."""
        self._inner = inner
        self._dir = cache_dir
        self._options = options
        self.last_was_cached = False
        self.hits = 0
        self.misses = 0

    @property
    def model_id(self) -> str:
        return self._inner.model_id

    def check(self) -> str | None:
        return self._inner.check()

    def complete_json(self, *, system: str, user: str, schema: type[T]) -> StructuredResponse[T]:
        key = hashlib.sha256(
            json.dumps(
                {
                    "model": self.model_id,
                    "options": self._options,
                    "system": system,
                    "user": user,
                    "schema": schema.model_json_schema(),
                },
                sort_keys=True,
            ).encode()
        ).hexdigest()
        path = self._dir / key[:2] / f"{key}.json"
        if path.exists():
            stored = json.loads(path.read_text(encoding="utf-8"))
            self.hits += 1
            self.last_was_cached = True
            return StructuredResponse(
                value=schema.model_validate(stored["value"]),
                model=stored["model"],
                usage=LLMUsage(**stored["usage"]),
            )
        response = self._inner.complete_json(system=system, user=user, schema=schema)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(
            json.dumps(
                {
                    "model": response.model,
                    "value": response.value.model_dump(mode="json"),
                    "usage": {
                        "prompt_tokens": response.usage.prompt_tokens,
                        "output_tokens": response.usage.output_tokens,
                        "duration_ms": response.usage.duration_ms,
                    },
                }
            ),
            encoding="utf-8",
        )
        self.misses += 1
        self.last_was_cached = False
        return response
