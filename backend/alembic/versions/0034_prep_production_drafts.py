"""Link one non-posting Production draft to each reviewed prep record."""
import sqlalchemy as sa
from alembic import op

revision = "0034_prep_production_drafts"
down_revision = "0033_prep_corrections"
branch_labels = depends_on = None


def upgrade():
    op.create_table("prep_production_drafts",
                    sa.Column("observation_id", sa.String(36), sa.ForeignKey("prep_review_receipts.observation_id"), primary_key=True),
                    sa.Column("created_by", sa.String(36), sa.ForeignKey("users.id"), nullable=False),
                    sa.Column("creator", sa.String(150), nullable=False),
                    sa.Column("created_at", sa.DateTime(timezone=True), nullable=False))


def downgrade():
    op.drop_table("prep_production_drafts")
