"""Owner-approved, immutable room usage calibration versions."""
from alembic import op
import sqlalchemy as sa
revision="0039_room_usage_config"
down_revision="0038_expected_delivery"
branch_labels=None
depends_on=None
def upgrade():
    op.create_table("room_usage_configurations",
        sa.Column("revision",sa.Integer(),primary_key=True,autoincrement=False),
        sa.Column("enabled",sa.Boolean(),nullable=False),
        sa.Column("location_id",sa.String(36),sa.ForeignKey("locations.id"),nullable=False),
        sa.Column("item_ids",sa.JSON(),nullable=False),
        sa.Column("authorized_by",sa.String(36),sa.ForeignKey("users.id"),nullable=False),
        sa.Column("created_at",sa.DateTime(timezone=True),nullable=False))
def downgrade():
    op.drop_table("room_usage_configurations")
