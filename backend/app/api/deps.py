"""Shared request dependencies."""

from collections.abc import AsyncIterator
from typing import Annotated

from fastapi import Depends, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.db import session_scope
from app.enums import ErrorCode
from app.errors import TwiggyError
from app.models import User
from app.security import rate_limiter, user_from_token


async def _session() -> AsyncIterator[AsyncSession]:
    async with session_scope() as session:
        yield session


# scope="function": commit before the response goes out, so a client never sees a success early.
Session = Annotated[AsyncSession, Depends(_session, scope="function")]
_bearer = HTTPBearer(auto_error=False)


async def _current_user(
    session: Session, credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(_bearer)]
) -> User:
    if credentials is None:
        raise TwiggyError(ErrorCode.UNAUTHENTICATED, "Send 'Authorization: Bearer <token>'")
    return await user_from_token(session, credentials.credentials)


CurrentUser = Annotated[User, Depends(_current_user)]


def _client_ip(request: Request) -> str:
    return request.client.host if request.client else "unknown"


def limit_auth(request: Request) -> None:
    rate_limiter.check(f"auth:{_client_ip(request)}", get_settings().auth_requests_per_minute)


def limit_chat(user: CurrentUser) -> None:
    rate_limiter.check(f"chat:{user.id}", get_settings().chats_per_minute)


def limit_group_joins(request: Request) -> None:
    rate_limiter.check(f"join:{_client_ip(request)}", get_settings().group_joins_per_minute)


def limit_eval_tokens(request: Request) -> None:
    rate_limiter.check(f"eval:{_client_ip(request)}", get_settings().eval_tokens_per_minute)
