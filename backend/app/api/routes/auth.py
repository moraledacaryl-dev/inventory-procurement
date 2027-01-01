from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from sqlalchemy import func, select
from sqlalchemy.orm import Session
from app.api.deps import SESSION_COOKIE_NAME, get_authenticated_user, get_request_token, get_session_claims
from app.core.config import settings
from app.core.roles import accessible_modules, permissions_for_role
from app.core.security import create_access_token, verify_password, hash_password
from app.db.session import get_db
from app.models.user import User
from app.services.session_revocation import revoke_session_token
from app.schemas.auth import LoginRequest, LoginResponse, SessionUserOut, PasswordChangeRequest

router = APIRouter(prefix="/auth", tags=["auth"])


def _set_session_cookie(response: Response, token: str) -> None:
    response.set_cookie(
        key=SESSION_COOKIE_NAME,
        value=token,
        max_age=settings.access_token_minutes * 60,
        expires=settings.access_token_minutes * 60,
        path="/",
        secure=settings.app_env.lower() == "production",
        httponly=True,
        samesite="lax",
    )


@router.post("/login", response_model=LoginResponse)
def login(payload: LoginRequest, response: Response, db: Session = Depends(get_db)):
    normalized_email = payload.email.strip().lower()
    user = db.scalar(select(User).where(func.lower(User.email) == normalized_email))
    if not user or not user.is_active or not verify_password(payload.password, user.password_hash):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid credentials")
    token = create_access_token(user.id, user.role, user.session_version)
    _set_session_cookie(response, token)
    return LoginResponse(access_token=token, user=user)


@router.post("/logout", status_code=status.HTTP_204_NO_CONTENT)
def logout(request: Request, response: Response,
           token: str = Depends(get_request_token),
           claims: dict = Depends(get_session_claims),
           actor: User = Depends(get_authenticated_user),
           db: Session = Depends(get_db)):
    # Authentication selects the caller's exact token. A different independent
    # browser cookie must not be deleted when an explicit bearer is signed out.
    revoke_session_token(db, token, expires_at=claims["exp"], actor_id=actor.id)
    if request.cookies.get(SESSION_COOKIE_NAME) == token:
        response.delete_cookie(
            key=SESSION_COOKIE_NAME,
            path="/",
            secure=settings.app_env.lower() == "production",
            httponly=True,
            samesite="lax",
        )


@router.get("/me", response_model=SessionUserOut)
def me(user: User = Depends(get_authenticated_user), claims: dict = Depends(get_session_claims)):
    return SessionUserOut(
        id=user.id,
        email=user.email,
        full_name=user.full_name,
        role=user.role,
        password_change_required=user.password_change_required,
        offline_valid_until=0 if user.password_change_required else int(claims["exp"]),
        permissions=[] if user.password_change_required else permissions_for_role(user.role),
        accessible_modules=[] if user.password_change_required else accessible_modules(user.role),
    )


@router.post("/change-password", response_model=LoginResponse)
def change_password(payload: PasswordChangeRequest, response: Response,
                    actor: User = Depends(get_authenticated_user), db: Session = Depends(get_db)):
    user = db.scalar(select(User).where(User.id == actor.id).with_for_update().execution_options(populate_existing=True))
    current, new = payload.current_password.get_secret_value(), payload.new_password.get_secret_value()
    if not (8 <= len(current) <= 128 and 12 <= len(new) <= 128):
        raise HTTPException(422, "Use a new password of 12 to 128 characters.")
    if not user or not user.is_active or not verify_password(current, user.password_hash):
        raise HTTPException(400, "Current password is incorrect.")
    if new == current:
        raise HTTPException(422, "Choose a password different from the temporary password.")
    user.password_hash = hash_password(new)
    user.password_change_required = False
    user.session_version += 1
    from app.services.controls import add_audit
    add_audit(db, actor_user_id=user.id, action="user.password_changed", entity_type="user", entity_id=user.id, details={})
    db.commit()
    token = create_access_token(user.id, user.role, user.session_version)
    _set_session_cookie(response, token)
    return LoginResponse(access_token=token, user=user)
