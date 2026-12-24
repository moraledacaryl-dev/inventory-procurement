"""Explicit non-financial supply-request department membership only."""
import sqlalchemy as sa
from alembic import op

revision = "0042_request_departments"
down_revision = "0041_operations_stock_requests"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "request_department_assignments",
        sa.Column("item_id", sa.String(36), sa.ForeignKey("items.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("department", sa.String(32), primary_key=True),
        sa.CheckConstraint("department IN ('Housekeeping', 'Kitchen', 'Cafe', 'Bar')", name="ck_request_department"),
    )


def downgrade():
    if not op.get_context().as_sql and op.get_bind().execute(sa.text("SELECT COUNT(*) FROM request_department_assignments")).scalar_one():
        raise RuntimeError("Preserve existing supply request classifications; use a corrective migration")
    op.drop_table("request_department_assignments")
