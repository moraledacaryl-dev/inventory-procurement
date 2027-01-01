from fastapi import Cookie, Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import select
from sqlalchemy.orm import Session
from app.core.roles import has_permission
from app.core.security import decode_access_token
from app.db.session import get_db
from app.models.user import User
from app.services.session_revocation import is_revoked

SESSION_COOKIE_NAME = "inventory_session"
bearer = HTTPBearer(auto_error=False)


def get_request_token(
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer),
    session_token: str | None = Cookie(default=None, alias=SESSION_COOKIE_NAME),
) -> str:
    # Preserve existing bearer precedence; never accept a body-selected token.
    token = credentials.credentials if credentials else session_token
    if not token:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Authentication required")
    return token


def get_session_claims(
    token: str = Depends(get_request_token), db: Session = Depends(get_db),
) -> dict:
    try:
        payload = decode_access_token(token)
    except ValueError:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid or expired session")
    if is_revoked(db, token):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Session signed out; sign in again")
    return payload


def get_authenticated_user(payload: dict = Depends(get_session_claims), db: Session = Depends(get_db)) -> User:
    user = db.scalar(select(User).where(User.id == payload.get("sub")))
    if not user or not user.is_active:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Inactive or missing user")
    if payload.get("session_version", 0) != user.session_version:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Session expired; sign in again")
    return user


def get_current_user(user: User = Depends(get_authenticated_user)) -> User:
    if user.password_change_required:
        raise HTTPException(status_code=403, detail={"code": "PASSWORD_CHANGE_REQUIRED", "message": "Set your own password before using Inventory."})
    return user


def require_permission(permission: str):
    def dependency(user: User = Depends(get_current_user)) -> User:
        if not has_permission(user.role, permission):
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Insufficient permission")
        return user
    return dependency
