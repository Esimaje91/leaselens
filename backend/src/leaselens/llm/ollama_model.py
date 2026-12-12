"""A ``ChatModel`` served by a local Ollama server.

Ollama constrains generation to the JSON schema we pass as ``format``, so the reply parses; we
still validate it with Pydantic, because a reply cut off by the length limit is invalid JSON.

The context-length trap: if a prompt is longer than ``num_ctx``, Ollama silently drops the start
of it. We set ``num_ctx`` explicitly and treat a prompt that fills it as an error instead of
answering from a truncated lease.
"""

import json
import logging
import time
from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any

import httpx
import ollama
from pydantic import BaseModel, ValidationError

from leaselens.llm.base import (
    JsonStream,
    LLMOutputError,
    LLMUnavailableError,
    LLMUsage,
    StructuredResponse,
    T,
)

logger = logging.getLogger(__name__)


class OllamaChatModel:
    def __init__(
        self,
        model: str,
        *,
        host: str = "http://localhost:11434",
        num_ctx: int = 32768,
        think: bool | str = False,
        timeout_seconds: float = 300.0,
        keep_alive: str = "10m",
        client: Any = None,
    ) -> None:
        """``think``: whether a reasoning model thinks before answering (``True``/``False``,
        or a level such as ``"low"`` for models that support levels). ``client`` replaces the
        Ollama client in tests."""
        self._model = model
        self._num_ctx = num_ctx
        self._think = think
        self._keep_alive = keep_alive
        self._client = client or ollama.Client(host=host, timeout=timeout_seconds)
        self._check_client = client or ollama.Client(host=host, timeout=2.0)

    @property
    def model_id(self) -> str:
        return self._model

    def check(self) -> str | None:
        try:
            available = {m.model for m in self._check_client.list().models}
        except (ConnectionError, httpx.HTTPError, ollama.ResponseError):
            return "The local AI (Ollama) isn't running. Open the Ollama app."
        if self._model not in available:
            return f"The AI model isn't downloaded yet. Run: ollama pull {self._model}"
        return None

    def complete_json(self, *, system: str, user: str, schema: type[T]) -> StructuredResponse[T]:
        started = time.perf_counter()
        with self._errors():
            response = self._client.chat(**self._request(system, schema, user))
        return self._finish(
            schema,
            response.message.content or "",
            prompt_tokens=response.prompt_eval_count or 0,
            output_tokens=response.eval_count or 0,
            done_reason=response.done_reason,
            started=started,
        )

    def stream_json(self, *, system: str, user: str, schema: type[T]) -> JsonStream[T]:
        started = time.perf_counter()
        parts: list[str] = []
        last: Any = None
        chunks: Any = None
        try:
            with self._errors():
                chunks = self._client.chat(**self._request(system, schema, user), stream=True)
                for chunk in chunks:
                    last = chunk
                    if delta := chunk.message.content:
                        parts.append(delta)
                        yield delta
        finally:
            if chunks is not None and hasattr(chunks, "close"):
                chunks.close()  # closes the HTTP stream, which makes Ollama stop generating
        return self._finish(
            schema,
            "".join(parts),
            prompt_tokens=(last.prompt_eval_count if last else 0) or 0,
            output_tokens=(last.eval_count if last else 0) or 0,
            done_reason=last.done_reason if last else None,
            started=started,
        )

    def _request(self, system: str, schema: type[BaseModel], user: str) -> dict[str, Any]:
        json_schema = schema.model_json_schema()
        return {
            "model": self._model,
            "messages": [
                # Ollama recommends also stating the schema in the prompt to ground the reply.
                {
                    "role": "system",
                    "content": f"{system}\n\nReply with JSON matching this schema:\n"
                    f"{json.dumps(json_schema)}",
                },
                {"role": "user", "content": user},
            ],
            "format": json_schema,
            "think": self._think,
            "options": {"temperature": 0, "num_ctx": self._num_ctx},
            "keep_alive": self._keep_alive,
        }

    @contextmanager
    def _errors(self) -> Iterator[None]:
        """Ollama client errors as LLMUnavailableError."""
        try:
            yield
        except ConnectionError as exc:
            raise LLMUnavailableError(
                "Cannot reach the local Ollama server. Start the Ollama app and try again."
            ) from exc
        except ollama.ResponseError as exc:
            if exc.status_code == 404:
                raise LLMUnavailableError(
                    f"The model {self._model!r} is not downloaded. Run: ollama pull {self._model}"
                ) from exc
            raise LLMUnavailableError(f"Ollama returned an error ({exc.status_code}).") from exc
        except httpx.TimeoutException as exc:
            raise LLMUnavailableError("The local model did not answer in time.") from exc

    def _finish(
        self,
        schema: type[T],
        content: str,
        *,
        prompt_tokens: int,
        output_tokens: int,
        done_reason: str | None,
        started: float,
    ) -> StructuredResponse[T]:
        usage = LLMUsage(
            prompt_tokens=prompt_tokens,
            output_tokens=output_tokens,
            duration_ms=round((time.perf_counter() - started) * 1000),
        )
        logger.info(
            "LLM %s: %d prompt tokens, %d output tokens, %d ms",
            self._model,
            usage.prompt_tokens,
            usage.output_tokens,
            usage.duration_ms,
        )
        if usage.prompt_tokens >= self._num_ctx:
            raise LLMOutputError(
                f"The prompt ({usage.prompt_tokens} tokens) filled the model's context window "
                f"({self._num_ctx}); Ollama would have truncated it. Raise LEASELENS_LLM_NUM_CTX."
            )
        if done_reason == "length":
            raise LLMOutputError("The model's reply was cut off by the length limit.")
        try:
            value = schema.model_validate_json(content)
        except ValidationError as exc:
            raise LLMOutputError("The model's reply did not match the expected format.") from exc
        return StructuredResponse(value=value, model=self._model, usage=usage)
