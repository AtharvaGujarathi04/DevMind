from fastapi import APIRouter, Depends, Response, status

from app.api.deps import CurrentUser, SessionDep
from app.core.config import get_settings
from app.core.rate_limit import rate_limit
from app.core.security import create_access_token
from app.schemas.auth import AuthResponse, LoginRequest, PasswordChange, ProfileUpdate, RegisterRequest, UserOut
from app.services import auth as auth_service

router = APIRouter(prefix="/auth", tags=["auth"])
_auth_limit = Depends(rate_limit("auth", "rate_limit_auth_per_minute"))


def _set_cookie(response: Response, token: str) -> None:
    s = get_settings()
    response.set_cookie(
        s.cookie_name,
        token,
        max_age=s.access_token_expire_minutes * 60,
        httponly=True,
        secure=s.cookie_secure,
        samesite="lax",
        path="/",
    )


@router.post("/register", response_model=AuthResponse, status_code=status.HTTP_201_CREATED, dependencies=[_auth_limit])
async def register(body: RegisterRequest, response: Response, session: SessionDep) -> AuthResponse:
    user = await auth_service.register_user(
        session, email=body.email, password=body.password, display_name=body.display_name
    )
    token = create_access_token(user.id)
    _set_cookie(response, token)
    return AuthResponse(user=UserOut.model_validate(user), access_token=token)


@router.post("/login", response_model=AuthResponse, dependencies=[_auth_limit])
async def login(body: LoginRequest, response: Response, session: SessionDep) -> AuthResponse:
    user = await auth_service.authenticate(session, email=body.email, password=body.password)
    token = create_access_token(user.id)
    _set_cookie(response, token)
    return AuthResponse(user=UserOut.model_validate(user), access_token=token)


@router.post("/logout", status_code=status.HTTP_204_NO_CONTENT)
async def logout(response: Response) -> None:
    response.delete_cookie(get_settings().cookie_name, path="/")


@router.get("/me", response_model=UserOut)
async def me(user: CurrentUser) -> UserOut:
    return UserOut.model_validate(user)


@router.patch("/me", response_model=UserOut)
async def update_profile(body: ProfileUpdate, user: CurrentUser, session: SessionDep) -> UserOut:
    user.display_name = body.display_name.strip()
    await session.commit()
    return UserOut.model_validate(user)


@router.post("/change-password", status_code=status.HTTP_204_NO_CONTENT, dependencies=[_auth_limit])
async def change_password(body: PasswordChange, user: CurrentUser, session: SessionDep) -> None:
    await auth_service.change_password(session, user, body.current_password, body.new_password)
