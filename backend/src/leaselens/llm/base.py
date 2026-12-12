"""The interface every language-model provider implements, and its errors."""

from dataclasses import dataclass
from typing import Generic, Protocol, TypeVar

from pydantic import BaseModel

from leaselens.core.exceptions import LeaseLensError

T = TypeVar("T", bound=BaseModel)


class LLMUnavailableError(LeaseLensError):
    """The model can't be reached or loaded (server not running, model not downloaded,
    timeout). Retrying later may work."""

    status_code = 503
    code = "llm_unavailable"


class LLMOutputError(LeaseLensError):
    """The model answered, but not usably: cut off, or not matching the requested schema."""

    status_code = 502
    code = "llm_bad_output"


@dataclass(frozen=True, slots=True)
class LLMUsage:
    prompt_tokens: int
    output_tokens: int
    duration_ms: int


@dataclass(frozen=True, slots=True)
class StructuredResponse(Generic[T]):
    value: T
    model: str
    usage: LLMUsage


class ChatModel(Protocol):
    @property
    def model_id(self) -> str: ...

    def check(self) -> str | None:
        """Quick readiness check: None if the model can answer, otherwise what's wrong, in words
        a user can act on. Must return within a couple of seconds."""
        ...

    def complete_json(self, *, system: str, user: str, schema: type[T]) -> StructuredResponse[T]:
        """Ask the model for a reply that validates as ``schema``.

        Raises:
            LLMUnavailableError: the model could not be reached or did not answer in time.
            LLMOutputError: the reply was truncated or does not validate.
        """
        ...
