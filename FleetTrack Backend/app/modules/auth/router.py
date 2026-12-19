from fastapi import APIRouter, Response, status

from app.core.config import get_settings
from app.core.security import create_session_token
from app.shared.deps import CurrentUserDep, DbSession

from . import service
from .schemas import ChangePasswordRequest, LoginRequest, LoginResponse, MeResponse

router = APIRouter(prefix="/auth", tags=["Auth"])


def _set_session(response: Response, user) -> int:
    s = get_settings()
    response.set_cookie(
        key=s.session_cookie_name, value=create_session_token(user_id=int(user.userId), stored_password=user.password),
        max_age=s.session_ttl_seconds, httponly=True, secure=s.session_cookie_secure,
        samesite=s.session_cookie_samesite, domain=s.session_cookie_domain, path="/",
    )
    return s.session_ttl_seconds


@router.post("/login", response_model=LoginResponse, summary="Sign in; sets the HttpOnly session cookie")
def login(body: LoginRequest, response: Response, db: DbSession):
    user = service.authenticate(db, body.username, body.password)
    ttl = _set_session(response, user)
    return {"user": service.summary(db, user), "expiresIn": ttl}


@router.post("/logout", status_code=status.HTTP_204_NO_CONTENT, summary="Clear the session cookie")
def logout():
    s = get_settings()
    response = Response(status_code=status.HTTP_204_NO_CONTENT)
    response.delete_cookie(s.session_cookie_name, path="/", domain=s.session_cookie_domain,
                           secure=s.session_cookie_secure, httponly=True, samesite=s.session_cookie_samesite)
    return response


@router.get("/me", response_model=MeResponse, summary="Current user, role and privileges")
def me(user: CurrentUserDep, db: DbSession):
    return service.me(db, user.userId)


@router.post("/change-password", status_code=status.HTTP_204_NO_CONTENT,
             summary="Change password; other sessions end, this one is renewed")
def change_password(body: ChangePasswordRequest, user: CurrentUserDep, db: DbSession, response: Response):
    updated = service.change_password(db, user.userId, body.currentPassword, body.newPassword)
    _set_session(response, updated)
    response.status_code = status.HTTP_204_NO_CONTENT
