"""Keep the save time of each verified count line."""

import sqlalchemy as sa
from alembic import op

revision = "0030_item_count_time"
down_revision = "0029_count_packages"
branch_labels = depends_on = None


def upgrade():
    # Older lines have no verified time. Never use the session start as a guess.
    op.add_column("count_lines", sa.Column("checked_at", sa.DateTime(timezone=True), nullable=True))


def downgrade():
    op.drop_column("count_lines", "checked_at")
