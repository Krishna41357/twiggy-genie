"""The language model. Change provider with three environment variables."""

from functools import lru_cache

from langchain_core.language_models import BaseChatModel
from langchain_openai import ChatOpenAI

from app.config import get_settings

# OpenRouter refuses a request that might cost more than the credit left, so an open-ended reply can
# block other chats on a small balance. Thinking counts too; the longest seen is about 3,000 tokens.
MAX_REPLY_TOKENS = 6000


class ModelNotConfigured(Exception):
    pass


@lru_cache
def get_model() -> BaseChatModel:
    settings = get_settings()
    if not (settings.llm_api_key and settings.llm_model):
        raise ModelNotConfigured("Set LLM_API_KEY and LLM_MODEL")
    return ChatOpenAI(
        base_url=settings.llm_base_url,
        api_key=settings.llm_api_key,
        model=settings.llm_model,
        temperature=0,
        max_tokens=MAX_REPLY_TOKENS,
        stream_usage=True,
        timeout=60,
        max_retries=3,
    )
