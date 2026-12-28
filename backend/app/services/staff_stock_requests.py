"""Non-financial staff entry to the existing requisition review queue."""
import uuid
from decimal import Decimal
from fastapi import HTTPException
from sqlalchemy import or_, select
from app.models.inventory import Item, Location, StockBalance, UnitOfMeasure
from app.models.classification import OperationalDimension
from app.models.request_department import RequestDepartmentAssignment
from app.models.pass6 import OperationalAccessScope


RESTRICTED_DEPARTMENTS = ("Housekeeping", "Kitchen", "Cafe", "Bar")
DEPARTMENT_CODES = {"front-desk": "Front Desk", "reception": "Front Desk", "housekeeping": "Housekeeping", "kitchen": "Kitchen", "cafe": "Cafe", "bar": "Bar"}


def department_name(dimension):
    if dimension and dimension.is_active and dimension.dimension_type in {"department", "outlet"}:
        # An explicitly assigned dimension with a canonical exact code, not an item name,
        # a broad workspace, or a generic account role.
        return DEPARTMENT_CODES.get(dimension.code)
    return None


def inherited_department(db, item):
    return department_name(db.get(OperationalDimension, item.department_id)) if item.department_id else None


def item_memberships(db, item):
    explicit = set(db.scalars(select(RequestDepartmentAssignment.department).where(RequestDepartmentAssignment.item_id == item.id)))
    inherited = inherited_department(db, item)
    return explicit | ({inherited} if inherited in RESTRICTED_DEPARTMENTS else set())


def staff_departments(db, user, location_id):
    if user.role == 'owner':
        return {'Front Desk'}
    # Native request-only access requires a matching active department AND location.
    # Generic location scopes and unrelated classifications cannot elevate a request role.
    rows = db.scalars(select(OperationalDimension).join(OperationalAccessScope, OperationalAccessScope.department_id == OperationalDimension.id).where(
        OperationalAccessScope.user_id == user.id,
        OperationalAccessScope.location_id == location_id,
        OperationalAccessScope.is_active.is_(True),
        OperationalAccessScope.workspace_id.is_(None),
        OperationalAccessScope.record_class_id.is_(None),
    ))
    return {name for row in rows if (name := department_name(row))}


def staff_locations(db, user):
    locations = list(db.scalars(select(Location).where(Location.is_active.is_(True)).order_by(Location.name)))
    return [loc for loc in locations if staff_departments(db, user, loc.id)]


def staff_history_locations(db, user):
    # Prior own request receipts remain readable with a still-active explicit
    # location permission, even if an owner has not assigned a request team yet.
    # Never reuse this history-only path for catalog or submit.
    if user.role == 'owner':
        return staff_locations(db, user)
    allowed = {loc.id for loc in staff_locations(db, user)}
    location_only = select(OperationalAccessScope.location_id).where(
        OperationalAccessScope.user_id == user.id,
        OperationalAccessScope.is_active.is_(True),
        OperationalAccessScope.location_id.is_not(None),
        OperationalAccessScope.department_id.is_(None),
        OperationalAccessScope.workspace_id.is_(None),
        OperationalAccessScope.record_class_id.is_(None),
    )
    return list(db.scalars(select(Location).where(Location.is_active.is_(True),or_(Location.id.in_(allowed),Location.id.in_(location_only)))))


def request_catalog(db, location_id, departments):
    stocked = select(StockBalance.item_id).where(StockBalance.location_id == location_id)
    stmt = select(Item, UnitOfMeasure).join(UnitOfMeasure, Item.base_unit_id == UnitOfMeasure.id).where(
        Item.is_active.is_(True), Item.track_stock.is_(True), UnitOfMeasure.is_active.is_(True),
        or_(Item.default_location_id == location_id, Item.id.in_(stocked)))
    if 'Front Desk' not in departments:
        names = set(departments) & set(RESTRICTED_DEPARTMENTS)
        explicit = select(RequestDepartmentAssignment.item_id).where(RequestDepartmentAssignment.department.in_(names))
        inherited = select(OperationalDimension.id).where(
            OperationalDimension.dimension_type.in_(['department', 'outlet']),
            OperationalDimension.is_active.is_(True),
            OperationalDimension.code.in_([code for code, name in DEPARTMENT_CODES.items() if name in names]),
        )
        stmt = stmt.where(or_(Item.id.in_(explicit), Item.department_id.in_(inherited)))
    return list(db.execute(stmt.order_by(Item.name)))


def request_id(actor_id, client_reference):
    return str(uuid.uuid5(uuid.NAMESPACE_URL, f'hidden-oasis/staff-stock-request/{actor_id}/{client_reference}'))


def request_view(db, row):
    location = db.get(Location, row.location_id)
    return {'id': row.id, 'reference': row.requisition_number, 'status': row.status,
            'location_id': row.location_id, 'location_name': location.name if location else 'Store unavailable', 'note': row.justification,
            'lines': [{'item_id': line.item_id, 'item_name': (db.get(Item,line.item_id).name if db.get(Item,line.item_id) else 'Requested item'), 'quantity': str(line.quantity)} for line in row.lines]}


def validate_replay(db, row, user, p):
    if (row.requested_by_user_id != user.id or row.location_id != p.location_id
        or row.justification != p.note or len(row.lines) != 1
        or row.lines[0].item_id != p.item_id or Decimal(row.lines[0].quantity) != p.quantity):
        raise HTTPException(409, 'Request changed. Check your existing request.')
    return request_view(db,row)
