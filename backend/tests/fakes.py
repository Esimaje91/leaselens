"""Test doubles for the embedding, reranking and language-model interfaces."""

import json
import re
from collections.abc import Sequence
from typing import Any

from leaselens.llm.base import (
    JsonStream,
    LLMOutputError,
    LLMUnavailableError,
    LLMUsage,
    StructuredResponse,
    T,
)
from leaselens.retrieval.embeddings import EmbeddingError, HashingEmbedder
from leaselens.retrieval.rerank import RerankError


class FailingEmbedder(HashingEmbedder):
    """Same model id as ``HashingEmbedder()``, but every call fails (e.g. the model is offline)."""

    def embed_documents(self, texts: Sequence[str]) -> list[list[float]]:
        raise EmbeddingError("The embedding model failed to embed the text.")

    def embed_query(self, text: str) -> list[float]:
        raise EmbeddingError("The embedding model failed to embed the text.")


class WordReranker:
    """Scores a text by whether it contains a given word; makes reranking order predictable."""

    def __init__(self, word: str) -> None:
        self._word = word

    @property
    def model_id(self) -> str:
        return "test/word-reranker"

    def score(self, query: str, texts: Sequence[str]) -> list[float]:
        return [1.0 if self._word in text else 0.0 for text in texts]


class FailingReranker(WordReranker):
    def score(self, query: str, texts: Sequence[str]) -> list[float]:
        raise RerankError("The reranking model failed.")


class ScriptedChatModel:
    """Returns a fixed answer; ``{first_id}`` in statement IDs is replaced by the first sentence ID
    shown in the prompt. Records the prompts it saw."""

    def __init__(self, answer: dict[str, Any], model_id: str = "test/scripted") -> None:
        self._answer = answer
        self._model_id = model_id
        self.prompts: list[str] = []

    @property
    def model_id(self) -> str:
        return self._model_id

    def check(self) -> str | None:
        return None

    def complete_json(self, *, system: str, user: str, schema: type[T]) -> StructuredResponse[T]:
        self.prompts.append(user)
        first_id = re.search(r"\[(\d+\.\d+)\]", user)
        rendered = json.dumps(self._answer).replace(
            "{first_id}", first_id.group(1) if first_id else ""
        )
        return StructuredResponse(
            value=schema.model_validate_json(rendered),
            model=self._model_id,
            usage=LLMUsage(prompt_tokens=123, output_tokens=45, duration_ms=6),
        )


class StreamingScriptedChatModel(ScriptedChatModel):
    """Streams the scripted reply in pieces of ``piece`` characters, like Ollama. Records how many
    pieces were sent and whether the stream was closed."""

    def __init__(self, answer: dict[str, Any], *, piece: int = 7) -> None:
        super().__init__(answer, model_id="test/streaming")
        self._piece = piece
        self.pieces_sent = 0
        self.closed = False

    def stream_json(self, *, system: str, user: str, schema: type[T]) -> JsonStream[T]:
        response = self.complete_json(system=system, user=user, schema=schema)
        text = response.value.model_dump_json()
        try:
            for start in range(0, len(text), self._piece):
                self.pieces_sent += 1
                yield text[start : start + self._piece]
        finally:
            self.closed = True
        return response


class FollowUpChatModel(StreamingScriptedChatModel):
    """Rewrites follow-ups to ``rewrite`` (or fails the rewrite if it is None), and answers
    questions with the scripted answer. Records the system prompt of every request."""

    def __init__(self, answer: dict[str, Any], rewrite: str | None) -> None:
        super().__init__(answer)
        self._rewrite = rewrite
        self.systems: list[str] = []

    def complete_json(self, *, system: str, user: str, schema: type[T]) -> StructuredResponse[T]:
        self.systems.append(system)
        if "question" in schema.model_fields and "statements" not in schema.model_fields:
            self.prompts.append(user)
            if self._rewrite is None:
                raise LLMOutputError("The model's reply did not match the expected format.")
            return StructuredResponse(
                value=schema.model_validate({"question": self._rewrite}),
                model=self.model_id,
                usage=LLMUsage(prompt_tokens=50, output_tokens=10, duration_ms=3),
            )
        return super().complete_json(system=system, user=user, schema=schema)


class FailingChatModel(ScriptedChatModel):
    def check(self) -> str | None:
        return "The local AI (Ollama) isn't running. Open the Ollama app."

    def complete_json(self, *, system: str, user: str, schema: type[T]) -> StructuredResponse[T]:
        raise LLMUnavailableError("Cannot reach the local Ollama server. Start the Ollama app.")


class AnalysisChatModel(ScriptedChatModel):
    """Answers key-term requests as 'stated' citing the first sentence, and flag requests with one
    valid flag plus one misquoting the lease with a legal conclusion (validation drops it)."""

    def __init__(self) -> None:
        super().__init__({}, model_id="test/analysis")

    def complete_json(self, *, system: str, user: str, schema: type[T]) -> StructuredResponse[T]:
        self.prompts.append(user)
        match = re.search(r"\[(\d+\.\d+)\]", user)
        first = match.group(1) if match else "0.0"
        if "flags" in schema.model_fields:
            pays = re.search(r"\[(\d+\.\d+)\] [^\n]*Tenant shall pay", user)
            answer: dict[str, Any] = {
                "flags": [
                    {
                        "category": "deadline_or_penalty",
                        "sentence_id": pays.group(1) if pays else first,
                        "quote": "Tenant shall pay",
                        "who_must_act": "tenant",
                        "topic": "Monthly rent payment",
                        "question_to_ask": "What happens if I pay late?",
                    },
                    {
                        "category": "deadline_or_penalty",
                        "sentence_id": first,
                        "quote": "This clause is illegal",
                        "who_must_act": "tenant",
                        "topic": "Illegal clause",
                        "question_to_ask": "Why?",
                    },
                ]
            }
        else:
            term = {
                "status": "stated",
                "summary": "The lease covers this.",
                "sentence_ids": [first],
            }
            # One term (per-term request) or every term at once (whole-lease request).
            whole_lease = "status" not in schema.model_fields
            answer = dict.fromkeys(schema.model_fields, term) if whole_lease else term
        return StructuredResponse(
            value=schema.model_validate(answer),
            model=self.model_id,
            usage=LLMUsage(prompt_tokens=100, output_tokens=10, duration_ms=1),
        )
