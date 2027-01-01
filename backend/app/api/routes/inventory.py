from datetime import datetime, timezone
from decimal import Decimal

from fastapi import APIRouter, Depends, Header, HTTPException, Query
from sqlalchemy import case, func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, selectinload

from app.api.deps import get_current_user, require_permission
from app.core.roles import has_permission
from app.db.session import get_db
from app.models.classification import ItemWorkspaceAssignment, OperationalDimension
from app.models.inventory import Category, CountLine, CountSession, Item, Location, StockBalance, StockDocument, StockMovement, UnitOfMeasure
from app.models.user import User
from app.schemas.inventory import *
from app.services.controls import add_audit, next_document_number
from app.services.inventory import InventoryError, assert_count_snapshot_current, count_requires_approval, issue_entries, post_document, receipt_entries, transfer_entries
from app.services.operational_authorization import require_global_operational_access, require_scoped_locations, visible_location_ids
from app.services.count_entry import checked_quantity, entered_by, has_pending_observations, check_count_actor
from app.services.ingredient_identity_import import (
    MARKER, IdentityApply, IdentityBatch, apply_identity_batch, check_preview_token,
    describe_plan, lock_catalogue, plan_identity_batch, preview_token,
)

router = APIRouter(tags=["inventory"])


def conflict(exc):
    raise HTTPException(status_code=409, detail=str(exc))


def save(db, row):
    db.add(row)
    try:
        db.commit(); db.refresh(row); return row
    except IntegrityError:
        db.rollback(); conflict("Duplicate or invalid record")


def dimension(db: Session, dimension_id: str | None, expected_type: str | None = None):
    if not dimension_id:
        return None
    row = db.get(OperationalDimension, dimension_id)
    if not row or (expected_type and row.dimension_type != expected_type):
        raise HTTPException(422, f"Invalid {expected_type or 'classification'}")
    return row


def validate_item_classification(db: Session, data: dict):
    workspace = dimension(db, data.get("primary_workspace_id"), "workspace")
    item_type = dimension(db, data.get("item_type_id"), "item_type")
    if item_type:
        if not item_type.parent_id:
            raise HTTPException(422, "Item type is not connected to a record class")
        record_class = dimension(db, item_type.parent_id, "record_class")
        data["record_class_id"] = record_class.id
        if workspace and item_type.workspace_id and item_type.workspace_id != workspace.id:
            type_workspace = dimension(db, item_type.workspace_id, "workspace")
            if type_workspace.behavior_key != "shared":
                raise HTTPException(422, "Item type belongs to a different workspace")
    elif data.get("record_class_id"):
        dimension(db, data["record_class_id"], "record_class")
    if data.get("department_id"):
        department = dimension(db, data["department_id"])
        if department.dimension_type not in {"department", "outlet"}:
            raise HTTPException(422, "Invalid department or outlet")
    if data.get("cost_center_id"):
        dimension(db, data["cost_center_id"], "cost_center")
    if data.get("default_location_id") and not db.get(Location, data["default_location_id"]):
        raise HTTPException(422, "Default location not found")
    return workspace


def sync_primary_workspace(db: Session, item: Item):
    assignments = db.scalars(select(ItemWorkspaceAssignment).where(ItemWorkspaceAssignment.item_id == item.id)).all()
    by_workspace = {row.workspace_id: row for row in assignments}
    for row in assignments:
        row.is_primary = row.workspace_id == item.primary_workspace_id
    if item.primary_workspace_id and item.primary_workspace_id not in by_workspace:
        db.add(ItemWorkspaceAssignment(item_id=item.id, workspace_id=item.primary_workspace_id, is_primary=True))


@router.get("/categories", response_model=list[CategoryOut])
def list_categories(db: Session = Depends(get_db), _: User = Depends(require_permission("items.read"))):
    return db.scalars(select(Category).order_by(Category.sort_order, Category.name)).all()


@router.post("/categories", response_model=CategoryOut, status_code=201)
def create_category(p: CategoryCreate, db: Session = Depends(get_db), user: User = Depends(require_permission("items.*"))):
    require_global_operational_access(db, user)
    if p.parent_id and not db.get(Category, p.parent_id):
        raise HTTPException(422, "Parent category not found")
    return save(db, Category(name=p.name.strip(), description=p.description, parent_id=p.parent_id, sort_order=p.sort_order))


@router.get("/units", response_model=list[UnitOut])
def list_units(db: Session = Depends(get_db), _: User = Depends(require_permission("items.read"))):
    return db.scalars(select(UnitOfMeasure).order_by(UnitOfMeasure.code)).all()


@router.post("/units", response_model=UnitOut, status_code=201)
def create_unit(p: UnitCreate, db: Session = Depends(get_db), user: User = Depends(require_permission("items.*"))):
    require_global_operational_access(db, user)
    return save(db, UnitOfMeasure(code=p.code.upper().strip(), name=p.name.strip(), precision=p.precision))


@router.get("/locations", response_model=list[LocationOut])
def list_locations(db: Session = Depends(get_db), user: User = Depends(require_permission("locations.read"))):
    allowed = visible_location_ids(db, user)
    query = select(Location)
    if allowed is not None:
        query = query.where(Location.id.in_(allowed))
    return db.scalars(query.order_by(Location.code)).all()


@router.post("/locations", response_model=LocationOut, status_code=201)
def create_location(p: LocationCreate, db: Session = Depends(get_db), user: User = Depends(require_permission("locations.*"))):
    require_global_operational_access(db, user)
    if p.parent_id and not db.get(Location, p.parent_id):
        raise HTTPException(422, "Parent location not found")
    return save(db, Location(code=p.code.upper().strip(), name=p.name.strip(), location_type=p.location_type, parent_id=p.parent_id))


@router.get("/items", response_model=list[ItemOut])
def list_items(
    q: str | None = None,
    active: bool | None = True,
    workspace_id: str | None = None,
    record_class_id: str | None = None,
    item_type_id: str | None = None,
    unclassified: bool = False,
    db: Session = Depends(get_db),
    _: User = Depends(require_permission("items.read")),
):
    stmt = select(Item).order_by(Item.sku)
    if q:
        stmt = stmt.where((Item.sku.ilike(f"%{q}%")) | (Item.name.ilike(f"%{q}%")))
    if active is not None:
        stmt = stmt.where(Item.is_active == active)
    if workspace_id:
        stmt = stmt.where(Item.primary_workspace_id == workspace_id)
    if record_class_id:
        stmt = stmt.where(Item.record_class_id == record_class_id)
    if item_type_id:
        stmt = stmt.where(Item.item_type_id == item_type_id)
    if unclassified:
        stmt = stmt.where((Item.primary_workspace_id.is_(None)) | (Item.item_type_id.is_(None)) | (Item.record_class_id.is_(None)))
    return db.scalars(stmt).all()


@router.post("/items", response_model=ItemOut, status_code=201)
def create_item(p: ItemCreate, db: Session = Depends(get_db), user: User = Depends(require_permission("items.*"))):
    require_global_operational_access(db, user)
    if not db.get(Category, p.category_id) or not db.get(UnitOfMeasure, p.base_unit_id):
        raise HTTPException(422, "Category or unit not found")
    data = p.model_dump()
    if p.material_kind=='non_stocked' and p.track_stock:
        raise HTTPException(422,'On-demand components must not have physical stock balances')
    validate_item_classification(db, data)
    data["sku"] = p.sku.upper().strip()
    data["name"] = p.name.strip()
    item = Item(**data)
    db.add(item)
    try:
        db.flush()
        sync_primary_workspace(db, item)
        add_audit(db, actor_user_id=user.id, action="item.created", entity_type="item", entity_id=item.id, details={"sku": item.sku, "workspace_id": item.primary_workspace_id, "item_type_id": item.item_type_id})
        db.commit(); db.refresh(item); return item
    except IntegrityError:
        db.rollback(); conflict("Duplicate or invalid record")


@router.get("/items/catalogue-workspace")
def paged_item_catalogue(
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=25, ge=1, le=100),
    q: str | None = Query(default=None, max_length=100),
    workspace_id: str | None = None,
    material_kind: MaterialKind | None = None,
    include_inactive: bool = False,
    db: Session = Depends(get_db),
    _: User = Depends(require_permission("items.read")),
):
    """Bounded item list for the staff catalogue; legacy /items stays compatible.

    Summary is for the entire workspace and active-filter scope, not just the
    current page or search result, so the dashboard counts remain accurate.
    """
    filters = []
    if not include_inactive:
        filters.append(Item.is_active.is_(True))
    if workspace_id:
        filters.append(Item.primary_workspace_id == workspace_id)
    metrics = db.execute(
        select(
            func.count(Item.id),
            func.coalesce(func.sum(case((Item.is_active.is_(True), 1), else_=0)), 0),
            func.coalesce(func.sum(case((Item.track_stock.is_(True), 1), else_=0)), 0),
            func.coalesce(func.sum(case((
                (Item.primary_workspace_id.is_(None)) | (Item.item_type_id.is_(None)),
                1
            ), else_=0)), 0),
        ).where(*filters)
    ).one()
    search_filters = list(filters)
    if material_kind:search_filters.append(Item.material_kind==material_kind)
    if q and q.strip():
        term = f"%{q.strip()}%"
        search_filters.append((Item.sku.ilike(term)) | (Item.name.ilike(term)))
    total = db.scalar(select(func.count(Item.id)).where(*search_filters)) or 0
    rows = db.scalars(
        select(Item).where(*search_filters).order_by(Item.sku, Item.id)
        .offset((page - 1) * page_size).limit(page_size)
    ).all()
    return {
        "summary": {
            "catalogue_items": metrics[0], "active_items": metrics[1],
            "tracked_items": metrics[2], "unclassified_items": metrics[3],
        },
        "pagination": {
            "page": page, "page_size": page_size, "total": total,
            "has_previous": page > 1, "has_next": page * page_size < total,
        },
        "items": [ItemOut.model_validate(row).model_dump(mode="json") for row in rows],
    }


def _identity_owner(user: User = Depends(get_current_user)):
    if user.role != "owner":
        raise HTTPException(403, "Owner access required")
    return user


@router.post("/items/identity-import/preview")
def preview_ingredient_identity_import(p: IdentityBatch, db: Session = Depends(get_db), user: User = Depends(_identity_owner)):
    require_global_operational_access(db, user)
    result = describe_plan(plan_identity_batch(db, p.rows))
    return {**result, "preview_token": preview_token(p.rows, user.id)}


@router.post("/items/identity-import/apply")
def apply_ingredient_identity_import(p: IdentityApply, db: Session = Depends(get_db), user: User = Depends(_identity_owner)):
    require_global_operational_access(db, user)
    check_preview_token(p.rows, user.id, p.preview_token)
    try:
        lock_catalogue(db)
        result = apply_identity_batch(db, plan_identity_batch(db, p.rows), user.id)
        db.commit()
        return result
    except IntegrityError:
        db.rollback()
        raise HTTPException(409, "The catalogue changed. Preview again; no identities were created.") from None
    except HTTPException:
        db.rollback()
        raise


@router.get("/items/{item_id}", response_model=ItemDetail)
def item_detail(item_id: str, db: Session = Depends(get_db), user: User = Depends(require_permission("items.read"))):
    item = db.get(Item, item_id)
    if not item:
        raise HTTPException(404, "Item not found")
    category = db.get(Category, item.category_id); unit = db.get(UnitOfMeasure, item.base_unit_id)
    allowed = visible_location_ids(db, user)
    balances_query = select(StockBalance, Location).join(Location, Location.id == StockBalance.location_id).where(StockBalance.item_id == item.id)
    movements_query = select(StockMovement, StockDocument, Location).join(StockDocument, StockDocument.id == StockMovement.document_id).join(Location, Location.id == StockMovement.location_id).where(StockMovement.item_id == item.id)
    movement_count_query = select(func.count()).select_from(StockMovement).where(StockMovement.item_id == item.id)
    # Filter before limiting movements or aggregating financial values.
    if allowed is not None:
        balances_query = balances_query.where(StockBalance.location_id.in_(allowed))
        movements_query = movements_query.where(StockMovement.location_id.in_(allowed))
        movement_count_query = movement_count_query.where(StockMovement.location_id.in_(allowed))
    balance_rows = db.execute(balances_query.order_by(Location.code)).all()
    movement_rows = db.execute(movements_query.order_by(StockMovement.created_at.desc()).limit(25)).all()
    total_quantity = sum((Decimal(balance.quantity) for balance, _location in balance_rows), Decimal("0"))
    total_value = sum((Decimal(balance.quantity) * Decimal(balance.average_cost) for balance, _location in balance_rows), Decimal("0"))
    average_cost = total_value / total_quantity if total_quantity else Decimal(item.standard_cost or 0)
    return ItemDetail(
        item=item,
        category=category,
        base_unit=unit,
        totals={"quantity": total_quantity, "inventory_value": total_value, "average_cost": average_cost, "location_count": len(balance_rows), "movement_count": db.scalar(movement_count_query) or 0},
        balances=[ItemBalanceDetail(location_id=balance.location_id, location_code=location.code, location_name=location.name, quantity=balance.quantity, average_cost=balance.average_cost, inventory_value=Decimal(balance.quantity) * Decimal(balance.average_cost), updated_at=balance.updated_at) for balance, location in balance_rows],
        recent_movements=[ItemMovementDetail(id=movement.id, location_id=movement.location_id, location_name=location.name, document_number=document.document_number, document_type=document.document_type, quantity=movement.quantity, unit_cost=movement.unit_cost, reason=movement.reason, created_at=movement.created_at) for movement, document, location in movement_rows],
    )


@router.patch("/items/{item_id}", response_model=ItemOut)
def update_item(item_id: str, p: ItemUpdate, db: Session = Depends(get_db), user: User = Depends(require_permission("items.*"))):
    require_global_operational_access(db, user)
    item = db.get(Item, item_id)
    if not item:
        raise HTTPException(404, "Item not found")
    data = p.model_dump(exclude_unset=True)
    if "description" in data and (item.description or "").startswith(MARKER):
        provenance = "\n".join(item.description.splitlines()[:2])
        note = (data["description"] or "").strip()
        if note != provenance and not note.startswith(provenance + "\n"):
            data["description"] = provenance + ("\n" + note if note else "")
    if data.get('base_unit_id') and data['base_unit_id']!=item.base_unit_id:
        from app.models.production import Recipe,RecipeLine
        used=db.scalar(select(StockMovement.id).where(StockMovement.item_id==item.id).limit(1)) or db.scalar(
            select(RecipeLine.id).where(RecipeLine.ingredient_item_id==item.id).limit(1)) or db.scalar(
            select(Recipe.id).where(Recipe.output_item_id==item.id).limit(1))
        co_product=any(p.get('item_id')==item.id for products in db.scalars(select(Recipe.co_products)).all() for p in products)
        if used or co_product:conflict('An item referenced by stock history or a BOM cannot silently change base unit; use verified conversions or a controlled migration')
    if data.get('track_stock') is False and item.track_stock and db.scalar(select(StockBalance.id).where(StockBalance.item_id==item.id,StockBalance.quantity!=0).limit(1)):
        conflict('Reconcile physical stock before changing a stocked item to non-stocked')
    if data.get('material_kind',item.material_kind)=='non_stocked' and data.get('track_stock',item.track_stock):
        raise HTTPException(422,'On-demand components must not have physical stock balances')
    if data.get("category_id") and not db.get(Category, data["category_id"]):
        raise HTTPException(422, "Category not found")
    if data.get("base_unit_id") and not db.get(UnitOfMeasure, data["base_unit_id"]):
        raise HTTPException(422, "Unit not found")
    merged = {
        "primary_workspace_id": data.get("primary_workspace_id", item.primary_workspace_id),
        "item_type_id": data.get("item_type_id", item.item_type_id),
        "record_class_id": data.get("record_class_id", item.record_class_id),
        "department_id": data.get("department_id", item.department_id),
        "cost_center_id": data.get("cost_center_id", item.cost_center_id),
        "default_location_id": data.get("default_location_id", item.default_location_id),
    }
    validate_item_classification(db, merged)
    for key in merged:
        if key in data or key == "record_class_id" and data.get("item_type_id"):
            data[key] = merged[key]
    if "name" in data:
        data["name"] = data["name"].strip()
    if data.get("is_active") is False:
        balance_total = db.scalar(select(func.coalesce(func.sum(StockBalance.quantity), 0)).where(StockBalance.item_id == item.id)) or 0
        if Decimal(balance_total) != 0:
            conflict("Item with non-zero stock cannot be deactivated")
    changes = {key: {"from": str(getattr(item, key)), "to": str(value)} for key, value in data.items() if getattr(item, key) != value}
    for key, value in data.items():
        setattr(item, key, value)
    try:
        sync_primary_workspace(db, item)
        add_audit(db, actor_user_id=user.id, action="item.updated", entity_type="item", entity_id=item.id, details={"changes": changes})
        db.commit(); db.refresh(item); return item
    except IntegrityError:
        db.rollback(); conflict("Item update could not be saved")


@router.get("/stock/balances", response_model=list[BalanceOut])
def balances(item_id: str | None = None, location_id: str | None = None, low_stock: bool = False, db: Session = Depends(get_db), user: User = Depends(require_permission("inventory.read"))):
    allowed = visible_location_ids(db, user)
    if location_id:
        require_scoped_locations(db, user, {location_id})
    stmt = select(StockBalance)
    if allowed is not None:
        stmt = stmt.where(StockBalance.location_id.in_(allowed))
    if item_id: stmt = stmt.where(StockBalance.item_id == item_id)
    if location_id: stmt = stmt.where(StockBalance.location_id == location_id)
    rows = db.scalars(stmt.order_by(StockBalance.location_id, StockBalance.item_id)).all()
    if low_stock:
        items = {i.id: i for i in db.scalars(select(Item)).all()}; rows = [r for r in rows if Decimal(r.quantity) <= Decimal(items[r.item_id].minimum_stock)]
    return rows


@router.get("/stock/movements", response_model=list[MovementOut])
def movements(item_id: str | None = None, location_id: str | None = None, limit: int = Query(100, ge=1, le=500), db: Session = Depends(get_db), user: User = Depends(require_permission("inventory.read"))):
    allowed = visible_location_ids(db, user)
    if location_id:
        require_scoped_locations(db, user, {location_id})
    stmt = select(StockMovement)
    if allowed is not None:
        stmt = stmt.where(StockMovement.location_id.in_(allowed))
    if item_id: stmt = stmt.where(StockMovement.item_id == item_id)
    if location_id: stmt = stmt.where(StockMovement.location_id == location_id)
    return db.scalars(stmt.order_by(StockMovement.created_at.desc()).limit(limit)).all()


def post(kind, p, entries, user, db):
    try: return post_document(db, kind=kind, actor_id=user.id, entries=entries, reference=p.reference, notes=p.notes, idempotency_key=p.idempotency_key)
    except InventoryError as exc: conflict(exc)


@router.post("/stock/receipts", response_model=DocumentOut, status_code=201)
def receipt(p: ReceiptCreate, db: Session = Depends(get_db), user: User = Depends(require_permission("inventory.*"))): return post("receipt", p, receipt_entries(p.location_id, p.lines), user, db)


@router.post("/stock/issues", response_model=DocumentOut, status_code=201)
def issue(p: IssueCreate, db: Session = Depends(get_db), user: User = Depends(require_permission("inventory.*"))): return post("issue", p, issue_entries(p.location_id, p.lines), user, db)


@router.post("/stock/transfers", response_model=DocumentOut, status_code=201)
def transfer(p: TransferCreate, db: Session = Depends(get_db), user: User = Depends(require_permission("inventory.*"))):
    try: entries = transfer_entries(p.source_location_id, p.destination_location_id, p.lines)
    except InventoryError as exc: conflict(exc)
    return post("transfer", p, entries, user, db)


@router.post("/stock/adjustments", response_model=DocumentOut, status_code=201)
def adjustment(p: AdjustmentCreate, db: Session = Depends(get_db), user: User = Depends(require_permission("inventory.*"))):
    entries = [{"item_id": x.item_id, "location_id": p.location_id, "quantity": x.quantity_delta, "unit_cost": x.unit_cost, "reason": x.reason} for x in p.lines]
    return post("adjustment", p, entries, user, db)


def current_count_entries(db: Session, session: CountSession):
    balances = {b.item_id: Decimal(b.quantity) for b in db.scalars(select(StockBalance).where(StockBalance.location_id == session.location_id).with_for_update()).all()}
    entries = []
    for line in session.lines:
        if line.counted_quantity is None: continue
        delta = Decimal(line.counted_quantity) - balances.get(line.item_id, Decimal("0"))
        if delta: entries.append({"item_id": line.item_id, "location_id": session.location_id, "quantity": delta, "unit_cost": 0, "reason": "physical count variance"})
    return entries


def finalize_count(db: Session, session: CountSession, user: User):
    if has_pending_observations(db, session.id):
        raise HTTPException(409, "Pending observations need supervisor review before stock can be posted.")
    assert_count_snapshot_current(db, session)
    entries = current_count_entries(db, session)
    if entries:
        doc = post_document(db, kind="count_adjustment", actor_id=user.id, entries=entries, reference=session.count_number, commit=False)
        session.posted_document_id = doc.id
    session.status = "posted"
    add_audit(db, actor_user_id=user.id, action="count.posted", entity_type="count_session", entity_id=session.id, details={"line_count": len(entries)})


def serialize_count_for_read(session: CountSession, viewer: User) -> CountOut:
    """Keep blind-count snapshots out of every read and creation response."""
    result = CountOut.model_validate(session)
    if not has_permission(viewer.role, "inventory.read") or session.blind_count and session.status in {"open", "pending_approval", "survey_review"}:
        for line in result.lines:
            line.system_quantity = None
    return result


@router.post("/counts", response_model=CountOut, status_code=201)
def create_count(p: CountCreate, db: Session = Depends(get_db), user: User = Depends(require_permission("counts.create")), expected_actor: str | None = Header(default=None, alias="X-Inventory-Count-Actor")):
    check_count_actor(user.id, expected_actor)
    location = db.get(Location, p.location_id)
    if not location or not location.is_active: raise HTTPException(422, "Active location not found")
    require_scoped_locations(db, user, {p.location_id})
    if not has_permission(user.role, "inventory.read"):
        p.blind_count = True
    session = CountSession(count_number=next_document_number(db, "COUNT"), location_id=p.location_id, notes=p.notes, blind_count=p.blind_count, approval_threshold=p.approval_threshold, created_by_user_id=user.id); db.add(session); db.flush()
    items = db.scalars(select(Item).where(Item.is_active == True, Item.track_stock == True)).all(); balances = {b.item_id: b for b in db.scalars(select(StockBalance).where(StockBalance.location_id == p.location_id)).all()}
    for item in items: session.lines.append(CountLine(item_id=item.id, system_quantity=balances.get(item.id).quantity if balances.get(item.id) else 0))
    add_audit(db, actor_user_id=user.id, action="count.created", entity_type="count_session", entity_id=session.id, details={"blind_count": p.blind_count, "approval_threshold": str(p.approval_threshold)}); db.commit(); db.refresh(session); return serialize_count_for_read(session, user)


@router.get("/counts", response_model=list[CountOut])
def list_counts(db: Session = Depends(get_db), user: User = Depends(require_permission("counts.read"))):
    allowed = visible_location_ids(db, user)
    stmt = select(CountSession).options(selectinload(CountSession.lines))
    if allowed is not None:
        stmt = stmt.where(CountSession.location_id.in_(allowed))
    return [serialize_count_for_read(session, user) for session in db.scalars(stmt.order_by(CountSession.created_at.desc())).unique().all()]


@router.get("/counts/{count_id}/worksheet", response_model=CountWorksheet)
def count_worksheet(count_id: str, db: Session = Depends(get_db), user: User = Depends(require_permission("counts.read"))):
    session = db.scalar(select(CountSession).where(CountSession.id == count_id).options(selectinload(CountSession.lines)))
    if not session: raise HTTPException(404, "Count not found")
    require_scoped_locations(db, user, {session.location_id})
    return CountWorksheet(id=session.id, count_number=session.count_number, location_id=session.location_id, blind_count=session.blind_count, lines=[CountWorksheetLine(item_id=x.item_id, counted_quantity=x.counted_quantity, note=x.note) for x in session.lines])


@router.post("/counts/{count_id}/post", response_model=CountOut)
def post_count(count_id: str, p: CountSubmit, db: Session = Depends(get_db), user: User = Depends(require_permission("counts.submit"))):
    session = db.scalar(select(CountSession).where(CountSession.id == count_id).options(selectinload(CountSession.lines)).with_for_update())
    if not session: raise HTTPException(404, "Count not found")
    require_scoped_locations(db, user, {session.location_id})
    if session.status != "open": conflict("Count is not open")
    if has_pending_observations(db, session.id):
        raise HTTPException(409, "Pending observations need supervisor review before stock can be posted.")
    submitted = {x.item_id: x for x in p.lines}
    if len(submitted) != len(p.lines):
        raise HTTPException(422, "Duplicate count lines are not allowed")
    if set(submitted) != {line.item_id for line in session.lines}:
        raise HTTPException(422, "Count submission must include every item exactly once")
    max_variance = Decimal("0")
    for line in session.lines:
        entry = submitted[line.item_id]
        try:
            checked_quantity(entry.counted_quantity, db.get(UnitOfMeasure, db.get(Item, line.item_id).base_unit_id).precision)
        except ValueError as exc:
            raise HTTPException(422, str(exc))
        if line.checked_at is None or line.counted_quantity != entry.counted_quantity:
            line.checked_at = datetime.now(timezone.utc)
        line.counted_quantity = entry.counted_quantity
        line.counted_by_user_id = user.id
        line.note = entry.note
        max_variance = max(max_variance, abs(Decimal(entry.counted_quantity) - Decimal(line.system_quantity)))
    try:
        assert_count_snapshot_current(db, session)
        if count_requires_approval(role=user.role, max_variance=max_variance, approval_threshold=session.approval_threshold):
            session.status = "pending_approval"; add_audit(db, actor_user_id=user.id, action="count.approval_requested", entity_type="count_session", entity_id=session.id, details={"max_variance": str(max_variance)})
        else: finalize_count(db, session, user)
        db.commit(); db.refresh(session); return serialize_count_for_read(session, user)
    except (InventoryError, IntegrityError) as exc:
        db.rollback(); conflict(exc if isinstance(exc, InventoryError) else "Count could not be posted")


@router.post("/counts/{count_id}/approve", response_model=CountOut)
def approve_count(count_id: str, db: Session = Depends(get_db), user: User = Depends(require_permission("counts.approve"))):
    session = db.scalar(select(CountSession).where(CountSession.id == count_id).options(selectinload(CountSession.lines)).with_for_update())
    if not session: raise HTTPException(404, "Count not found")
    require_scoped_locations(db, user, {session.location_id})
    if session.status != "pending_approval": conflict("Count is not pending approval")
    if session.created_by_user_id == user.id or any(line.counted_by_user_id == user.id for line in session.lines) or entered_by(db, session.id, user.id): conflict("Count creator or entry operator cannot approve their own variance")
    try:
        session.approved_by_user_id = user.id; session.approved_at = datetime.now(timezone.utc); finalize_count(db, session, user); add_audit(db, actor_user_id=user.id, action="count.approved", entity_type="count_session", entity_id=session.id); db.commit(); db.refresh(session); return serialize_count_for_read(session, user)
    except (InventoryError, IntegrityError) as exc:
        db.rollback(); conflict(exc if isinstance(exc, InventoryError) else "Count approval failed")
