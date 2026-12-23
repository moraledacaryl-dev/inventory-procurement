from datetime import datetime
from decimal import Decimal
from sqlalchemy import String, Integer, DateTime, Numeric, ForeignKey, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column
from app.db.base import Base
from app.models.inventory import uid, utcnow

class ExpectedDelivery(Base):
    __tablename__='expected_deliveries'
    __table_args__=(UniqueConstraint('supplier_id','order_reference',name='uq_expected_supplier_order'),)
    id:Mapped[str]=mapped_column(String(36),primary_key=True,default=uid)
    supplier_id:Mapped[str]=mapped_column(ForeignKey('suppliers.id'))
    order_reference:Mapped[str]=mapped_column(String(120))
    location_id:Mapped[str]=mapped_column(ForeignKey('locations.id'))
    authorized_by:Mapped[str]=mapped_column(ForeignKey('users.id'))
    receiver_id:Mapped[int]=mapped_column(Integer,index=True)
    receiver_grant_revision:Mapped[int]=mapped_column(Integer)
    revision:Mapped[int]=mapped_column(Integer,default=1)
    payment_mode:Mapped[str]=mapped_column(String(20),default='prepaid')
    payment_evidence_pending:Mapped[bool]=mapped_column(default=False,server_default='false')
    cod_amount_due:Mapped[Decimal|None]=mapped_column(Numeric(18,4),nullable=True)
    payment_reference:Mapped[str|None]=mapped_column(String(180),nullable=True)
    payment_evidence:Mapped[str|None]=mapped_column(Text,nullable=True)
    currency:Mapped[str]=mapped_column(String(3),default='PHP')
    status:Mapped[str]=mapped_column(String(20),default='expected')
    authorized_at:Mapped[datetime]=mapped_column(DateTime(timezone=True),default=utcnow)

class ExpectedDeliveryLine(Base):
    __tablename__='expected_delivery_lines'
    __table_args__=(UniqueConstraint('delivery_id','item_id',name='uq_expected_delivery_item'),)
    id:Mapped[str]=mapped_column(String(36),primary_key=True,default=uid)
    delivery_id:Mapped[str]=mapped_column(ForeignKey('expected_deliveries.id'),index=True)
    item_id:Mapped[str]=mapped_column(ForeignKey('items.id'))
    quantity:Mapped[Decimal]=mapped_column(Numeric(18,4))
    unit_cost:Mapped[Decimal]=mapped_column(Numeric(18,4))
    accepted_quantity:Mapped[Decimal]=mapped_column(Numeric(18,4),default=0)
    refund_hold_quantity:Mapped[Decimal]=mapped_column(Numeric(18,4),default=0,server_default="0")

class ExpectedDeliveryReceipt(Base):
    __tablename__='expected_delivery_receipts'
    __table_args__=(UniqueConstraint('delivery_id','parcel_reference',name='uq_expected_delivery_parcel'),)
    id:Mapped[str]=mapped_column(String(36),primary_key=True,default=uid)
    delivery_id:Mapped[str]=mapped_column(ForeignKey('expected_deliveries.id'))
    parcel_reference:Mapped[str]=mapped_column(String(120))
    idempotency_key:Mapped[str]=mapped_column(String(100),unique=True)
    fingerprint:Mapped[str]=mapped_column(String(64))
    receiver_id:Mapped[int]=mapped_column(Integer)
    receiver_name:Mapped[str]=mapped_column(String(180))
    grant_revision:Mapped[int]=mapped_column(Integer)
    authorization_revision:Mapped[int]=mapped_column(Integer)
    stock_document_id:Mapped[str]=mapped_column(ForeignKey('stock_documents.id'))
    posted_at:Mapped[datetime]=mapped_column(DateTime(timezone=True),default=utcnow)

class ExpectedDeliveryReceiptLine(Base):
    __tablename__='expected_delivery_receipt_lines'
    __table_args__=(UniqueConstraint('receipt_id','delivery_line_id',name='uq_expected_receipt_line'),)
    id:Mapped[str]=mapped_column(String(36),primary_key=True,default=uid)
    receipt_id:Mapped[str]=mapped_column(ForeignKey('expected_delivery_receipts.id'))
    delivery_line_id:Mapped[str]=mapped_column(ForeignKey('expected_delivery_lines.id'))
    accepted:Mapped[Decimal]=mapped_column(Numeric(18,4))
    rejected:Mapped[Decimal]=mapped_column(Numeric(18,4))
    rejection_reason:Mapped[str|None]=mapped_column(String(240),nullable=True)
    unit_cost:Mapped[Decimal]=mapped_column(Numeric(18,4))


class ExpectedDeliveryCODPayment(Base):
    __tablename__='expected_delivery_cod_payments'
    id:Mapped[str]=mapped_column(String(36),primary_key=True,default=uid)
    delivery_id:Mapped[str]=mapped_column(ForeignKey('expected_deliveries.id'),unique=True)
    receiver_id:Mapped[int]=mapped_column(Integer)
    grant_revision:Mapped[int]=mapped_column(Integer)
    authorization_revision:Mapped[int]=mapped_column(Integer)
    idempotency_key:Mapped[str]=mapped_column(String(100),unique=True)
    fingerprint:Mapped[str]=mapped_column(String(64))
    actual_amount:Mapped[Decimal]=mapped_column(Numeric(18,4))
    payment_reference:Mapped[str|None]=mapped_column(String(180),nullable=True)
    payment_evidence:Mapped[str]=mapped_column(Text)
    discrepancy:Mapped[str|None]=mapped_column(String(240),nullable=True)
    recorded_at:Mapped[datetime]=mapped_column(DateTime(timezone=True),default=utcnow)

class SupplierSourceReference(Base):
    """Immutable supplier-scoped deduplication reservation across receiving pathways."""
    __tablename__='supplier_source_references'
    __table_args__=(UniqueConstraint('supplier_id','reference_kind','normalized_reference',name='uq_supplier_source_reference'),)
    id:Mapped[str]=mapped_column(String(36),primary_key=True,default=uid)
    supplier_id:Mapped[str]=mapped_column(ForeignKey('suppliers.id'))
    reference_kind:Mapped[str]=mapped_column(String(20))
    normalized_reference:Mapped[str]=mapped_column(String(240))
    source_kind:Mapped[str]=mapped_column(String(40))
    source_id:Mapped[str]=mapped_column(String(36))
    created_at:Mapped[datetime]=mapped_column(DateTime(timezone=True),default=utcnow)

class StaffPurchaseStockPosting(Base):
    __tablename__='staff_purchase_stock_postings'
    id:Mapped[str]=mapped_column(String(36),primary_key=True,default=uid)
    operations_purchase_id:Mapped[int]=mapped_column(Integer,unique=True)
    source_event_id:Mapped[str]=mapped_column(String(120),unique=True)
    source_fingerprint:Mapped[str]=mapped_column(String(64))
    source_paid:Mapped[bool]=mapped_column()
    source_actual_amount:Mapped[Decimal]=mapped_column(Numeric(18,2))
    supplier_id:Mapped[str]=mapped_column(ForeignKey('suppliers.id'))
    supplier_document_reference:Mapped[str]=mapped_column(String(120))
    location_id:Mapped[str]=mapped_column(ForeignKey('locations.id'))
    owner_id:Mapped[str]=mapped_column(ForeignKey('users.id'))
    stock_document_id:Mapped[str]=mapped_column(ForeignKey('stock_documents.id'),unique=True)
    idempotency_key:Mapped[str]=mapped_column(String(100),unique=True)
    request_fingerprint:Mapped[str]=mapped_column(String(64))
    allocation_note:Mapped[str|None]=mapped_column(Text,nullable=True)
    posted_at:Mapped[datetime]=mapped_column(DateTime(timezone=True),default=utcnow)

class StaffPurchaseStockLine(Base):
    __tablename__='staff_purchase_stock_lines'
    __table_args__=(UniqueConstraint('posting_id','item_id',name='uq_staff_purchase_stock_item'),)
    id:Mapped[str]=mapped_column(String(36),primary_key=True,default=uid)
    posting_id:Mapped[str]=mapped_column(ForeignKey('staff_purchase_stock_postings.id'))
    item_id:Mapped[str]=mapped_column(ForeignKey('items.id'))
    accepted_quantity:Mapped[Decimal]=mapped_column(Numeric(18,4))
    rejected_quantity:Mapped[Decimal]=mapped_column(Numeric(18,4))
    unit_cost:Mapped[Decimal]=mapped_column(Numeric(18,4))
    rejection_reason:Mapped[str|None]=mapped_column(String(240),nullable=True)

class ExpectedDeliveryDiscrepancyReview(Base):
    __tablename__='expected_delivery_discrepancy_reviews'
    id:Mapped[str]=mapped_column(String(36),primary_key=True,default=uid)
    receipt_line_id:Mapped[str]=mapped_column(ForeignKey('expected_delivery_receipt_lines.id'))
    delivery_id:Mapped[str]=mapped_column(ForeignKey('expected_deliveries.id'))
    action:Mapped[str]=mapped_column(String(35))
    quantity:Mapped[Decimal]=mapped_column(Numeric(18,4))
    refund_amount:Mapped[Decimal|None]=mapped_column(Numeric(18,2),nullable=True)
    refund_reference:Mapped[str|None]=mapped_column(String(180),nullable=True)
    evidence:Mapped[str]=mapped_column(Text)
    note:Mapped[str]=mapped_column(Text)
    status:Mapped[str]=mapped_column(String(32))
    owner_id:Mapped[str]=mapped_column(ForeignKey('users.id'))
    stock_document_id:Mapped[str|None]=mapped_column(ForeignKey('stock_documents.id'),nullable=True,unique=True)
    idempotency_key:Mapped[str]=mapped_column(String(100),unique=True)
    fingerprint:Mapped[str]=mapped_column(String(64))
    created_at:Mapped[datetime]=mapped_column(DateTime(timezone=True),default=utcnow)
