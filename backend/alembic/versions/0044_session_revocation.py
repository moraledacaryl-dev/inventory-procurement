"""Add exact bearer revocation without changing user roles or existing sessions."""
import time

import sqlalchemy as sa
from alembic import op

revision = "0044_session_revocation"
down_revision = "0043_count_density_verification"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "revoked_session_tokens",
        sa.Column("fingerprint", sa.String(64), primary_key=True),
        sa.Column("expires_at", sa.BigInteger(), nullable=False),
        sa.Column("revoked_at", sa.BigInteger(), nullable=False),
    )
    op.create_index("ix_revoked_session_tokens_expires_at", "revoked_session_tokens", ["expires_at"])


def downgrade():
    if op.get_context().as_sql:
        raise RuntimeError("Offline downgrade cannot verify active session revocations")
    if op.get_bind().execute(sa.text(
        "SELECT COUNT(*) FROM revoked_session_tokens WHERE expires_at >= :now"
    ), {"now": int(time.time())}).scalar_one():
        raise RuntimeError("Preserve active session revocations until expiry")
    op.drop_index("ix_revoked_session_tokens_expires_at", table_name="revoked_session_tokens")
    op.drop_table("revoked_session_tokens")
