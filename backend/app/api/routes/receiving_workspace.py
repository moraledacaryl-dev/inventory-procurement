from datetime import date
import hashlib
import json
from decimal import Decimal

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field, model_validator
from sqlalchemy import func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, selectinload

from app.api.deps import get_request_token, require_permission
from app.services.receiving_form_session import receiving_form_context, require_receiving_form_session
from app.db.session import get_db
from app.models.inventory import Item, Location, StockDocument
from app.models.inventory_operations import InventoryLot, LotBalance
from app.models.procurement import GoodsReceipt, GoodsReceiptLine, PurchaseOrder, PurchaseReturn, Supplier
from app.models.user import User
from app.services.controls import add_audit, add_notification, enqueue_event, next_document_number
from app.services.inventory import InventoryError, post_document
from app.services.integration_worker import capture_purchase_return_credit
from app.services.operational_authorization import require_scoped_locations, visible_location_ids

from app.services.supplier_source_reference import claim_reference

router = APIRouter(tags=["receiving-workspace"])


class ReceivingLine(BaseModel):
    purchase_order_line_id: str
    received_quantity: Decimal = Field(gt=0)
    accepted_quantity: Decimal = Field(ge=0)
    rejected_quantity: Decimal = Field(ge=0)
    discrepancy_reason: str | None = Field(default=None, max_length=240)
    lot_number: str | None = Field(default=None, max_length=100)
    manufactured_date: date | None = None
    expiry_date: date | None = None

    @model_validator(mode="after")
    def validate_quantities(self):
        if self.accepted_quantity + self.rejected_quantity != self.received_quantity:
            raise ValueError("Accepted plus rejected quantity must equal received quantity")
        if self.rejected_quantity > 0 and not self.discrepancy_reason:
            raise ValueError("Rejected quantities require a discrepancy reason")
        if self.expiry_date and self.manufactured_date and self.expiry_date < self.manufactured_date:
            raise ValueError("Expiry date cannot be before manufactured date")
        return self


class ControlledReceiptCreate(BaseModel):
    delivery_reference: str = Field(min_length=1, max_length=120)
    notes: str | None = None
    idempotency_key: str | None = Field(default=None, max_length=100)
    lines: list[ReceivingLine] = Field(min_length=1)

    @model_validator(mode="after")
    def unique_lines(self):
        ids = [line.purchase_order_line_id for line in self.lines]
        if len(ids) != len(set(ids)):
            raise ValueError("Duplicate purchase order lines are not allowed")
        return self


class ReturnLine(BaseModel):
    purchase_order_line_id: str
    quantity: Decimal = Field(gt=0)


class ControlledReturnCreate(BaseModel):
    reason: str = Field(min_length=1, max_length=240)
    supplier_reference: str | None = Field(default=None, max_length=120)
    notes: str | None = None
    idempotency_key: str | None = Field(default=None, max_length=100)
    lines: list[ReturnLine] = Field(min_length=1)

    @model_validator(mode="after")
    def unique_lines(self):
        ids = [line.purchase_order_line_id for line in self.lines]
        if len(ids) != len(set(ids)):
            raise ValueError("Duplicate purchase order lines are not allowed")
        return self


def fail(status: int, message: str):
    raise HTTPException(status_code=status, detail=message)


def _canonical(value):
    if isinstance(value, BaseModel):
        return _canonical(value.model_dump())
    if isinstance(value, Decimal):
        return str(value.normalize()) if value else "0"
    if isinstance(value, date):
        return value.isoformat()
    if isinstance(value, dict):
        return {str(key): _canonical(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_canonical(item) for item in value]
    return value


def _workflow_fingerprint(kind: str, po_id: str, actor_id: str, payload: BaseModel) -> str:
    request = {"kind": kind, "purchase_order_id": po_id, "actor_id": actor_id,
               "payload": _canonical(payload)}
    return hashlib.sha256(
        json.dumps(request, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
    ).hexdigest()


def _verified_workflow_replay(db: Session, *, key: str | None, fingerprint: str,
                              po_id: str, kind: str):
    if not key:
        return None
    document = db.scalar(select(StockDocument).where(StockDocument.idempotency_key == key))
    if not document:
        return None
    if kind == "receipt":
        existing = db.scalar(
            select(GoodsReceipt).where(GoodsReceipt.stock_document_id == document.id)
            .options(selectinload(GoodsReceipt.lines))
        )
    else:
        existing = db.scalar(select(PurchaseReturn).where(PurchaseReturn.stock_document_id == document.id))
    if not existing:
        fail(409, "Idempotency key is already used by a different stock document")
    if existing.purchase_order_id != po_id or existing.request_fingerprint != fingerprint:
        # Legacy documents do not carry the complete incoming lot/discrepancy
        # payload; an operator must reconcile them rather than guess.
        fail(409, "Idempotency key belongs to a different or unverifiable receiving request")
    return existing


def load_po(db: Session, po_id: str, lock: bool = False):
    stmt = select(PurchaseOrder).where(PurchaseOrder.id == po_id).options(selectinload(PurchaseOrder.lines))
    if lock:
        stmt = stmt.with_for_update()
    return db.scalar(stmt)


def require_receiving_location(db: Session, user: User, po_id: str) -> None:
    """Authorize the PO before disclosing replay results or altering its stock."""
    po = db.get(PurchaseOrder, po_id)
    if not po:
        fail(404, "Purchase order not found")
    require_scoped_locations(db, user, {po.delivery_location_id})


def accepted_received_quantity(db: Session, purchase_order_line_id: str) -> Decimal:
    values = db.scalars(select(GoodsReceiptLine.accepted_quantity).where(GoodsReceiptLine.purchase_order_line_id == purchase_order_line_id)).all()
    return sum((Decimal(value) for value in values), Decimal("0"))


def ensure_new_delivery_reference(db: Session, po_id: str, delivery_reference: str):
    existing = db.scalar(select(GoodsReceipt.id).where(GoodsReceipt.purchase_order_id == po_id, GoodsReceipt.delivery_reference == delivery_reference))
    if existing:
        fail(409, "Delivery reference already received for this purchase order")


def receipt_payload(db: Session, receipt: GoodsReceipt, *, po_lookup=None, supplier_lookup=None,
                    location_lookup=None, item_lookup=None) -> dict:
    """Reuse preloaded workspace references; standalone post/replay stays unchanged."""
    po = po_lookup.get(receipt.purchase_order_id) if po_lookup is not None else load_po(db, receipt.purchase_order_id)
    supplier = (supplier_lookup.get(po.supplier_id) if supplier_lookup is not None else db.get(Supplier, po.supplier_id)) if po else None
    location = (location_lookup.get(po.delivery_location_id) if location_lookup is not None else db.get(Location, po.delivery_location_id)) if po else None
    item_ids = {line.item_id for line in receipt.lines}
    items = item_lookup if item_lookup is not None else ({row.id: row for row in db.scalars(select(Item).where(Item.id.in_(item_ids))).all()} if item_ids else {})
    received_value = sum((Decimal(line.received_quantity) * Decimal(line.unit_cost) for line in receipt.lines), Decimal("0"))
    accepted_value = sum((Decimal(line.accepted_quantity) * Decimal(line.unit_cost) for line in receipt.lines), Decimal("0"))
    rejected_value = sum((Decimal(line.rejected_quantity) * Decimal(line.unit_cost) for line in receipt.lines), Decimal("0"))
    return {
        "id": receipt.id,
        "goods_receipt_number": receipt.goods_receipt_number,
        "purchase_order_id": receipt.purchase_order_id,
        "purchase_order_number": po.purchase_order_number if po else receipt.purchase_order_id,
        "supplier_id": po.supplier_id if po else None,
        "supplier_code": supplier.code if supplier else None,
        "supplier_name": supplier.name if supplier else None,
        "delivery_location_id": po.delivery_location_id if po else None,
        "delivery_location_code": location.code if location else None,
        "delivery_location_name": location.name if location else None,
        "stock_document_id": receipt.stock_document_id,
        "delivery_reference": receipt.delivery_reference,
        "notes": receipt.notes,
        "received_at": receipt.received_at.isoformat(),
        "received_value": str(received_value),
        "accepted_value": str(accepted_value),
        "rejected_value": str(rejected_value),
        "has_discrepancy": rejected_value > 0,
        "lines": [
            {
                "id": line.id,
                "purchase_order_line_id": line.purchase_order_line_id,
                "item_id": line.item_id,
                "sku": items[line.item_id].sku if line.item_id in items else line.item_id,
                "item_name": items[line.item_id].name if line.item_id in items else "Unknown item",
                "received_quantity": str(line.received_quantity),
                "accepted_quantity": str(line.accepted_quantity),
                "rejected_quantity": str(line.rejected_quantity),
                "unit_cost": str(line.unit_cost),
            }
            for line in receipt.lines
        ],
    }


def return_payload(db: Session, row: PurchaseReturn, *, po_lookup=None, supplier_lookup=None) -> dict:
    po = po_lookup.get(row.purchase_order_id) if po_lookup is not None else load_po(db, row.purchase_order_id)
    supplier = (supplier_lookup.get(po.supplier_id) if supplier_lookup is not None else db.get(Supplier, po.supplier_id)) if po else None
    return {
        "id": row.id,
        "return_number": row.return_number,
        "purchase_order_id": row.purchase_order_id,
        "purchase_order_number": po.purchase_order_number if po else row.purchase_order_id,
        "supplier_id": po.supplier_id if po else None,
        "supplier_code": supplier.code if supplier else None,
        "supplier_name": supplier.name if supplier else None,
        "stock_document_id": row.stock_document_id,
        "reason": row.reason,
        "created_at": row.created_at.isoformat(),
    }


@router.get("/receiving/workspace")
def receiving_workspace(
    receipts_page: int = Query(default=1, ge=1),
    returns_page: int = Query(default=1, ge=1),
    page_size: int = Query(default=25, ge=1, le=100),
    po_search: str | None = Query(default=None, max_length=120),
    po_limit: int | None = Query(default=None, ge=1, le=100),
    db: Session = Depends(get_db),
    user: User = Depends(require_permission("receiving.read")),
    token: str = Depends(get_request_token),
):
    """Return current PO choices plus bounded history without N+1 detail lookups.

    History summary values always cover the entire authorized scope, not only
    the currently displayed page. Do not page out PO choices: older received
    orders may still have accepted stock eligible for a supplier return.
    """
    allowed = visible_location_ids(db, user)
    # Bound the selector for new clients; the legacy default remains full
    # while existing API clients migrate to the searchable, bounded form.
    po_statuses = ["approved", "partially_received", "received"]
    po_stmt = select(PurchaseOrder).where(PurchaseOrder.status.in_(po_statuses))
    receipt_filter = []
    return_filter = []
    po_scope = []
    if allowed is not None:
        po_scope.append(PurchaseOrder.delivery_location_id.in_(allowed))
        po_stmt = po_stmt.where(*po_scope)
        permitted_pos = select(PurchaseOrder.id).where(*po_scope)
        receipt_filter.append(GoodsReceipt.purchase_order_id.in_(permitted_pos))
        return_filter.append(PurchaseReturn.purchase_order_id.in_(permitted_pos))
    receivable_orders_count = db.scalar(
        select(func.count(PurchaseOrder.id)).where(
            PurchaseOrder.status.in_(["approved", "partially_received"]), *po_scope
        )
    ) or 0
    partial_orders_count = db.scalar(
        select(func.count(PurchaseOrder.id)).where(
            PurchaseOrder.status == "partially_received", *po_scope
        )
    ) or 0
    if po_search and po_search.strip():
        term = f"%{po_search.strip()}%"
        supplier_ids = select(Supplier.id).where(
            or_(Supplier.name.ilike(term), Supplier.code.ilike(term))
        )
        po_stmt = po_stmt.where(or_(
            PurchaseOrder.purchase_order_number.ilike(term),
            PurchaseOrder.supplier_id.in_(supplier_ids),
        ))
    po_total = db.scalar(select(func.count()).select_from(
        po_stmt.with_only_columns(PurchaseOrder.id).order_by(None).subquery()
    )) or 0
    po_stmt = po_stmt.options(selectinload(PurchaseOrder.lines)).order_by(
        PurchaseOrder.created_at.desc(), PurchaseOrder.id.desc()
    )
    if po_limit is not None:
        po_stmt = po_stmt.limit(po_limit)
    pos = db.scalars(po_stmt).unique().all()
    receipt_count = db.scalar(select(func.count(GoodsReceipt.id)).where(*receipt_filter)) or 0
    return_count = db.scalar(select(func.count(PurchaseReturn.id)).where(*return_filter)) or 0

    receipts = db.scalars(
        select(GoodsReceipt)
        .where(*receipt_filter)
        .options(selectinload(GoodsReceipt.lines))
        .order_by(GoodsReceipt.received_at.desc(), GoodsReceipt.id.desc())
        .offset((receipts_page - 1) * page_size).limit(page_size)
    ).unique().all()
    returns = db.scalars(
        select(PurchaseReturn)
        .where(*return_filter)
        .order_by(PurchaseReturn.created_at.desc(), PurchaseReturn.id.desc())
        .offset((returns_page - 1) * page_size).limit(page_size)
    ).all()

    # Batch accepted quantities across all visible purchase-order lines.
    # The old per-line scalar query grew linearly as the catalog grew.
    po_lines = [line for po in pos for line in po.lines]
    line_ids = [line.id for line in po_lines]
    accepted_by_line = {}
    if line_ids:
        accepted_by_line = {
            line_id: Decimal(quantity)
            for line_id, quantity in db.execute(
                select(GoodsReceiptLine.purchase_order_line_id, func.sum(GoodsReceiptLine.accepted_quantity))
                .where(GoodsReceiptLine.purchase_order_line_id.in_(line_ids))
                .group_by(GoodsReceiptLine.purchase_order_line_id)
            ).all()
        }

    # Batch historical PO/supplier/location/item metadata for both pages.
    po_lookup = {po.id: po for po in pos}
    missing_po_ids = ({row.purchase_order_id for row in receipts} |
                      {row.purchase_order_id for row in returns}) - po_lookup.keys()
    if missing_po_ids:
        po_lookup.update({
            po.id: po for po in db.scalars(
                select(PurchaseOrder).where(PurchaseOrder.id.in_(missing_po_ids))
            ).all()
        })
    supplier_ids = {po.supplier_id for po in po_lookup.values()}
    location_ids = {po.delivery_location_id for po in po_lookup.values()}
    item_ids = {line.item_id for line in po_lines} | {
        line.item_id for receipt in receipts for line in receipt.lines
    }
    items = {row.id: row for row in db.scalars(select(Item).where(Item.id.in_(item_ids))).all()} if item_ids else {}
    suppliers = {row.id: row for row in db.scalars(select(Supplier).where(Supplier.id.in_(supplier_ids))).all()} if supplier_ids else {}
    locations = {row.id: row for row in db.scalars(select(Location).where(Location.id.in_(location_ids))).all()} if location_ids else {}

    # SQL aggregates preserve all-time summary figures despite pagination.
    value_stmt = (
        select(
            func.coalesce(func.sum(GoodsReceiptLine.accepted_quantity * GoodsReceiptLine.unit_cost), 0),
            func.coalesce(func.sum(GoodsReceiptLine.rejected_quantity * GoodsReceiptLine.unit_cost), 0),
        )
        .select_from(GoodsReceiptLine)
        .join(GoodsReceipt, GoodsReceipt.id == GoodsReceiptLine.goods_receipt_id)
        .where(*receipt_filter)
    )
    all_accepted_value, all_rejected_value = db.execute(value_stmt).one()
    discrepant_ids = (
        select(GoodsReceipt.id)
        .join(GoodsReceiptLine, GoodsReceiptLine.goods_receipt_id == GoodsReceipt.id)
        .where(*receipt_filter)
        .group_by(GoodsReceipt.id)
        .having(func.sum(GoodsReceiptLine.rejected_quantity * GoodsReceiptLine.unit_cost) > 0)
        .subquery()
    )
    discrepant_count = db.scalar(select(func.count()).select_from(discrepant_ids)) or 0

    po_rows = []
    for po in pos:
        supplier = suppliers.get(po.supplier_id)
        location = locations.get(po.delivery_location_id)
        ordered = sum((Decimal(line.ordered_quantity) for line in po.lines), Decimal("0"))
        received = sum((Decimal(line.received_quantity) for line in po.lines), Decimal("0"))
        po_rows.append({
            "id": po.id,
            "purchase_order_number": po.purchase_order_number,
            "supplier_id": po.supplier_id,
            "supplier_code": supplier.code if supplier else po.supplier_id,
            "supplier_name": supplier.name if supplier else "Unknown supplier",
            "delivery_location_id": po.delivery_location_id,
            "delivery_location_code": location.code if location else po.delivery_location_id,
            "delivery_location_name": location.name if location else "Unknown location",
            "expected_delivery_date": po.expected_delivery_date.isoformat() if po.expected_delivery_date else None,
            "status": po.status,
            "ordered_quantity": str(ordered),
            "received_quantity": str(received),
            "outstanding_quantity": str(sum((line.outstanding_quantity for line in po.lines), Decimal("0"))),
            "replacement_required": any(Decimal(line.rejected_quantity) > 0 and line.outstanding_quantity > 0 for line in po.lines),
            "lines": [
                {
                    "id": line.id,
                    "item_id": line.item_id,
                    "sku": items[line.item_id].sku if line.item_id in items else line.item_id,
                    "item_name": items[line.item_id].name if line.item_id in items else "Unknown item",
                    "ordered_quantity": str(line.ordered_quantity),
                    "received_quantity": str(line.received_quantity),
                    "accepted_quantity": str(line.fulfilled_quantity),
                    "rejected_quantity": str(line.rejected_quantity),
                    "returned_quantity": str(line.returned_quantity),
                    "outstanding_quantity": str(line.outstanding_quantity),
                    "returnable_quantity": str(max(Decimal("0"), accepted_by_line.get(line.id, Decimal("0")) - Decimal(line.returned_quantity))),
                    "unit_price": str(line.unit_price),
                }
                for line in po.lines
            ],
        })

    receipt_rows = [
        receipt_payload(db, row, po_lookup=po_lookup, supplier_lookup=suppliers,
                        location_lookup=locations, item_lookup=items)
        for row in receipts
    ]
    return_rows = [
        return_payload(db, row, po_lookup=po_lookup, supplier_lookup=suppliers)
        for row in returns
    ]
    return {
        "form_context": receiving_form_context(token, user.id),
        "summary": {
            "receivable_orders": receivable_orders_count,
            "partial_orders": partial_orders_count,
            "receipts": receipt_count,
            "discrepant_receipts": discrepant_count,
            "accepted_value": str(Decimal(all_accepted_value)),
            "rejected_value": str(Decimal(all_rejected_value)),
            "returns": return_count,
        },
        "pagination": {
            "purchase_orders": {"returned": len(pos), "total": po_total,
                                "has_more": po_limit is not None and po_total > len(pos)},
            "receipts": {
                "page": receipts_page, "page_size": page_size, "total": receipt_count,
                "has_previous": receipts_page > 1, "has_next": receipts_page * page_size < receipt_count,
            },
            "returns": {
                "page": returns_page, "page_size": page_size, "total": return_count,
                "has_previous": returns_page > 1, "has_next": returns_page * page_size < return_count,
            },
        },
        "purchase_orders": po_rows,
        "receipts": receipt_rows,
        "returns": return_rows,
    }

@router.post("/receiving/purchase-orders/{po_id}", status_code=201, dependencies=[Depends(require_receiving_form_session)])
def post_controlled_receipt(po_id: str, payload: ControlledReceiptCreate, db: Session = Depends(get_db), user: User = Depends(require_permission("receiving.*"))):
    require_receiving_location(db, user, po_id)
    fingerprint = _workflow_fingerprint("receipt", po_id, user.id, payload)
    replay = _verified_workflow_replay(db, key=payload.idempotency_key, fingerprint=fingerprint,
                                       po_id=po_id, kind="receipt")
    if replay:
        return receipt_payload(db, replay)
    po = load_po(db, po_id, lock=True)
    if not po:
        fail(404, "Purchase order not found")
    # Another receiver may have committed while we waited for the PO lock.
    replay = _verified_workflow_replay(db, key=payload.idempotency_key, fingerprint=fingerprint,
                                       po_id=po_id, kind="receipt")
    if replay:
        return receipt_payload(db, replay)
    if po.status not in {"approved", "partially_received"}:
        fail(409, "Purchase order is not receivable")
    ensure_new_delivery_reference(db, po.id, payload.delivery_reference)
    claim_reference(db,supplier_id=po.supplier_id,kind='parcel',reference=payload.delivery_reference,source_kind='purchase_order',source_id=po.id)
    po_lines = {line.id: line for line in po.lines}
    entries = []
    lot_updates = []
    discrepancy_lines = []
    for received in payload.lines:
        line = po_lines.get(received.purchase_order_line_id)
        if not line:
            fail(422, "Purchase order line not found")
        outstanding = line.outstanding_quantity
        if received.received_quantity > outstanding:
            fail(409, "Received quantity exceeds outstanding quantity")
        if received.accepted_quantity > 0:
            entries.append({"item_id": line.item_id, "location_id": po.delivery_location_id, "quantity": received.accepted_quantity, "unit_cost": line.unit_price, "reason": "purchase order receipt"})
        if received.lot_number and received.accepted_quantity > 0:
            lot_updates.append((line, received))
        if received.rejected_quantity > 0:
            discrepancy_lines.append({"item_id": line.item_id, "rejected_quantity": str(received.rejected_quantity), "reason": received.discrepancy_reason})
    try:
        document = post_document(db, kind="po_receipt", actor_id=user.id, entries=entries, reference=po.purchase_order_number, notes=payload.notes, idempotency_key=payload.idempotency_key, commit=False, allow_empty=True)
        receipt = GoodsReceipt(goods_receipt_number=next_document_number(db, "GRN"), purchase_order_id=po.id, stock_document_id=document.id, delivery_reference=payload.delivery_reference, received_by_user_id=user.id, notes=payload.notes, request_fingerprint=fingerprint)
        for received in payload.lines:
            line = po_lines[received.purchase_order_line_id]
            line.received_quantity = Decimal(line.received_quantity) + received.received_quantity
            receipt.lines.append(GoodsReceiptLine(purchase_order_line_id=line.id, item_id=line.item_id, received_quantity=received.received_quantity, accepted_quantity=received.accepted_quantity, rejected_quantity=received.rejected_quantity, unit_cost=line.unit_price))
        for line, received in lot_updates:
            lot = db.scalar(select(InventoryLot).where(InventoryLot.item_id == line.item_id, InventoryLot.lot_number == received.lot_number))
            if not lot:
                lot = InventoryLot(item_id=line.item_id, lot_number=received.lot_number, manufactured_date=received.manufactured_date, expiry_date=received.expiry_date, supplier_id=po.supplier_id, status="active")
                db.add(lot)
                db.flush()
            lot_balance = db.scalar(select(LotBalance).where(LotBalance.lot_id == lot.id, LotBalance.location_id == po.delivery_location_id).with_for_update())
            if not lot_balance:
                lot_balance = LotBalance(lot_id=lot.id, location_id=po.delivery_location_id, quantity=Decimal("0"))
                db.add(lot_balance)
            lot_balance.quantity = Decimal(lot_balance.quantity) + received.accepted_quantity
        db.add(receipt)
        db.flush()
        for line in po.lines:
            db.expire(line, ["rejected_quantity"])
        po.status = "received" if all(line.outstanding_quantity == 0 for line in po.lines) else "partially_received"
        add_audit(db, actor_user_id=user.id, action="goods_receipt.controlled_posted", entity_type="goods_receipt", entity_id=receipt.id, details={"purchase_order_id": po.id, "line_count": len(receipt.lines), "discrepancies": discrepancy_lines, "lot_lines": len(lot_updates)})
        if discrepancy_lines:
            add_notification(db, title="Receiving discrepancy recorded", message=f"{receipt.goods_receipt_number} includes {len(discrepancy_lines)} rejected line(s).", severity="warning")
        enqueue_event(db, destination_system="accounting", event_type="procurement.goods_received", aggregate_type="goods_receipt", aggregate_id=receipt.id, idempotency_key=f"goods-received:{receipt.id}", payload={"goods_receipt_id": receipt.id, "goods_receipt_number": receipt.goods_receipt_number, "purchase_order_id": po.id, "supplier_id": po.supplier_id, "delivery_reference": payload.delivery_reference, "lines": [{"item_id": line.item_id, "accepted_quantity": str(line.accepted_quantity), "rejected_quantity": str(line.rejected_quantity), "unit_cost": str(line.unit_cost)} for line in receipt.lines]})
        db.commit()
        db.refresh(receipt)
        return receipt_payload(db, receipt)
    except (InventoryError, IntegrityError) as exc:
        db.rollback()
        fail(409, str(exc) if isinstance(exc, InventoryError) else "Goods receipt could not be posted")


@router.post("/receiving/purchase-orders/{po_id}/returns", status_code=201, dependencies=[Depends(require_receiving_form_session)])
def post_controlled_return(po_id: str, payload: ControlledReturnCreate, db: Session = Depends(get_db), user: User = Depends(require_permission("receiving.*"))):
    require_receiving_location(db, user, po_id)
    fingerprint = _workflow_fingerprint("return", po_id, user.id, payload)
    replay = _verified_workflow_replay(db, key=payload.idempotency_key, fingerprint=fingerprint,
                                       po_id=po_id, kind="return")
    if replay:
        return return_payload(db, replay)
    po = load_po(db, po_id, lock=True)
    if not po:
        fail(404, "Purchase order not found")
    replay = _verified_workflow_replay(db, key=payload.idempotency_key, fingerprint=fingerprint,
                                       po_id=po_id, kind="return")
    if replay:
        return return_payload(db, replay)
    po_lines = {line.id: line for line in po.lines}
    entries = []
    for returned in payload.lines:
        line = po_lines.get(returned.purchase_order_line_id)
        if not line:
            fail(422, "Purchase order line not found")
        returnable = accepted_received_quantity(db, line.id) - Decimal(line.returned_quantity)
        if returned.quantity > returnable:
            fail(409, "Return quantity exceeds accepted received quantity")
        entries.append({"item_id": line.item_id, "location_id": po.delivery_location_id, "quantity": -returned.quantity, "unit_cost": line.unit_price, "reason": f"purchase return: {payload.reason}"})
    try:
        document = post_document(db, kind="purchase_return", actor_id=user.id, entries=entries, reference=payload.supplier_reference or po.purchase_order_number, notes=payload.notes or payload.reason, idempotency_key=payload.idempotency_key, commit=False)
        for returned in payload.lines:
            line = po_lines[returned.purchase_order_line_id]
            line.returned_quantity = Decimal(line.returned_quantity) + returned.quantity
        row = PurchaseReturn(return_number=next_document_number(db, "PRTN"), purchase_order_id=po.id, stock_document_id=document.id, reason=payload.reason, created_by_user_id=user.id, request_fingerprint=fingerprint)
        db.add(row)
        db.flush()
        add_audit(db, actor_user_id=user.id, action="purchase_return.controlled_posted", entity_type="purchase_return", entity_id=row.id, details={"purchase_order_id": po.id, "supplier_reference": payload.supplier_reference, "line_count": len(payload.lines)})
        add_notification(db, title="Supplier return posted", message=f"{row.return_number} was posted against {po.purchase_order_number}.", severity="info")
        enqueue_event(db, destination_system="accounting", event_type="procurement.purchase_return.posted", aggregate_type="purchase_return", aggregate_id=row.id, idempotency_key=f"purchase-return:{row.id}", payload={"purchase_return_id": row.id, "return_number": row.return_number, "purchase_order_id": po.id, "supplier_id": po.supplier_id, "reason": row.reason, "supplier_reference": payload.supplier_reference, **capture_purchase_return_credit(po, document, db.get(Supplier, po.supplier_id))})
        db.commit()
        db.refresh(row)
        return return_payload(db, row)
    except (InventoryError, IntegrityError, ValueError) as exc:
        db.rollback()
        fail(409, str(exc) if isinstance(exc, (InventoryError, ValueError)) else "Purchase return could not be posted")
