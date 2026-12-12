"""Test doubles for the embedding, reranking and language-model interfaces."""

import json
import re
from collections.abc import Sequence
from typing import Any

from leaselens.llm.base import LLMUnavailableError, LLMUsage, StructuredResponse, T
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


class FailingChatModel(ScriptedChatModel):
    def check(self) -> str | None:
        return "The local AI (Ollama) isn't running. Open the Ollama app."

    def complete_json(self, *, system: str, user: str, schema: type[T]) -> StructuredResponse[T]:
        raise LLMUnavailableError("Cannot reach the local Ollama server. Start the Ollama app.")


class AnalysisChatModel(ScriptedChatModel):
    """Answers key-term requests as 'stated' citing the first sentence, and flag requests with one
    valid flag plus one stating a legal conclusion (which validation must drop)."""

    def __init__(self) -> None:
        super().__init__({}, model_id="test/analysis")

    def complete_json(self, *, system: str, user: str, schema: type[T]) -> StructuredResponse[T]:
        self.prompts.append(user)
        match = re.search(r"\[(\d+\.\d+)\]", user)
        first = match.group(1) if match else "0.0"
        if "flags" in schema.model_fields:
            answer: dict[str, Any] = {
                "flags": [
                    {
                        "category": "deadline_or_penalty",
                        "sentence_ids": [first],
                        "reason": "A deadline applies.",
                        "question_to_ask": "What happens if I miss it?",
                    },
                    {
                        "category": "one_sided",
                        "sentence_ids": [first],
                        "reason": "This clause is illegal.",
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
