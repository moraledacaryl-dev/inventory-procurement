"""Require explicit supervisor verification of future manual density conversions."""
import sqlalchemy as sa
from alembic import op

revision = "0043_count_density_verification"
down_revision = "0042_request_departments"
branch_labels = None
depends_on = None


def upgrade():
    with op.batch_alter_table("count_package_profiles") as batch:
        batch.add_column(sa.Column("density_verified_at", sa.DateTime(timezone=True), nullable=True))
        batch.add_column(sa.Column("density_verified_by_user_id", sa.String(36), nullable=True))
        batch.create_foreign_key("fk_count_density_verifier", "users", ["density_verified_by_user_id"], ["id"])


def downgrade():
    if not op.get_context().as_sql and op.get_bind().execute(
        sa.text("SELECT COUNT(*) FROM count_package_profiles WHERE density_verified_at IS NOT NULL")
    ).scalar_one():
        raise RuntimeError("Preserve verified density evidence; use corrective migration")
    with op.batch_alter_table("count_package_profiles") as batch:
        batch.drop_constraint("fk_count_density_verifier", type_="foreignkey")
        batch.drop_column("density_verified_by_user_id")
        batch.drop_column("density_verified_at")
