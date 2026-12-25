"""The language model. Change provider with three environment variables."""

from functools import lru_cache
from typing import Any

import openai
from langchain_openai import ChatOpenAI

from app.config import get_settings

# OpenRouter refuses a request that might cost more than the credit left, so an open-ended reply can
# block other chats on a small balance. Thinking counts too; the longest seen is about 3,000 tokens.
MAX_REPLY_TOKENS = 6000


class ModelNotConfigured(Exception):
    pass


def _client(base_url: str, api_key: str, model: str) -> ChatOpenAI:
    return ChatOpenAI(
        base_url=base_url,
        api_key=api_key,
        model=model,
        temperature=0,
        max_tokens=MAX_REPLY_TOKENS,
        stream_usage=True,
        timeout=60,
        max_retries=3,
    )


@lru_cache
def get_model() -> Any:
    """The model, with the backup key behind it if there is one.

    The switch happens per request and only before a reply starts, so no reply is ever half one
    model and half another. Tools run between requests, so none runs twice.
    """
    s = get_settings()
    if not (s.llm_api_key and s.llm_model):
        raise ModelNotConfigured("Set LLM_API_KEY and LLM_MODEL")
    main = _client(s.llm_base_url, s.llm_api_key, s.llm_model)
    if not s.llm_fallback_api_key:
        return main
    backup = _client(
        s.llm_fallback_base_url or s.llm_base_url,
        s.llm_fallback_api_key,
        s.llm_fallback_model or s.llm_model,
    )
    return main.with_fallbacks([backup], exceptions_to_handle=(openai.APIError,))


def out_of_credit(error: BaseException) -> bool:
    """Whether the provider refused for lack of credit, however deeply the error is wrapped."""
    if isinstance(error, BaseExceptionGroup):
        return any(out_of_credit(e) for e in error.exceptions)
    return isinstance(error, openai.APIStatusError) and error.status_code == 402
