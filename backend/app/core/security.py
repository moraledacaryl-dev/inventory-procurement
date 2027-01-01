from datetime import datetime, timedelta, timezone
from uuid import uuid4
from jose import JWTError, jwt
from passlib.context import CryptContext
from app.core.config import settings

pwd_context = CryptContext(schemes=["pbkdf2_sha256"], deprecated="auto")
ALGORITHM = "HS256"

def hash_password(password: str) -> str:
    return pwd_context.hash(password)

def verify_password(password: str, password_hash: str) -> bool:
    return pwd_context.verify(password, password_hash)

def create_access_token(subject: str, role: str, session_version: int = 0) -> str:
    now = datetime.now(timezone.utc)
    payload = {"sub": subject, "role": role, "session_version": session_version, "iat": now, "jti": uuid4().hex, "exp": now + timedelta(minutes=settings.access_token_minutes)}
    return jwt.encode(payload, settings.jwt_secret, algorithm=ALGORITHM)

def decode_access_token(token: str) -> dict:
    try:
        payload = jwt.decode(token, settings.jwt_secret, algorithms=[ALGORITHM], options={"require_exp": True, "require_sub": True})
        if type(payload.get("exp")) is not int or not isinstance(payload.get("sub"), str) or not payload["sub"]:
            raise ValueError("Invalid session claims")
        return payload
    except JWTError as exc:
        raise ValueError("Invalid or expired access token") from exc
