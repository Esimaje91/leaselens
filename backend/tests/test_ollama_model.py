"""Unit tests for the Ollama chat model, with a stub in place of the Ollama client."""

from types import SimpleNamespace
from typing import Any

import httpx
import ollama
import pytest
from pydantic import BaseModel

from leaselens.core.config import LLMProvider, Settings
from leaselens.llm.base import LLMOutputError, LLMUnavailableError
from leaselens.llm.ollama_model import OllamaChatModel
from leaselens.llm.providers import build_chat_model


class Reply(BaseModel):
    answer: str


def _response(content: str, *, prompt_tokens: int = 100, done_reason: str = "stop") -> Any:
    return SimpleNamespace(
        message=SimpleNamespace(content=content),
        prompt_eval_count=prompt_tokens,
        eval_count=20,
        done_reason=done_reason,
    )


class StubClient:
    def __init__(self, result: Any) -> None:
        self.result = result
        self.calls: list[dict[str, Any]] = []

    def chat(self, **kwargs: Any) -> Any:
        self.calls.append(kwargs)
        if isinstance(self.result, Exception):
            raise self.result
        return self.result


def _model(result: Any, **kwargs: Any) -> tuple[OllamaChatModel, StubClient]:
    client = StubClient(result)
    return OllamaChatModel("qwen3.5:9b", num_ctx=4096, client=client, **kwargs), client


def test_sends_schema_options_and_parses_the_reply() -> None:
    model, client = _model(_response('{"answer": "yes"}'), think="low")

    result = model.complete_json(system="Be brief.", user="Q?", schema=Reply)

    assert result.value == Reply(answer="yes")
    assert result.model == "qwen3.5:9b"
    assert (result.usage.prompt_tokens, result.usage.output_tokens) == (100, 20)
    [call] = client.calls
    assert call["format"] == Reply.model_json_schema()
    assert call["think"] == "low"
    assert call["options"] == {"temperature": 0, "num_ctx": 4096}
    assert call["messages"][0]["content"].startswith("Be brief.\n\nReply with JSON")
    assert call["messages"][1] == {"role": "user", "content": "Q?"}


@pytest.mark.parametrize(
    ("error", "message"),
    [
        (ConnectionError("refused"), "Start the Ollama app"),
        (ollama.ResponseError("model not found", 404), "ollama pull qwen3.5:9b"),
        (ollama.ResponseError("boom", 500), r"Ollama returned an error \(500\)"),
        (httpx.ReadTimeout("slow"), "did not answer in time"),
    ],
)
def test_failures_become_llm_unavailable(error: Exception, message: str) -> None:
    model, _ = _model(error)

    with pytest.raises(LLMUnavailableError, match=message) as excinfo:
        model.complete_json(system="", user="", schema=Reply)
    assert excinfo.value.__cause__ is error


def test_a_prompt_that_fills_the_context_is_rejected_not_truncated() -> None:
    model, _ = _model(_response('{"answer": "x"}', prompt_tokens=4096))

    with pytest.raises(LLMOutputError, match="filled the model's context window"):
        model.complete_json(system="", user="", schema=Reply)


@pytest.mark.parametrize(
    ("response", "message"),
    [
        (_response('{"answer": "cut', done_reason="length"), "cut off"),
        (_response('{"wrong": 1}'), "did not match"),
    ],
)
def test_unusable_replies_are_rejected(response: Any, message: str) -> None:
    model, _ = _model(response)

    with pytest.raises(LLMOutputError, match=message):
        model.complete_json(system="", user="", schema=Reply)


def test_provider_follows_settings() -> None:
    def settings(**kw: Any) -> Settings:
        return Settings(_env_file=None, database_url="postgresql://x", **kw)  # type: ignore[arg-type]

    assert build_chat_model(settings(llm_provider=LLMProvider.NONE)) is None
    model = build_chat_model(settings(llm_model="gpt-oss:20b"))
    assert isinstance(model, OllamaChatModel)
    assert model.model_id == "gpt-oss:20b"


class ListingClient(StubClient):
    def __init__(self, models: list[str] | Exception) -> None:
        super().__init__(None)
        self.models = models

    def list(self) -> Any:
        if isinstance(self.models, Exception):
            raise self.models
        return SimpleNamespace(models=[SimpleNamespace(model=m) for m in self.models])


@pytest.mark.parametrize(
    ("models", "expected"),
    [
        (["qwen3.5:9b", "gemma4:26b"], None),
        (["gemma4:26b"], "The AI model isn't downloaded yet. Run: ollama pull qwen3.5:9b"),
        (ConnectionError("refused"), "The local AI (Ollama) isn't running. Open the Ollama app."),
    ],
)
def test_check_reports_what_is_wrong(models: list[str] | Exception, expected: str | None) -> None:
    model = OllamaChatModel("qwen3.5:9b", client=ListingClient(models))

    assert model.check() == expected
