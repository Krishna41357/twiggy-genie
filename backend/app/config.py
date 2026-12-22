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
