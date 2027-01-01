from datetime import date, datetime, timezone
from decimal import Decimal
from typing import Literal

from fastapi import APIRouter, Depends, Header, HTTPException, Query
from pydantic import AwareDatetime, BaseModel, Field, model_validator, field_serializer
from sqlalchemy import func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, selectinload

from app.api.deps import require_permission
from app.core.roles import has_permission
from app.db.session import get_db
from app.models.inventory import CountException, CountLine, CountSession, Item, Location, StockBalance, UnitOfMeasure
from app.models.inventory_operations import InventoryLot, LotBalance, ItemBarcode
from app.models.user import User
from app.models.count_packages import CountPackageProfile
from app.services.controls import add_audit, add_notification
from app.services.inventory import InventoryError, assert_count_snapshot_current, count_requires_approval, post_document
from app.services.operational_authorization import require_scoped_locations, visible_location_ids
from app.services.count_entry import checked_quantity, count_unit_choices, entered_by, has_pending_observations, check_count_actor
from app.services.count_checklist import ingredient_checklist, verify_checklist_reference
from app.services.count_packages import (
    PackageInputs, PackagePreview, PackageProfileCreate, package_total, profile_payload, valid_package_base,
)

router = APIRouter(prefix="/counts", tags=["guided-counts"])


class CountComponent(BaseModel):
    unit_id: str
    quantity: Decimal = Field(ge=0)


class CountEntryUpdate(PackageInputs):
    item_id: str
    counted_quantity: Decimal | None = Field(default=None, ge=0)
    components: list[CountComponent] | None = Field(default=None, min_length=1, max_length=20)
    note: str | None = Field(default=None, max_length=240)
    previous_quantity: Decimal | None = None
    previous_note: str | None = None


class CountEntriesUpdate(BaseModel):
    lines: list[CountEntryUpdate] = Field(min_length=1)

    @model_validator(mode="after")
    def unique_items(self):
        ids = [line.item_id for line in self.lines]
        if len(ids) != len(set(ids)):
            raise ValueError("Duplicate count lines are not allowed")
        return self


class RecountRequest(BaseModel):
    item_ids: list[str] = Field(min_length=1)
    reason: str = Field(min_length=1, max_length=240)


def fail(status: int, message: str):
    raise HTTPException(status_code=status, detail=message)


def session_row(db: Session, count_id: str, lock: bool = False) -> CountSession | None:
    stmt = select(CountSession).where(CountSession.id == count_id).options(selectinload(CountSession.lines))
    if lock:
        stmt = stmt.with_for_update()
    return db.scalar(stmt)


def live_balances(db: Session, location_id: str) -> dict[str, Decimal]:
    return {
        row.item_id: Decimal(row.quantity)
        for row in db.scalars(select(StockBalance).where(StockBalance.location_id == location_id)).all()
    }


def iso_count_time(value: datetime | None) -> str | None:
    if value is None:
        return None
    return (value if value.tzinfo else value.replace(tzinfo=timezone.utc)).isoformat()


def serialize_session(db: Session, session: CountSession, viewer: User) -> dict:
    location = db.get(Location, session.location_id)
    item_ids = {line.item_id for line in session.lines}
    items = {row.id: row for row in db.scalars(select(Item).where(Item.id.in_(item_ids))).all()} if item_ids else {}
    current = live_balances(db, session.location_id)
    units = {row.id: row for row in db.scalars(select(UnitOfMeasure)).all()}
    choices = count_unit_choices(db, list(items.values()))
    barcodes: dict[str, list[str]] = {}
    for row in db.scalars(select(ItemBarcode).where(ItemBarcode.item_id.in_(item_ids))).all():
        barcodes.setdefault(row.item_id, []).append(row.barcode)
    lots: dict[str, list[dict]] = {}
    for lot in db.scalars(select(InventoryLot).join(LotBalance, LotBalance.lot_id == InventoryLot.id).where(
        LotBalance.location_id == session.location_id, InventoryLot.item_id.in_(item_ids)
    )).all():
        lots.setdefault(lot.item_id, []).append({"lot_number": lot.lot_number,
            "expiry_date": lot.expiry_date.isoformat() if lot.expiry_date else None, "status": lot.status})
    counted = 0
    variance_lines = 0
    absolute_variance = Decimal("0")
    value_variance = Decimal("0")
    # Always hide blind results while a count is open. During approval, only
    # an explicitly authorized approver receives the snapshot and variances.
    hide_blind_values = not has_permission(viewer.role, "inventory.read") or session.blind_count and (
        session.status == "open"
        or (session.status in {"pending_approval", "survey_review"} and not has_permission(viewer.role, "counts.approve"))
    )
    lines = []
    for line in sorted(session.lines, key=lambda row: items.get(row.item_id).sku if items.get(row.item_id) else row.item_id):
        item = items.get(line.item_id)
        counted_quantity = Decimal(line.counted_quantity) if line.counted_quantity is not None else None
        snapshot = Decimal(line.system_quantity)
        variance = counted_quantity - snapshot if counted_quantity is not None else None
        live = current.get(line.item_id, Decimal("0"))
        drift = live - snapshot
        if counted_quantity is not None:
            counted += 1
            if variance != 0:
                variance_lines += 1
                absolute_variance += abs(variance)
                value_variance += variance * Decimal(item.standard_cost or 0 if item else 0)
        lines.append({
            "id": line.id,
            "item_id": line.item_id,
            "sku": item.sku if item else line.item_id,
            "item_name": item.name if item else "Unknown item",
            "base_unit_code": units[item.base_unit_id].code if item else "",
            "unit_choices": choices.get(line.item_id, []),
            "barcodes": barcodes.get(line.item_id, []),
            "lots": lots.get(line.item_id, []),
            "system_quantity": None if hide_blind_values else str(snapshot),
            "snapshot_quantity": None if hide_blind_values else str(snapshot),
            "live_quantity": None if hide_blind_values else str(live),
            "counted_quantity": str(counted_quantity) if counted_quantity is not None else None,
            "variance_quantity": None if hide_blind_values else (str(variance) if variance is not None else None),
            "live_drift_quantity": None if hide_blind_values else str(drift),
            "note": line.note,
            "checked_at": iso_count_time(line.checked_at),
        })
    return {
        "id": session.id,
        "rendered_actor_id": viewer.id,
        "count_number": session.count_number,
        "location_id": session.location_id,
        "location_code": location.code if location else session.location_id,
        "location_name": location.name if location else "Unknown location",
        "status": session.status,
        "notes": session.notes,
        "blind_count": session.blind_count,
        "approval_threshold": str(session.approval_threshold),
        "created_by_user_id": session.created_by_user_id,
        "approved_by_user_id": session.approved_by_user_id,
        "approved_at": session.approved_at.isoformat() if session.approved_at else None,
        "created_at": session.created_at.isoformat(),
        "posted_document_id": session.posted_document_id,
        "progress": {
            "total_lines": len(lines),
            "counted_lines": counted,
            "remaining_lines": len(lines) - counted,
            "completion_percent": round((counted / len(lines) * 100), 1) if lines else 100,
            "variance_lines": None if hide_blind_values else variance_lines,
            "absolute_variance": None if hide_blind_values else str(absolute_variance),
            "estimated_value_variance": None if hide_blind_values else str(value_variance),
            "live_drift_lines": None if hide_blind_values else sum(1 for row in lines if Decimal(row["live_drift_quantity"]) != 0),
        },
        "lines": lines,
        "exceptions": [exception_payload(row) for row in db.scalars(select(CountException).where(
            CountException.count_session_id == session.id)).all()],
    }


def require_resolved_observations(db: Session, count_id: str):
    if has_pending_observations(db, count_id):
        fail(409, "Pending observations need supervisor review before stock can be posted.")


def finalize_count(db: Session, session: CountSession, user: User):
    require_resolved_observations(db, session.id)
    assert_count_snapshot_current(db, session)
    current = live_balances(db, session.location_id)
    entries = []
    for line in session.lines:
        if line.counted_quantity is None:
            continue
        delta = Decimal(line.counted_quantity) - current.get(line.item_id, Decimal("0"))
        if delta:
            balance = db.scalar(select(StockBalance).where(StockBalance.item_id == line.item_id, StockBalance.location_id == session.location_id))
            cost = Decimal(balance.average_cost) if balance else Decimal("0")
            entries.append({"item_id": line.item_id, "location_id": session.location_id, "quantity": delta, "unit_cost": cost, "reason": "physical count variance"})
    if entries:
        document = post_document(db, kind="count_adjustment", actor_id=user.id, entries=entries, reference=session.count_number, notes=session.notes, idempotency_key=f"count-post:{session.id}", commit=False)
        session.posted_document_id = document.id
    session.status = "posted"
    add_audit(db, actor_user_id=user.id, action="count.posted", entity_type="count_session", entity_id=session.id, details={"adjustment_lines": len(entries)})


@router.get("/ingredient-checklist")
def count_ingredient_names(db: Session = Depends(get_db), user: User = Depends(require_permission("counts.read"))):
    allowed = visible_location_ids(db, user)
    stmt = select(Location.id).where(Location.is_active.is_(True))
    if allowed is not None:
        stmt = stmt.where(Location.id.in_(allowed))
    if not db.scalar(stmt.limit(1)):
        fail(403, "An active count location must be assigned first")
    return ingredient_checklist()


@router.get("/workspace")
def count_workspace(
    page: int | None = Query(default=None, ge=1),
    page_size: int = Query(default=25, ge=1, le=100),
    q: str | None = Query(default=None, max_length=100),
    view: Literal["all", "active", "history", "open"] = "all",
    db: Session = Depends(get_db),
    user: User = Depends(require_permission("counts.read")),
):
    """Paged count summaries for the new staff UI, legacy list if page omitted.

    The paged variant avoids reading current stock for every historical count
    and does not disclose hidden blind-count values to counter/viewer roles.
    """
    allowed = visible_location_ids(db, user)
    stmt = select(CountSession)
    if allowed is not None:
        stmt = stmt.where(CountSession.location_id.in_(allowed))
    terminal = ("posted", "cancelled")
    if view == "active":
        stmt = stmt.where(CountSession.status.not_in(terminal))
    elif view == "history":
        stmt = stmt.where(CountSession.status.in_(terminal))
    elif view == "open":
        stmt = stmt.where(CountSession.status == "open")
    if q and q.strip():
        term = f"%{q.strip()}%"
        stmt = stmt.join(Location, Location.id == CountSession.location_id).where(
            or_(CountSession.count_number.ilike(term), Location.name.ilike(term), Location.code.ilike(term))
        )
    if page is None:
        sessions = db.scalars(stmt.options(selectinload(CountSession.lines)).order_by(CountSession.created_at.desc())).unique().all()
        return [serialize_session(db, session, user) for session in sessions]

    total = db.scalar(
        select(func.count()).select_from(
            stmt.with_only_columns(CountSession.id).order_by(None).subquery()
        )
    ) or 0
    sessions = db.scalars(
        stmt.options(selectinload(CountSession.lines))
        .order_by(CountSession.created_at.desc(), CountSession.id.desc())
        .offset((page - 1) * page_size).limit(page_size)
    ).unique().all()
    loc_ids = {session.location_id for session in sessions}
    locations = {row.id: row for row in db.scalars(select(Location).where(Location.id.in_(loc_ids))).all()} if loc_ids else {}
    count_ids = [session.id for session in sessions]
    observations_by_count = dict(db.execute(
        select(CountException.count_session_id, func.count())
        .where(CountException.count_session_id.in_(count_ids))
        .group_by(CountException.count_session_id)
    ).all()) if count_ids else {}
    rows = []
    for session in sessions:
        lines = session.lines
        hide = not has_permission(user.role, "inventory.read") or session.blind_count and (
            session.status == "open"
            or (session.status in {"pending_approval", "survey_review"} and not has_permission(user.role, "counts.approve"))
        )
        loc = locations.get(session.location_id)
        rows.append({
            "id": session.id,
            "count_number": session.count_number,
            "location_code": loc.code if loc else session.location_id,
            "location_name": loc.name if loc else "Unknown location",
            "status": session.status,
            "created_at": (session.created_at if session.created_at.tzinfo else session.created_at.replace(tzinfo=timezone.utc)).isoformat(),
            "progress": {
                "counted_lines": sum(line.counted_quantity is not None for line in lines),
                "total_lines": len(lines),
                "observations_saved": observations_by_count.get(session.id, 0),
                "variance_lines": None if hide else sum(
                    line.counted_quantity is not None
                    and Decimal(line.counted_quantity) != Decimal(line.system_quantity)
                    for line in lines
                ),
            },
        })
    return {
        "rows": rows,
        "pagination": {
            "page": page, "page_size": page_size, "total": total,
            "has_previous": page > 1, "has_next": page * page_size < total,
        },
    }

@router.get("/locations")
def count_location_choices(
    db: Session = Depends(get_db),
    user: User = Depends(require_permission("counts.read")),
):
    """Only names/codes for count setup; never stock balances or valuation."""
    allowed = visible_location_ids(db, user)
    stmt = select(Location).where(Location.is_active.is_(True))
    if allowed is not None:
        stmt = stmt.where(Location.id.in_(allowed))
    locations = db.scalars(stmt.order_by(Location.code)).all()
    return [
        {"id": row.id, "code": row.code, "name": row.name, "is_active": row.is_active}
        for row in locations
    ]


@router.get("/{count_id}/detail")
def count_detail(count_id: str, db: Session = Depends(get_db), user: User = Depends(require_permission("counts.read"))):
    session = session_row(db, count_id)
    if not session:
        fail(404, "Count session not found")
    require_scoped_locations(db, user, {session.location_id})
    return serialize_session(db, session, user)


@router.get("/{count_id}/offline-pack")
def offline_count_pack(count_id: str, db: Session = Depends(get_db), user: User = Depends(require_permission("counts.create"))):
    session = session_row(db, count_id)
    if not session:
        fail(404, "Count session not found")
    require_scoped_locations(db, user, {session.location_id})
    if session.status != "open":
        fail(409, "Prepare an open count before going offline")
    location = db.get(Location, session.location_id)
    # Deliberately omit worksheet snapshots, expected stock, costs, credentials
    # and other staff identities from the device copy.
    return {"schema_version": 1, "actor": {"id": user.id, "label": user.full_name},
            "count": {"id": session.id, "number": session.count_number,
                      "location_id": location.id, "location_label": f"{location.code} — {location.name}"},
            "catalogue": ingredient_checklist(), "prepared_at": datetime.now(timezone.utc).isoformat()}


def require_package_location(db: Session, user: User, location_id: str):
    require_scoped_locations(db, user, {location_id})
    assigned = visible_location_ids(db, user)
    if user.role == "counter" and (assigned is None or location_id not in assigned):
        fail(403, "A counter must be assigned to this count location to use package profiles")


def package_context(db: Session, count_id: str, item_id: str, user: User, *, lock: bool = False):
    session = session_row(db, count_id, lock=lock)
    if session is None:
        fail(404, "Count session not found")
    require_package_location(db, user, session.location_id)
    if session.status != "open":
        fail(409, "Only open count sessions can use package profiles")
    if not any(line.item_id == item_id for line in session.lines):
        fail(404, "Item is not part of this count")
    item = db.get(Item, item_id)
    unit = db.get(UnitOfMeasure, item.base_unit_id)
    try:
        valid_package_base(unit)
    except ValueError as exc:
        fail(422, str(exc))
    return session, unit


@router.get("/{count_id}/items/{item_id}/package-profiles")
def get_count_package_profiles(count_id: str, item_id: str, db: Session = Depends(get_db),
                               user: User = Depends(require_permission("counts.create"))):
    session, _ = package_context(db, count_id, item_id, user)
    return [profile_payload(row) for row in db.scalars(select(CountPackageProfile).where(
        CountPackageProfile.item_id == item_id, CountPackageProfile.location_id == session.location_id,
    ).order_by(CountPackageProfile.label_key))]


@router.post("/{count_id}/items/{item_id}/package-profiles")
def create_count_package_profile(count_id: str, item_id: str, payload: PackageProfileCreate,
                                 db: Session = Depends(get_db), user: User = Depends(require_permission("counts.create"))):
    session, _ = package_context(db, count_id, item_id, user, lock=True)
    if payload.density_g_per_ml is not None and not has_permission(user.role, "counts.approve"):
        fail(403, "Use a matching supervisor-verified setup or measure the actual liquid in mL.")
    if payload.density_g_per_ml is not None and not payload.density_confirmed:
        fail(422, "Confirm the exact verified density for this product before saving.")
    label_key = payload.package_label.casefold()
    query = select(CountPackageProfile).where(
        CountPackageProfile.item_id == item_id, CountPackageProfile.location_id == session.location_id,
        CountPackageProfile.label_key == label_key,
    )
    values = payload.model_dump(exclude={"package_label", "density_confirmed"})

    def verify_existing(row):
        if any(getattr(row, name) != value for name, value in values.items()):
            fail(409, "This package label already has different measurements. Use the saved profile or contact a supervisor.")
        if payload.density_confirmed and (not row.density_verified_at or not row.density_verified_by_user_id):
            row.density_verified_at = datetime.now(timezone.utc)
            row.density_verified_by_user_id = user.id
            add_audit(db, actor_user_id=user.id, action="count.package_density_verified", entity_type="count_session",
                      entity_id=session.id, details={"profile": profile_payload(row), "item_id": item_id,
                                                     "location_id": session.location_id})
            db.commit()
        return profile_payload(row)

    existing = db.scalar(query)
    if existing is not None:
        return verify_existing(existing)

    row = CountPackageProfile(
        item_id=item_id, location_id=session.location_id, package_label=payload.package_label, label_key=label_key,
        source_count_id=session.id, created_by_user_id=user.id,
        density_verified_at=datetime.now(timezone.utc) if payload.density_confirmed else None,
        density_verified_by_user_id=user.id if payload.density_confirmed else None, **values,
    )
    try:
        db.add(row)
        db.flush()
    except IntegrityError:
        db.rollback()
        package_context(db, count_id, item_id, user)
        existing = db.scalar(query)
        if existing is None:
            raise
        return verify_existing(existing)
    add_audit(db, actor_user_id=user.id, action="count.package_profile_created", entity_type="count_session",
              entity_id=session.id, details={"profile": profile_payload(row), "item_id": item_id,
                                             "location_id": session.location_id})
    db.commit()
    return profile_payload(row)


@router.post("/{count_id}/items/{item_id}/package-preview")
def preview_count_package(count_id: str, item_id: str, payload: PackagePreview, db: Session = Depends(get_db),
                          user: User = Depends(require_permission("counts.create"))):
    session, unit = package_context(db, count_id, item_id, user)
    try:
        total, net_weight, _ = package_total(db, payload, item_id=item_id, location_id=session.location_id, unit=unit)
    except ValueError as exc:
        fail(422, str(exc))
    return {"counted_quantity": str(total), "base_unit_code": unit.code, "net_weight_g": str(net_weight)}


@router.put("/{count_id}/entries")
def save_count_entries(count_id: str, payload: CountEntriesUpdate, db: Session = Depends(get_db), user: User = Depends(require_permission("counts.create")), expected_actor: str | None = Header(default=None, alias="X-Inventory-Count-Actor")):
    check_count_actor(user.id, expected_actor)
    session = session_row(db, count_id, lock=True)
    if not session:
        fail(404, "Count session not found")
    require_scoped_locations(db, user, {session.location_id})
    if session.status != "open":
        fail(409, "Only open count sessions can be edited")
    by_item = {line.item_id: line for line in session.lines}
    unknown = [line.item_id for line in payload.lines if line.item_id not in by_item]
    if unknown:
        fail(422, "One or more items do not belong to this count session")
    package_audit = []
    for entry in payload.lines:
        row = by_item[entry.item_id]
        if "previous_quantity" in entry.model_fields_set and (
            row.counted_quantity != entry.previous_quantity or row.note != entry.previous_note
        ):
            fail(409, "Another operator changed this count. Reload before saving.")
        item = db.get(Item, entry.item_id)
        unit = db.get(UnitOfMeasure, item.base_unit_id)
        quantity = entry.counted_quantity
        if entry.has_package_counts:
            if quantity is not None or entry.components is not None:
                fail(422, "Supply package measurements with an optional direct base amount, not another total")
            require_package_location(db, user, session.location_id)
            try:
                quantity, _net_weight, evidence = package_total(
                    db, entry, item_id=item.id, location_id=session.location_id, unit=unit
                )
            except ValueError as exc:
                fail(422, str(exc))
            package_audit.append({"item_id": item.id, "base_unit_code": unit.code,
                                  "counted_quantity": str(quantity), "direct_quantity": str(entry.direct_quantity)
                                  if entry.direct_quantity is not None else None, "evidence": evidence})
        elif entry.direct_quantity is not None:
            fail(422, "Use the regular count quantity unless package evidence is provided")
        if entry.components is not None:
            if quantity is not None:
                fail(422, "Supply either a base quantity or components")
            choices = {choice["unit_id"]: Decimal(choice["multiplier"]) for choice in count_unit_choices(db, [item])[item.id]}
            if any(part.unit_id not in choices for part in entry.components):
                fail(422, "Unit conversion is not verified for this item")
            quantity = sum((part.quantity * choices[part.unit_id] for part in entry.components), Decimal("0"))
        try:
            validated = checked_quantity(quantity, unit.precision)
            if validated is None:
                row.checked_at = None
            elif row.counted_quantity != validated or entry.has_package_counts or entry.components is not None:
                row.checked_at = datetime.now(timezone.utc)
            row.counted_quantity = validated
        except ValueError as exc:
            fail(422, str(exc))
        row.counted_by_user_id = user.id
        row.note = entry.note.strip() if entry.note else None
    add_audit(db, actor_user_id=user.id, action="count.entries_saved", entity_type="count_session", entity_id=session.id, details={"saved_lines": len(payload.lines), "entries": payload.model_dump(mode="json"),
                       **({"package_totals": package_audit} if package_audit else {})})
    db.commit()
    return serialize_session(db, session, user)


@router.post("/{count_id}/submit")
def submit_count(count_id: str, db: Session = Depends(get_db), user: User = Depends(require_permission("counts.submit")), expected_actor: str | None = Header(default=None, alias="X-Inventory-Count-Actor")):
    check_count_actor(user.id, expected_actor)
    session = session_row(db, count_id, lock=True)
    if not session:
        fail(404, "Count session not found")
    require_scoped_locations(db, user, {session.location_id})
    if session.status in {"pending_approval", "posted"}:
        return serialize_session(db, session, user)
    if session.status != "open":
        fail(409, "Only open count sessions can be submitted")
    require_resolved_observations(db, session.id)
    if not session.lines:
        fail(422, "No catalogue lines yet. Save physical observations for supervisor item mapping first.")
    missing = [line.item_id for line in session.lines if line.counted_quantity is None]
    if missing:
        fail(422, f"Count is incomplete: {len(missing)} item(s) remain uncounted")
    max_variance = max((abs(Decimal(line.counted_quantity) - Decimal(line.system_quantity)) for line in session.lines), default=Decimal("0"))
    try:
        assert_count_snapshot_current(db, session)
        if count_requires_approval(role=user.role, max_variance=max_variance, approval_threshold=session.approval_threshold):
            session.status = "pending_approval"
            add_audit(db, actor_user_id=user.id, action="count.approval_requested", entity_type="count_session", entity_id=session.id, details={"max_variance": str(max_variance)})
            add_notification(db, title="Count variance requires approval", message=f"{session.count_number} has a maximum quantity variance of {max_variance}.", severity="warning")
        else:
            finalize_count(db, session, user)
        db.commit()
        return serialize_session(db, session, user)
    except (InventoryError, IntegrityError) as exc:
        db.rollback()
        fail(409, str(exc))


@router.post("/{count_id}/recount")
def request_recount(count_id: str, payload: RecountRequest, db: Session = Depends(get_db), user: User = Depends(require_permission("counts.approve")), expected_actor: str | None = Header(default=None, alias="X-Inventory-Count-Actor")):
    check_count_actor(user.id, expected_actor)
    session = session_row(db, count_id, lock=True)
    if not session:
        fail(404, "Count session not found")
    require_scoped_locations(db, user, {session.location_id})
    if session.status != "pending_approval":
        fail(409, "Only counts pending approval can be returned for recount")
    by_item = {line.item_id: line for line in session.lines}
    unknown = [item_id for item_id in payload.item_ids if item_id not in by_item]
    if unknown:
        fail(422, "One or more recount items do not belong to this session")
    for item_id in payload.item_ids:
        by_item[item_id].counted_quantity = None
        by_item[item_id].checked_at = None
        by_item[item_id].note = f"Recount requested: {payload.reason}"
    session.status = "open"
    session.approved_by_user_id = None
    session.approved_at = None
    add_audit(db, actor_user_id=user.id, action="count.recount_requested", entity_type="count_session", entity_id=session.id, details={"item_ids": payload.item_ids, "reason": payload.reason})
    db.commit()
    return serialize_session(db, session, user)


@router.post("/{count_id}/approve-guided")
def approve_guided_count(count_id: str, db: Session = Depends(get_db), user: User = Depends(require_permission("counts.approve")), expected_actor: str | None = Header(default=None, alias="X-Inventory-Count-Actor")):
    check_count_actor(user.id, expected_actor)
    session = session_row(db, count_id, lock=True)
    if not session:
        fail(404, "Count session not found")
    require_scoped_locations(db, user, {session.location_id})
    if session.status == "posted":
        return serialize_session(db, session, user)
    if session.status != "pending_approval":
        fail(409, "Count is not pending approval")
    if session.created_by_user_id == user.id or any(line.counted_by_user_id == user.id for line in session.lines) or entered_by(db, session.id, user.id):
        fail(409, "Count creator or entry operator cannot approve their own variance")
    try:
        session.approved_by_user_id = user.id
        session.approved_at = datetime.now(timezone.utc)
        finalize_count(db, session, user)
        add_audit(db, actor_user_id=user.id, action="count.approved", entity_type="count_session", entity_id=session.id)
        db.commit()
        return serialize_session(db, session, user)
    except (InventoryError, IntegrityError) as exc:
        db.rollback()
        fail(409, str(exc))


@router.post("/{count_id}/cancel-guided")
def cancel_guided_count(count_id: str, db: Session = Depends(get_db), user: User = Depends(require_permission("counts.approve")), expected_actor: str | None = Header(default=None, alias="X-Inventory-Count-Actor")):
    check_count_actor(user.id, expected_actor)
    session = session_row(db, count_id, lock=True)
    if not session:
        fail(404, "Count session not found")
    require_scoped_locations(db, user, {session.location_id})
    if session.status not in {"open", "pending_approval", "survey_review"}:
        fail(409, "Only open or pending counts can be cancelled")
    session.status = "cancelled"
    add_audit(db, actor_user_id=user.id, action="count.cancelled", entity_type="count_session", entity_id=session.id)
    db.commit()
    return serialize_session(db, session, user)


class PhysicalObservation(BaseModel):
    captured_at: AwareDatetime | None = None
    review_key: str | None = Field(default=None, min_length=1, max_length=120)
    catalogue_sha256: str | None = Field(default=None, pattern="^[0-9a-f]{64}$")
    quantity:Decimal|None=Field(default=None,ge=0,max_digits=18,decimal_places=4)
    stock_form:str=Field(min_length=1,max_length=80)
    batch_label:str|None=Field(default=None,max_length=100)
    lot_number:str|None=Field(default=None,max_length=100)
    expiry_date:date|None=None

    @model_validator(mode="after")
    def valid_checklist_source(self):
        if bool(self.review_key) != bool(self.catalogue_sha256):
            raise ValueError("A checklist entry requires both its review key and source version")
        if self.review_key:
            verify_checklist_reference(self.review_key, self.catalogue_sha256)
        return self

    @field_serializer('quantity')
    def serialize_quantity(self,value):
        return str(value.normalize()) if value is not None else None


class ExceptionCreate(BaseModel):
    offline_actor_id: str | None = Field(default=None, max_length=36)
    physical_observation:PhysicalObservation|None=None
    request_key: str = Field(min_length=1, max_length=80)
    item_name: str = Field(min_length=1, max_length=180)
    category: str = Field(min_length=1, max_length=120)
    brand_pack: str = Field(min_length=1, max_length=180)
    observed_unit: str = Field(min_length=1, max_length=80)
    count_note: str = Field(min_length=1, max_length=500)


class ExceptionResolve(BaseModel):
    item_id: str | None = None
    reason: str = Field(min_length=1, max_length=500)


def exception_payload(row: CountException) -> dict:
    return {**{field: getattr(row, field) for field in (
        "id", "item_name", "category", "brand_pack", "observed_unit", "count_note",
        "status", "resolved_item_id", "resolution_note", "physical_observation"
    )}, "saved_at": iso_count_time(row.created_at)}


def observation_values(payload):
    values = payload.model_dump(mode="json")
    values.pop("offline_actor_id", None)
    physical = values.get("physical_observation")
    if physical and physical.get("captured_at") is None:
        physical.pop("captured_at", None)
    if physical and physical.get("review_key") is None:
        physical.pop("review_key", None)
        physical.pop("catalogue_sha256", None)
    return values


@router.post("/{count_id}/exceptions", status_code=201)
def report_count_exception(count_id: str, payload: ExceptionCreate, db: Session = Depends(get_db),
                           user: User = Depends(require_permission("counts.create"))):
    if payload.offline_actor_id and payload.offline_actor_id != user.id:
        fail(403, "Sign in with the staff account that recorded these offline counts")
    session = session_row(db, count_id, lock=True)
    if not session:
        fail(404, "Count session not found")
    require_scoped_locations(db, user, {session.location_id})
    existing = db.scalar(select(CountException).where(CountException.count_session_id == count_id,
        CountException.request_key == payload.request_key))
    if existing:
        if payload.offline_actor_id and existing.created_by_user_id != user.id:
            fail(409, "This saved observation belongs to a different staff account")
        if any(getattr(existing, field) != value for field, value in observation_values(payload).items()):
            fail(409, "Request key already used for a different observation")
        result = serialize_session(db, session, user)
        if payload.offline_actor_id:
            result["offline_ack"] = {"request_key": existing.request_key, "actor_id": existing.created_by_user_id, "count_id": count_id}
        return result
    if session.status != "open":
        fail(409, "Only open counts accept observations")
    if any(not value.strip() for value in payload.model_dump().values() if isinstance(value,str)):
        fail(422, "Observation fields cannot be blank")
    row = CountException(count_session_id=count_id, created_by_user_id=user.id, **observation_values(payload))
    db.add(row)
    db.flush()
    add_audit(db, actor_user_id=user.id, action="count.exception_reported", entity_type="count_session",
              entity_id=count_id, details={"exception_id": row.id})
    db.commit()
    result = serialize_session(db, session, user)
    if payload.offline_actor_id:
        result["offline_ack"] = {"request_key": row.request_key, "actor_id": row.created_by_user_id, "count_id": count_id}
    return result


@router.post("/{count_id}/exceptions/{exception_id}/resolve")
def resolve_count_exception(count_id: str, exception_id: str, payload: ExceptionResolve,
                            db: Session = Depends(get_db), user: User = Depends(require_permission("counts.approve"))):
    session = session_row(db, count_id, lock=True)
    if not session:
        fail(404, "Count session not found")
    require_scoped_locations(db, user, {session.location_id})
    row = db.get(CountException, exception_id)
    if not row or row.count_session_id != count_id:
        fail(404, "Count observation not found")
    if session.status not in {"open", "survey_review"} or row.status != "pending":
        fail(409, "Only pending observations in open or survey-review counts can be resolved")
    if not payload.reason.strip():
        fail(422, "Resolution reason is required")
    if payload.item_id:
        item = db.get(Item, payload.item_id)
        if not item or not item.is_active or not item.track_stock:
            fail(422, "Select an existing active stock item after duplicate review")
        line = next((line for line in session.lines if line.item_id == item.id), None)
        if line is None:
            balance = db.scalar(select(StockBalance).where(StockBalance.item_id == item.id,
                StockBalance.location_id == session.location_id))
            line = CountLine(item_id=item.id, system_quantity=balance.quantity if balance else 0)
            session.lines.append(line)
        # The observation never silently becomes stock. Staff must explicitly
        # recount the canonical line, including any quantity already entered.
        line.counted_quantity = None
        line.checked_at = None
        line.note = "Recount including resolved observation: " + row.item_name[:160]
        row.status = "mapped"
        row.resolved_item_id = item.id
    else:
        row.status = "excluded"
    row.resolution_note = payload.reason.strip()
    row.resolved_by_user_id = user.id
    add_audit(db, actor_user_id=user.id, action="count.exception_resolved", entity_type="count_session",
              entity_id=count_id, details={"exception_id": row.id, "item_id": payload.item_id, "reason": payload.reason})
    db.commit()
    return serialize_session(db, session, user)


@router.post("/{count_id}/handoff-observations")
def handoff_observations(count_id: str, db: Session = Depends(get_db), user: User = Depends(require_permission("counts.submit")), expected_actor: str | None = Header(default=None, alias="X-Inventory-Count-Actor")):
    check_count_actor(user.id, expected_actor)
    session = session_row(db, count_id, lock=True)
    if not session:
        fail(404, "Count session not found")
    require_scoped_locations(db, user, {session.location_id})
    if session.status == "survey_review":
        return serialize_session(db, session, user)
    if session.status != "open":
        fail(409, "Only open counts can be handed over")
    total = db.scalar(select(func.count()).select_from(CountException).where(
        CountException.count_session_id == count_id))
    if not total:
        fail(422, "Save at least one physical observation first")
    session.status = "survey_review"
    add_audit(db, actor_user_id=user.id, action="count.survey_handed_over", entity_type="count_session",
              entity_id=count_id, details={"observations": total, "stock_posted": False})
    add_notification(db, title="Physical stock survey ready for review",
                     message=f"{session.count_number}: verify items, units and recorded stock before any posting.", severity="info")
    db.commit()
    return serialize_session(db, session, user)


class SurveyReturn(BaseModel):
    reason: str = Field(min_length=3, max_length=240)


@router.post("/{count_id}/return-survey")
def return_survey(count_id: str, payload: SurveyReturn, db: Session = Depends(get_db), user: User = Depends(require_permission("counts.approve")), expected_actor: str | None = Header(default=None, alias="X-Inventory-Count-Actor")):
    check_count_actor(user.id, expected_actor)
    session = session_row(db, count_id, lock=True)
    if not session:
        fail(404, "Count session not found")
    require_scoped_locations(db, user, {session.location_id})
    if session.status != "survey_review":
        fail(409, "Only a handed-over survey can be returned")
    if not payload.reason.strip():
        fail(422, "Explain what needs counting or verification")
    session.status = "open"
    session.notes = ((session.notes or "") + "\nSupervisor return: " + payload.reason.strip()).strip()
    add_audit(db, actor_user_id=user.id, action="count.survey_returned", entity_type="count_session",
              entity_id=count_id, details={"reason": payload.reason.strip()})
    db.commit()
    return serialize_session(db, session, user)
