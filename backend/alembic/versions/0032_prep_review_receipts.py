"""Keep a scoped non-posting review receipt for each prep observation."""
import sqlalchemy as sa
from alembic import op

revision = "0032_prep_review_receipts"
down_revision = "0031_prep_planning"
branch_labels = depends_on = None


def upgrade():
    op.create_table(
        "prep_review_receipts",
        sa.Column("observation_id", sa.String(36), sa.ForeignKey("prep_observations.id"), primary_key=True),
        sa.Column("reviewer_id", sa.String(36), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("reviewer", sa.String(150), nullable=False),
        sa.Column("reviewed_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("note", sa.String(500), nullable=False),
    )


def downgrade():
    op.drop_table("prep_review_receipts")
