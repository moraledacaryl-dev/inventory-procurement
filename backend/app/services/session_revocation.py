"""Local Inventory session revocation, separate from role/password changes."""
from hashlib import sha256
from time import time

from sqlalchemy import delete, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.models.user import RevokedSessionToken


PURGE_LIMIT = 256


def token_fingerprint(token: str) -> str:
    return sha256(token.encode("utf-8")).hexdigest()


def is_revoked(db: Session, token: str) -> bool:
    return db.get(RevokedSessionToken, token_fingerprint(token)) is not None


def purge_expired(db: Session, *, now: int) -> int:
    """Bound cleanup per logout; no changes during authenticated read calls."""
    expired = db.scalars(select(RevokedSessionToken.fingerprint).where(
        RevokedSessionToken.expires_at < now,
    ).order_by(RevokedSessionToken.expires_at, RevokedSessionToken.fingerprint).limit(PURGE_LIMIT)).all()
    if expired:
        db.execute(delete(RevokedSessionToken).where(RevokedSessionToken.fingerprint.in_(expired)))
    return len(expired)


def revoke_session_token(db: Session, token: str, *, expires_at: int, actor_id: str) -> None:
    """Revoke only the selected signed token before reporting success."""
    now = int(time())
    fingerprint = token_fingerprint(token)
    purge_expired(db, now=now)
    if db.get(RevokedSessionToken, fingerprint) is None:
        try:
            with db.begin_nested():
                db.add(RevokedSessionToken(fingerprint=fingerprint, expires_at=expires_at, revoked_at=now))
                db.flush()
                from app.services.controls import add_audit
                add_audit(db, actor_user_id=actor_id, action="user.session_signed_out",
                          entity_type="user", entity_id=actor_id, details={})
                db.flush()
        except IntegrityError:
            # Concurrent duplicate logout may already have inserted exactly
            # this fingerprint. Do not hide any unrelated database failure.
            if db.get(RevokedSessionToken, fingerprint) is None:
                raise
    db.commit()
