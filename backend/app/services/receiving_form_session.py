"""Render-time binding for high-risk receiving cookie mutations.

The opaque context is not an authentication credential: the current existing
session still has to authenticate and pass its ordinary role/location checks.
"""
from hashlib import sha256
from re import fullmatch
from hmac import compare_digest, new

from fastapi import Depends, Header, HTTPException
from fastapi.security import HTTPAuthorizationCredentials

from app.api.deps import bearer, get_request_token, get_session_claims
from app.core.config import settings

FORM_SESSION_HEADER = "X-Inventory-Form-Session"


def _binding(domain: bytes, value: str) -> str:
    return new(settings.jwt_secret.encode("utf-8"), domain + b"\x00" + value.encode("utf-8"), sha256).hexdigest()


def receiving_form_context(token: str, actor_id: str) -> dict[str, str]:
    return {
        "session": _binding(b"inventory-receiving-form-session-v1", token),
        "actor": _binding(b"inventory-receiving-form-actor-v1", actor_id),
    }


def require_receiving_form_session(
    expected: str | None = Header(default=None, alias=FORM_SESSION_HEADER),
    token: str = Depends(get_request_token),
    claims: dict = Depends(get_session_claims),
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer),
):
    # Explicit bearer-only API clients already select their own immutable
    # credential, rather than implicitly inheriting the browser's new cookie.
    if credentials is not None and expected is None:
        return
    actual = receiving_form_context(token, claims["sub"])["session"]
    if expected is None or fullmatch(r"[0-9a-f]{64}", expected) is None or not compare_digest(expected, actual):
        raise HTTPException(409, detail={
            "code": "FORM_SESSION_CHANGED",
            "message": "Sign-in changed or the form is out of date. Refresh the receiving workspace and review the draft before posting.",
        })
