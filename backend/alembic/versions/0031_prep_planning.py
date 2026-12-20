"""Add non-posting preparation baselines and observations."""
import sqlalchemy as sa
from alembic import op

revision = "0031_prep_planning"
down_revision = "0030_item_count_time"
branch_labels = depends_on = None


def upgrade():
    op.create_table("prep_baselines",
                    sa.Column("code", sa.String(60), primary_key=True),
                    sa.Column("edition", sa.String(60), nullable=False),
                    sa.Column("payload", sa.JSON(), nullable=False))
    op.create_table("prep_observations",
                    sa.Column("id", sa.String(36), primary_key=True),
                    sa.Column("code", sa.String(60), nullable=False),
                    sa.Column("edition", sa.String(60), nullable=False),
                    sa.Column("user_id", sa.String(36), sa.ForeignKey("users.id"), nullable=False),
                    sa.Column("location_id", sa.String(36), sa.ForeignKey("locations.id"), nullable=False),
                    sa.Column("batch_key", sa.String(60), nullable=False),
                    sa.Column("actor", sa.String(150), nullable=False),
                    sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
                    sa.Column("payload", sa.JSON(), nullable=False),
                    sa.UniqueConstraint("location_id", "batch_key", name="uq_prep_location_batch"))
    op.create_index("ix_prep_observations_code_created", "prep_observations", ["code", "created_at"])


def downgrade():
    op.drop_table("prep_observations")
    op.drop_table("prep_baselines")
