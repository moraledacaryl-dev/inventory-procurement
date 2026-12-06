"""Store a private kitchen reading edition, independent of production recipes."""
import sqlalchemy as sa
from alembic import op

revision = "0028_kitchen_playbook"
down_revision = "0027_material_graph"
branch_labels = depends_on = None
depends_on = None


def upgrade():
    op.create_table(
        "kitchen_playbooks",
        sa.Column("id", sa.Integer(), autoincrement=False, primary_key=True),
        sa.Column("edition", sa.String(60), nullable=False),
        sa.Column("payload", sa.JSON(), nullable=False),
    )


def downgrade():
    op.drop_table("kitchen_playbooks")
