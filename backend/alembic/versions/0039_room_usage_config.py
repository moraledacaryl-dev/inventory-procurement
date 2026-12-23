"""Owner-approved, immutable room usage calibration versions."""
from alembic import op, context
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
    if context.is_offline_mode():
        raise RuntimeError("Room usage downgrade requires online database inspection; preserve all audit records.")
    connection=op.get_bind()
    if connection.dialect.name=="postgresql":
        connection.execute(sa.text("LOCK TABLE room_usage_configurations IN ACCESS EXCLUSIVE MODE"))
    if connection.execute(sa.text("SELECT 1 FROM room_usage_configurations LIMIT 1")).first() is not None:
        raise RuntimeError("Cannot downgrade room usage: room_usage_configurations contains records or audit metadata. Preserve the database and use a forward fix.")
    op.drop_table("room_usage_configurations")
