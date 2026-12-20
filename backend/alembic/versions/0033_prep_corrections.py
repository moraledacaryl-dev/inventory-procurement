"""Log one correction request and one immutable revision per prep source."""
import sqlalchemy as sa
from alembic import op

revision = "0033_prep_corrections"
down_revision = "0032_prep_review_receipts"
branch_labels = depends_on = None


def upgrade():
    op.create_table("prep_correction_requests",
                    sa.Column("observation_id", sa.String(36), sa.ForeignKey("prep_observations.id"), primary_key=True),
                    sa.Column("requested_by", sa.String(36), sa.ForeignKey("users.id"), nullable=False),
                    sa.Column("requester", sa.String(150), nullable=False),
                    sa.Column("requested_at", sa.DateTime(timezone=True), nullable=False),
                    sa.Column("reason", sa.String(500), nullable=False))
    op.create_table("prep_correction_revisions",
                    sa.Column("observation_id", sa.String(36), sa.ForeignKey("prep_correction_requests.observation_id"), primary_key=True),
                    sa.Column("submitted_by", sa.String(36), sa.ForeignKey("users.id"), nullable=False),
                    sa.Column("submitter", sa.String(150), nullable=False),
                    sa.Column("submitted_at", sa.DateTime(timezone=True), nullable=False),
                    sa.Column("payload", sa.JSON(), nullable=False))


def downgrade():
    op.drop_table("prep_correction_revisions")
    op.drop_table("prep_correction_requests")
