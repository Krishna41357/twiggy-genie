"""Passwords, tokens and the one function that turns a token into a user."""

import time
from collections import defaultdict, deque
from datetime import timedelta

import jwt
from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerifyMismatchError
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.enums import ErrorCode
from app.errors import TwiggyError
from app.models import User, utcnow

ALGORITHM = "HS256"
ISSUER = "twiggy"
AUDIENCE = "twiggy-api"

_hasher = PasswordHasher()
# Checked when the email is unknown, so a login takes equally long either way.
_DUMMY_HASH = _hasher.hash("no-such-user")


def hash_password(password: str) -> str:
    return _hasher.hash(password)


def verify_password(password: str, password_hash: str | None) -> bool:
    try:
        _hasher.verify(password_hash or _DUMMY_HASH, password)
    except (VerifyMismatchError, InvalidHashError):
        return False
    return password_hash is not None


def issue_token(user: User) -> str:
    settings = get_settings()
    hours = settings.eval_token_hours if user.is_eval else settings.login_token_hours
    now = utcnow()
    return jwt.encode(
        {
            "sub": user.id,
            "ver": user.token_version,
            "iss": ISSUER,
            "aud": AUDIENCE,
            "iat": now,
            "exp": now + timedelta(hours=hours),
        },
        settings.jwt_secret,
        algorithm=ALGORITHM,
    )


async def user_from_token(session: AsyncSession, token: str) -> User:
    """Verify signature, expiry, issuer, audience and revocation. REST and MCP both use this."""
    unauthenticated = TwiggyError(ErrorCode.UNAUTHENTICATED, "Missing, invalid or expired token")
    try:
        claims = jwt.decode(
            token,
            get_settings().jwt_secret,
            algorithms=[ALGORITHM],
            issuer=ISSUER,
            audience=AUDIENCE,
            options={"require": ["sub", "ver", "exp"]},
        )
    except jwt.PyJWTError:
        raise unauthenticated from None
    user = await session.get(User, claims["sub"])
    if user is None or user.token_version != claims["ver"]:
        raise unauthenticated
    return user


class RateLimiter:
    """Sliding one-minute window per key. In memory, so it counts per server process."""

    def __init__(self) -> None:
        self._hits: dict[str, deque[float]] = defaultdict(deque)

    def check(self, key: str, limit: int) -> None:
        now = time.monotonic()
        if len(self._hits) > 10_000:
            self._hits.clear()  # bound the memory a flood of addresses can take
        hits = self._hits[key]
        while hits and hits[0] <= now - 60:
            hits.popleft()
        if len(hits) >= limit:
            raise TwiggyError(ErrorCode.RATE_LIMITED, "Too many requests. Try again in a minute.")
        hits.append(now)


rate_limiter = RateLimiter()
