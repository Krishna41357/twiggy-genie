"""Users and profiles."""

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.enums import ErrorCode
from app.errors import TwiggyError
from app.models import Cart, Profile, User
from app.schemas import EvalProfile, ProfileInput, ProfileOut, split_allergens
from app.security import hash_password, verify_password


def _apply(profile: Profile, data: ProfileInput) -> None:
    profile.diet = data.diet
    profile.allergens, profile.other_allergens = split_allergens(data.allergens)
    profile.city = data.city
    profile.address = data.address
    profile.lat, profile.lng = data.lat, data.lng
    profile.default_budget = data.default_budget


async def _create(session: AsyncSession, user: User, data: ProfileInput) -> User:
    user.profile = Profile()
    _apply(user.profile, data)
    session.add(user)
    try:
        await session.flush()
    except IntegrityError:
        raise TwiggyError(ErrorCode.EMAIL_TAKEN, "That email is already registered") from None
    session.add(Cart(user_id=user.id))
    await session.flush()
    return user


async def sign_up(session: AsyncSession, email: str, password: str, data: ProfileInput) -> User:
    user = User(email=email.lower(), password_hash=hash_password(password))
    return await _create(session, user, data)


async def log_in(session: AsyncSession, email: str, password: str) -> User:
    user = await session.scalar(select(User).where(User.email == email.lower()))
    if not verify_password(password, user.password_hash if user else None):
        raise TwiggyError(ErrorCode.BAD_CREDENTIALS, "Wrong email or password")
    return user


async def log_out_everywhere(session: AsyncSession, user: User) -> None:
    user.token_version += 1
    await session.flush()


async def create_eval_user(session: AsyncSession, data: EvalProfile) -> User:
    profile = ProfileInput(
        diet=data.diet, allergens=data.allergens, city=data.city, default_budget=data.budget
    )
    return await _create(session, User(is_eval=True), profile)


async def update_profile(session: AsyncSession, user: User, data: ProfileInput) -> ProfileOut:
    _apply(user.profile, data)
    await session.flush()
    return profile_out(user.profile)


def profile_out(profile: Profile) -> ProfileOut:
    return ProfileOut.model_validate(profile, from_attributes=True)
