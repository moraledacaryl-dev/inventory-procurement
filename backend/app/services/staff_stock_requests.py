"""Non-financial staff entry to the existing requisition review queue."""
import uuid
from decimal import Decimal
from fastapi import HTTPException
from sqlalchemy import or_, select
from app.models.inventory import Item, Location, StockBalance, UnitOfMeasure
from app.models.pass6 import OperationalAccessScope
from app.models.procurement import PurchaseRequisition


def staff_locations(db, user):
    stmt = select(Location).where(Location.is_active.is_(True))
    if user.role != 'owner':
        # Explicit active location assignment only; unconfigured/global/department-only
        # fallback is not a grant to a new feature with a staff-facing item list.
        scopes = select(OperationalAccessScope.location_id).where(
            OperationalAccessScope.user_id == user.id,
            OperationalAccessScope.is_active.is_(True),
            OperationalAccessScope.location_id.is_not(None),
            OperationalAccessScope.department_id.is_(None),
            OperationalAccessScope.workspace_id.is_(None),
            OperationalAccessScope.record_class_id.is_(None))
        stmt = stmt.where(Location.id.in_(scopes))
    return list(db.scalars(stmt.order_by(Location.name)))


def request_catalog(db, location_id):
    stocked = select(StockBalance.item_id).where(StockBalance.location_id == location_id)
    return list(db.execute(select(Item, UnitOfMeasure).join(UnitOfMeasure, Item.base_unit_id == UnitOfMeasure.id).where(
        Item.is_active.is_(True), Item.track_stock.is_(True), UnitOfMeasure.is_active.is_(True),
        or_(Item.default_location_id == location_id, Item.id.in_(stocked))).order_by(Item.name)))


def request_id(actor_id, client_reference):
    return str(uuid.uuid5(uuid.NAMESPACE_URL, f'hidden-oasis/staff-stock-request/{actor_id}/{client_reference}'))


def request_view(row):
    return {'id': row.id, 'reference': row.requisition_number, 'status': row.status,
            'location_id': row.location_id, 'note': row.justification,
            'lines': [{'item_id': line.item_id, 'quantity': str(line.quantity)} for line in row.lines]}


def validate_replay(row, user, p):
    if (row.requested_by_user_id != user.id or row.location_id != p.location_id
        or row.justification != p.note or len(row.lines) != 1
        or row.lines[0].item_id != p.item_id or Decimal(row.lines[0].quantity) != p.quantity):
        raise HTTPException(409, 'Request changed. Check your existing request.')
    return request_view(row)
