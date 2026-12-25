"""Sign-up, login, profile and the test-token endpoint."""

from fastapi import APIRouter, Depends

from app.api.deps import CurrentUser, Session, limit_auth, limit_eval_tokens
from app.config import get_settings
from app.schemas import EvalProfile, LoginInput, ProfileInput, ProfileOut, SignupInput, TokenOut
from app.security import issue_token, rate_limiter
from app.services import accounts

router = APIRouter(prefix="/api", tags=["accounts"])


@router.post("/auth/signup", status_code=201, dependencies=[Depends(limit_auth)])
async def sign_up(body: SignupInput, session: Session) -> TokenOut:
    user = await accounts.sign_up(session, body.email, body.password, body.profile)
    return TokenOut(token=issue_token(user))


@router.post("/auth/login", dependencies=[Depends(limit_auth)])
async def log_in(body: LoginInput, session: Session) -> TokenOut:
    # Per account too: an address in a header can be faked, so the limit above isn't enough.
    rate_limiter.check(f"login:{body.email.lower()}", get_settings().auth_requests_per_minute)
    return TokenOut(token=issue_token(await accounts.log_in(session, body.email, body.password)))


@router.post("/auth/logout", status_code=204)
async def log_out(user: CurrentUser, session: Session) -> None:
    """Revokes every token this user holds."""
    await accounts.log_out_everywhere(session, user)


@router.get("/me/profile")
async def get_profile(user: CurrentUser) -> ProfileOut:
    return accounts.profile_out(user.profile)


@router.put("/me/profile")
async def put_profile(body: ProfileInput, user: CurrentUser, session: Session) -> ProfileOut:
    return await accounts.update_profile(session, user, body)


@router.post("/eval/token", tags=["eval"], dependencies=[Depends(limit_eval_tokens)])
async def eval_token(body: EvalProfile, session: Session) -> TokenOut:
    """Create a fresh throwaway user with this profile. The token works on /mcp and /api."""
    return TokenOut(token=issue_token(await accounts.create_eval_user(session, body)))
