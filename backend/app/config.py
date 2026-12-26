"""Settings, read from environment variables or backend/.env."""

from functools import lru_cache
from typing import Self
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from pydantic import field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

DEV_SECRET = "dev-only-secret-change-me-in-production"  # noqa: S105


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    environment: str = "development"
    database_url: str = "postgresql+asyncpg://twiggy:twiggy@localhost:5432/twiggy"

    jwt_secret: str = DEV_SECRET
    login_token_hours: int = 12
    eval_token_hours: int = 24
    cors_origins: list[str] = ["http://localhost:5173", "http://localhost:6274"]
    # Per client IP. The eval limit is generous because the test harness makes one user per task.
    auth_requests_per_minute: int = 20
    eval_tokens_per_minute: int = 120

    # Delivery ETA = prep_minutes + distance / rider speed.
    rider_speed_kmph: float = 25.0

    # Guardrails
    high_value_limit: int = 2000
    confirmation_ttl_seconds: int = 300
    # The dataset README makes `is_open` the rule. Turn this on to also apply `open_hours` (IST).
    enforce_open_hours: bool = False

    # Genie's model: any OpenAI-compatible endpoint (Groq, OpenRouter, OpenAI and so on).
    llm_base_url: str = "https://openrouter.ai/api/v1"
    llm_api_key: str = ""
    llm_model: str = ""
    # Used when the first key fails, for example out of credit. It needs its own credit, so another
    # account or provider. The URL and model default to the ones above.
    llm_fallback_api_key: str = ""
    llm_fallback_base_url: str = ""
    llm_fallback_model: str = ""
    # USD per million tokens, for the cost figures. Zero for a free tier.
    llm_price_in: float = 0
    llm_price_out: float = 0
    # Genie reaches the tools over HTTP like any other client. Defaults to this same server.
    mcp_url: str = "http://127.0.0.1:8000/mcp"
    chats_per_minute: int = 20

    group_order_hours: int = 3
    group_joins_per_minute: int = 30  # per client IP

    # Weather for the suggestions at the start of a chat. An empty URL turns it off.
    weather_url: str = "https://api.open-meteo.com/v1/forecast"
    weather_timeout_seconds: float = 2

    # Seconds after placing at which the simulator reaches each status.
    sim_accepted_after: float = 20
    sim_preparing_after: float = 90
    sim_out_for_delivery_after: float = 150
    sim_delivered_after: float = 240
    sim_tick_seconds: float = 2
    sim_background: bool = True

    @field_validator("database_url")
    @classmethod
    def _use_asyncpg(cls, url: str) -> str:
        """Accept the plain URL that Neon or Render hands out and adapt it for asyncpg."""
        parts = urlsplit(url)
        query = dict(parse_qsl(parts.query))
        if sslmode := query.pop("sslmode", None):
            query["ssl"] = sslmode
        query.pop("channel_binding", None)
        return urlunsplit(("postgresql+asyncpg", parts.netloc, parts.path, urlencode(query), ""))

    @property
    def psycopg_url(self) -> str:
        """The same database for LangGraph's checkpointer, which uses psycopg."""
        url = self.database_url.replace("postgresql+asyncpg", "postgresql", 1)
        return url.replace("?ssl=", "?sslmode=").replace("&ssl=", "&sslmode=")

    @model_validator(mode="after")
    def _check(self) -> Self:
        if self.environment == "production" and (
            self.jwt_secret == DEV_SECRET or len(self.jwt_secret) < 32
        ):
            raise ValueError(
                "JWT_SECRET must be set to at least 32 random characters in production"
            )
        steps = [
            0,
            self.sim_accepted_after,
            self.sim_preparing_after,
            self.sim_out_for_delivery_after,
            self.sim_delivered_after,
        ]
        if steps != sorted(steps):
            raise ValueError("Simulator timings must increase from ACCEPTED to DELIVERED")
        return self


@lru_cache
def get_settings() -> Settings:
    return Settings()
