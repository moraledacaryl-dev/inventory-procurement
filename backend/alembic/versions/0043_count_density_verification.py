"""Require explicit supervisor verification of future manual density conversions."""
import sqlalchemy as sa
from alembic import op

revision = "0043_count_density_verification"
down_revision = "0042_request_departments"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("count_package_profiles", sa.Column("density_verified_at", sa.DateTime(timezone=True), nullable=True))
    if op.get_context().dialect.name == "sqlite":
        # SQLite supports adding a nullable inline reference without reflection
        # or rebuilding the existing profile table (also works in offline SQL).
        op.execute("ALTER TABLE count_package_profiles ADD COLUMN density_verified_by_user_id VARCHAR(36) CONSTRAINT fk_count_density_verifier REFERENCES users (id)")
    else:
        op.add_column("count_package_profiles", sa.Column("density_verified_by_user_id", sa.String(36), nullable=True))
        op.create_foreign_key("fk_count_density_verifier", "count_package_profiles", "users",
                              ["density_verified_by_user_id"], ["id"])


def downgrade():
    if op.get_context().as_sql:
        raise RuntimeError("Offline downgrade cannot verify preserved density evidence")
    if op.get_bind().execute(
        sa.text("SELECT COUNT(*) FROM count_package_profiles WHERE density_verified_at IS NOT NULL OR density_verified_by_user_id IS NOT NULL")
    ).scalar_one():
        raise RuntimeError("Preserve verified density evidence; use corrective migration")
    if op.get_context().dialect.name != "sqlite":
        op.drop_constraint("fk_count_density_verifier", "count_package_profiles", type_="foreignkey")
    # SQLite's inline reference disappears with its nullable column.
    op.drop_column("count_package_profiles", "density_verified_by_user_id")
    op.drop_column("count_package_profiles", "density_verified_at")
