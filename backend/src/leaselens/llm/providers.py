"""Build the configured chat model from settings."""

from leaselens.core.config import LLMProvider, Settings
from leaselens.llm.base import ChatModel
from leaselens.llm.ollama_model import OllamaChatModel


def build_chat_model(settings: Settings) -> ChatModel | None:
    """``None`` means the language model is switched off."""
    match settings.llm_provider:
        case LLMProvider.OLLAMA:
            return OllamaChatModel(
                settings.llm_model,
                host=settings.ollama_host,
                num_ctx=settings.llm_num_ctx,
                think=settings.llm_think,
                timeout_seconds=settings.llm_timeout_seconds,
            )
        case LLMProvider.NONE:
            return None
