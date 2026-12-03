from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import AuthenticationError, ConflictError
from app.core.security import hash_password, verify_password
from app.models import User

# Pre-computed hash so login timing does not reveal whether an email exists.
_DUMMY_HASH = hash_password("not-a-real-password")


async def register_user(session: AsyncSession, *, email: str, password: str, display_name: str) -> User:
    existing = await session.scalar(select(User).where(User.email == email))
    if existing:
        raise ConflictError("An account with this email already exists")
    user = User(email=email, password_hash=hash_password(password), display_name=display_name)
    session.add(user)
    try:
        await session.commit()
    except IntegrityError as exc:  # concurrent registration
        await session.rollback()
        raise ConflictError("An account with this email already exists") from exc
    return user


async def authenticate(session: AsyncSession, *, email: str, password: str) -> User:
    user = await session.scalar(select(User).where(User.email == email))
    ok = verify_password(password, user.password_hash if user else _DUMMY_HASH)
    if not user or not ok:
        raise AuthenticationError("Invalid email or password")
    return user


async def change_password(session: AsyncSession, user: User, current: str, new: str) -> None:
    if not verify_password(current, user.password_hash):
        raise AuthenticationError("Current password is incorrect")
    user.password_hash = hash_password(new)
    await session.commit()
