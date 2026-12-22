"""Require password rotation for newly issued staff credentials without touching existing accounts."""
import sqlalchemy as sa
from alembic import op

revision = "0037_password_change_required"
down_revision = "0034_prep_production_drafts"
branch_labels = depends_on = None

def upgrade():
    op.add_column("users", sa.Column("password_change_required", sa.Boolean(), nullable=False, server_default=sa.false()))
    op.add_column("users", sa.Column("session_version", sa.Integer(), nullable=False, server_default="0"))

def downgrade():
    op.drop_column("users", "session_version")
    op.drop_column("users", "password_change_required")
