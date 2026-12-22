"""Owner-reviewed kitchen reference changes."""
import sqlalchemy as sa
from alembic import op

revision = "0035_recipe_change_proposals"
down_revision = "0034_prep_production_drafts"
branch_labels = depends_on = None

def upgrade():
    op.create_table("recipe_change_proposals",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("code", sa.String(12), nullable=False),
        sa.Column("creator_id", sa.String(36), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("creator_label", sa.String(200), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("base_digest", sa.String(64), nullable=False),
        sa.Column("before", sa.JSON, nullable=False),
        sa.Column("after", sa.JSON, nullable=False),
        sa.Column("reason", sa.Text, nullable=False),
        sa.Column("status", sa.String(20), nullable=False),
        sa.Column("reviewer_id", sa.String(36), sa.ForeignKey("users.id"), nullable=True),
        sa.Column("reviewer_label", sa.String(200), nullable=True),
        sa.Column("reviewed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("review_reason", sa.Text, nullable=True))
    op.create_index("ix_recipe_change_proposals_creator_id", "recipe_change_proposals", ["creator_id"])

def downgrade():
    op.drop_table("recipe_change_proposals")
