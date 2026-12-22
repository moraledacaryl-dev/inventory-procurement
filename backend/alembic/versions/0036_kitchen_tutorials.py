"""Owner-assigned tutorials and playback progress."""
import sqlalchemy as sa
from alembic import op

revision = "0036_kitchen_tutorials"
down_revision = "0035_recipe_change_proposals"
branch_labels = depends_on = None

def upgrade():
    op.create_table("kitchen_tutorials",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("title", sa.String(160), nullable=False),
        sa.Column("youtube_id", sa.String(11), nullable=False),
        sa.Column("duration", sa.Integer(), nullable=False),
        sa.Column("created_by", sa.String(36), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("active", sa.Boolean(), nullable=False))
    op.create_table("tutorial_assignments",
        sa.Column("tutorial_id", sa.String(36), sa.ForeignKey("kitchen_tutorials.id"), primary_key=True),
        sa.Column("user_id", sa.String(36), sa.ForeignKey("users.id"), primary_key=True),
        sa.Column("ranges", sa.JSON(), nullable=False),
        sa.Column("resume", sa.Integer(), nullable=False),
        sa.Column("completed_at", sa.DateTime(timezone=True)),
        sa.Column("last_seen", sa.DateTime(timezone=True)))

def downgrade():
    op.drop_table("tutorial_assignments")
    op.drop_table("kitchen_tutorials")
