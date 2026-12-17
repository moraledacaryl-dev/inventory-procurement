"""Add reusable location-scoped count package measurements."""
import sqlalchemy as sa
from alembic import op

revision = "0029_count_packages"
down_revision = "0028_kitchen_playbook"
branch_labels = depends_on = None


def upgrade():
    op.create_table(
        "count_package_profiles",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("item_id", sa.String(36), sa.ForeignKey("items.id"), nullable=False),
        sa.Column("location_id", sa.String(36), sa.ForeignKey("locations.id"), nullable=False),
        sa.Column("package_label", sa.String(80), nullable=False),
        sa.Column("label_key", sa.String(240), nullable=False),
        sa.Column("full_gross_g", sa.Numeric(12, 4)),
        sa.Column("label_net_quantity", sa.Numeric(12, 4)),
        sa.Column("label_net_unit", sa.String(2)),
        sa.Column("label_net_weight_g", sa.Numeric(12, 4)),
        sa.Column("empty_tare_g", sa.Numeric(12, 4)),
        sa.Column("density_g_per_ml", sa.Numeric(10, 6)),
        sa.Column("created_by_user_id", sa.String(36), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("source_count_id", sa.String(36), sa.ForeignKey("count_sessions.id"), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("item_id", "location_id", "label_key", name="uq_count_package_identity"),
    )


def downgrade():
    op.drop_table("count_package_profiles")
