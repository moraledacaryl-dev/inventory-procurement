"""Count observations and independent entry attribution; no stock changes."""
from alembic import op
import sqlalchemy as sa

revision = "0026_count_exceptions"
down_revision = "0025_rejected_delivery_followup"
branch_labels = None
depends_on = None


def upgrade():
    if op.get_context().dialect.name == "sqlite":
        op.execute("ALTER TABLE count_lines ADD COLUMN counted_by_user_id VARCHAR(36) REFERENCES users(id)")
    else:
        op.add_column("count_lines", sa.Column("counted_by_user_id", sa.String(36), sa.ForeignKey("users.id", name="fk_count_line_operator"), nullable=True))
    op.create_table(
        "count_exceptions",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("count_session_id", sa.String(36), sa.ForeignKey("count_sessions.id"), nullable=False),
        sa.Column("request_key", sa.String(80), nullable=False),
        sa.Column("item_name", sa.String(180), nullable=False),
        sa.Column("category", sa.String(120), nullable=False),
        sa.Column("brand_pack", sa.String(180), nullable=False),
        sa.Column("observed_unit", sa.String(80), nullable=False),
        sa.Column("count_note", sa.String(500), nullable=False),
        sa.Column("status", sa.String(30), nullable=False),
        sa.Column("resolved_item_id", sa.String(36), sa.ForeignKey("items.id")),
        sa.Column("resolution_note", sa.String(500)),
        sa.Column("created_by_user_id", sa.String(36), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("resolved_by_user_id", sa.String(36), sa.ForeignKey("users.id")),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("count_session_id", "request_key", name="uq_count_exception_request"),
    )
    op.create_index("ix_count_exceptions_count_session_id", "count_exceptions", ["count_session_id"])


def downgrade():
    op.drop_table("count_exceptions")
    if op.get_context().dialect.name == "sqlite":
        with op.batch_alter_table("count_lines") as batch:
            batch.drop_column("counted_by_user_id")
    else:
        op.drop_constraint("fk_count_line_operator", "count_lines", type_="foreignkey")
        op.drop_column("count_lines", "counted_by_user_id")
