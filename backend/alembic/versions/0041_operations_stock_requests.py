"""Narrow named Operations requisition requester and explicit owner store grant."""
import sqlalchemy as sa
from alembic import op
revision='0041_operations_stock_requests'
down_revision='0040_purchase_review_controls'
branch_labels=None
depends_on=None

def upgrade():
    op.create_table('operations_stock_request_grants',sa.Column('id',sa.String(36),primary_key=True),sa.Column('operations_user_id',sa.Integer(),nullable=False),sa.Column('location_id',sa.String(36),sa.ForeignKey('locations.id'),nullable=False),sa.Column('department_name',sa.String(100),nullable=False),sa.Column('display_name',sa.String(120),nullable=False),sa.Column('enabled',sa.Boolean(),nullable=False),sa.Column('revision',sa.Integer(),nullable=False),sa.Column('updated_by_user_id',sa.String(36),sa.ForeignKey('users.id'),nullable=False),sa.Column('updated_at',sa.DateTime(timezone=True),nullable=False),sa.UniqueConstraint('operations_user_id','location_id',name='uq_ops_stock_request_grant'))
    op.create_index('ix_operations_stock_request_grants_operations_user_id','operations_stock_request_grants',['operations_user_id'])
    op.create_index('ix_operations_stock_request_grants_location_id','operations_stock_request_grants',['location_id'])
    with op.batch_alter_table('purchase_requisitions') as b:
        b.add_column(sa.Column('operations_requester_id',sa.Integer(),nullable=True))
        b.add_column(sa.Column('operations_requester_name',sa.String(120),nullable=True))
        b.add_column(sa.Column('operations_grant_revision',sa.Integer(),nullable=True))
        b.alter_column('requested_by_user_id',existing_type=sa.String(36),nullable=True)
        b.create_check_constraint('ck_pr_named_requester','(requested_by_user_id IS NOT NULL AND operations_requester_id IS NULL AND operations_requester_name IS NULL AND operations_grant_revision IS NULL) OR (requested_by_user_id IS NULL AND operations_requester_id IS NOT NULL AND operations_requester_name IS NOT NULL AND operations_grant_revision IS NOT NULL)')
        b.create_index('ix_purchase_requisitions_operations_requester_id',['operations_requester_id'])

def downgrade():
    if op.get_context().as_sql:raise RuntimeError('Offline downgrade cannot verify external request evidence')
    c=op.get_bind()
    if c.execute(sa.text('SELECT COUNT(*) FROM purchase_requisitions WHERE operations_requester_id IS NOT NULL')).scalar_one() or c.execute(sa.text('SELECT COUNT(*) FROM operations_stock_request_grants')).scalar_one():raise RuntimeError('Preserve named staff request/grant records; use a corrective forward migration')
    with op.batch_alter_table('purchase_requisitions') as b:
        b.drop_index('ix_purchase_requisitions_operations_requester_id')
        b.drop_constraint('ck_pr_named_requester',type_='check')
        b.alter_column('requested_by_user_id',existing_type=sa.String(36),nullable=False)
        for k in ('operations_grant_revision','operations_requester_name','operations_requester_id'):b.drop_column(k)
    op.drop_table('operations_stock_request_grants')
