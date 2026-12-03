from typing import Annotated

from fastapi import Depends, Request
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.errors import AuthenticationError, ForbiddenError
from app.core.security import decode_access_token
from app.db.session import get_session
from app.models import User

SessionDep = Annotated[AsyncSession, Depends(get_session)]
_SAFE_METHODS = {"GET", "HEAD", "OPTIONS"}


async def get_current_user(request: Request, session: SessionDep) -> User:
    s = get_settings()
    token: str | None = None
    via_cookie = False
    auth = request.headers.get("authorization", "")
    if auth.lower().startswith("bearer "):
        token = auth[7:].strip()
    elif request.cookies.get(s.cookie_name):
        token = request.cookies[s.cookie_name]
        via_cookie = True
    if not token:
        raise AuthenticationError("Not authenticated")
    # CSRF defence for cookie sessions: SameSite=Lax cookie + required custom header on unsafe methods.
    if via_cookie and request.method not in _SAFE_METHODS and request.headers.get("x-requested-with") != "devmind":
        raise ForbiddenError("Missing CSRF header")
    user_id = decode_access_token(token)
    user = await session.get(User, user_id)
    if user is None:
        raise AuthenticationError("Account no longer exists")
    return user


CurrentUser = Annotated[User, Depends(get_current_user)]
