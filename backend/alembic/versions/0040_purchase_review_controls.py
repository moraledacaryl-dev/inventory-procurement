"""Reviewed staff purchase stock, cross-source order/parcel reservation and discrepancy review."""
import sqlalchemy as sa
from alembic import op
revision='0040_purchase_review_controls'
down_revision='0039_room_usage_config'
branch_labels=None
depends_on=None

def upgrade():
    op.add_column('expected_deliveries',sa.Column('payment_evidence_pending',sa.Boolean(),nullable=False,server_default=sa.false()))
    op.add_column('expected_delivery_lines',sa.Column('refund_hold_quantity',sa.Numeric(18,4),nullable=False,server_default='0'))
    op.add_column('purchase_orders',sa.Column('external_order_reference',sa.String(120),nullable=True))
    op.create_table('supplier_source_references',sa.Column('id',sa.String(36),primary_key=True),sa.Column('supplier_id',sa.String(36),sa.ForeignKey('suppliers.id'),nullable=False),sa.Column('reference_kind',sa.String(20),nullable=False),sa.Column('normalized_reference',sa.String(240),nullable=False),sa.Column('source_kind',sa.String(40),nullable=False),sa.Column('source_id',sa.String(36),nullable=False),sa.Column('created_at',sa.DateTime(timezone=True),nullable=False),sa.UniqueConstraint('supplier_id','reference_kind','normalized_reference',name='uq_supplier_source_reference'))
    op.create_table('staff_purchase_stock_postings',sa.Column('id',sa.String(36),primary_key=True),sa.Column('operations_purchase_id',sa.Integer,nullable=False,unique=True),sa.Column('source_event_id',sa.String(120),nullable=False,unique=True),sa.Column('source_fingerprint',sa.String(64),nullable=False),sa.Column('source_paid',sa.Boolean,nullable=False),sa.Column('source_actual_amount',sa.Numeric(18,2),nullable=False),sa.Column('supplier_id',sa.String(36),sa.ForeignKey('suppliers.id'),nullable=False),sa.Column('supplier_document_reference',sa.String(120),nullable=False),sa.Column('location_id',sa.String(36),sa.ForeignKey('locations.id'),nullable=False),sa.Column('owner_id',sa.String(36),sa.ForeignKey('users.id'),nullable=False),sa.Column('stock_document_id',sa.String(36),sa.ForeignKey('stock_documents.id'),nullable=False,unique=True),sa.Column('idempotency_key',sa.String(100),nullable=False,unique=True),sa.Column('request_fingerprint',sa.String(64),nullable=False),sa.Column('allocation_note',sa.Text,nullable=True),sa.Column('posted_at',sa.DateTime(timezone=True),nullable=False))
    op.create_table('staff_purchase_stock_lines',sa.Column('id',sa.String(36),primary_key=True),sa.Column('posting_id',sa.String(36),sa.ForeignKey('staff_purchase_stock_postings.id'),nullable=False),sa.Column('item_id',sa.String(36),sa.ForeignKey('items.id'),nullable=False),sa.Column('accepted_quantity',sa.Numeric(18,4),nullable=False),sa.Column('rejected_quantity',sa.Numeric(18,4),nullable=False),sa.Column('unit_cost',sa.Numeric(18,4),nullable=False),sa.Column('rejection_reason',sa.String(240),nullable=True),sa.UniqueConstraint('posting_id','item_id',name='uq_staff_purchase_stock_item'))
    op.create_table('expected_delivery_discrepancy_reviews',sa.Column('id',sa.String(36),primary_key=True),sa.Column('receipt_line_id',sa.String(36),sa.ForeignKey('expected_delivery_receipt_lines.id'),nullable=False),sa.Column('delivery_id',sa.String(36),sa.ForeignKey('expected_deliveries.id'),nullable=False),sa.Column('action',sa.String(35),nullable=False),sa.Column('quantity',sa.Numeric(18,4),nullable=False),sa.Column('refund_amount',sa.Numeric(18,2),nullable=True),sa.Column('refund_reference',sa.String(180),nullable=True),sa.Column('evidence',sa.Text,nullable=False),sa.Column('note',sa.Text,nullable=False),sa.Column('status',sa.String(32),nullable=False),sa.Column('owner_id',sa.String(36),sa.ForeignKey('users.id'),nullable=False),sa.Column('stock_document_id',sa.String(36),sa.ForeignKey('stock_documents.id'),nullable=True,unique=True),sa.Column('idempotency_key',sa.String(100),nullable=False,unique=True),sa.Column('fingerprint',sa.String(64),nullable=False),sa.Column('created_at',sa.DateTime(timezone=True),nullable=False))

def downgrade():
    # Financial and stock evidence must never disappear on rollback.
    if op.get_context().as_sql:raise RuntimeError('Offline downgrade cannot verify purchase review evidence; use a new forward migration')
    conn=op.get_bind()
    queries=("SELECT COUNT(*) FROM expected_delivery_discrepancy_reviews","SELECT COUNT(*) FROM staff_purchase_stock_postings","SELECT COUNT(*) FROM staff_purchase_stock_lines","SELECT COUNT(*) FROM supplier_source_references","SELECT COUNT(*) FROM purchase_orders WHERE external_order_reference IS NOT NULL","SELECT COUNT(*) FROM expected_delivery_lines WHERE refund_hold_quantity<>0","SELECT COUNT(*) FROM expected_deliveries WHERE payment_evidence_pending=true")
    if any(conn.execute(sa.text(q)).scalar_one()>0 for q in queries):raise RuntimeError('Cannot downgrade: purchase review, supplier reference, refund hold or pending payment evidence exists. Preserve records and use a forward corrective migration.')
    for name in ('expected_delivery_discrepancy_reviews','staff_purchase_stock_lines','staff_purchase_stock_postings','supplier_source_references'):op.drop_table(name)
    op.drop_column('purchase_orders','external_order_reference')
    op.drop_column('expected_delivery_lines','refund_hold_quantity')
    op.drop_column('expected_deliveries','payment_evidence_pending')
