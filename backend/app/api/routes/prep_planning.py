"""Kitchen planning and observations, intentionally isolated from stock and POS."""
from datetime import datetime, timedelta, timezone
from uuid import UUID

from fastapi import APIRouter, Depends, Header, HTTPException, Query
from pydantic import AwareDatetime, BaseModel, Field, StringConstraints, field_validator
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session
from typing import Annotated

from app.api.deps import require_permission
from app.core.roles import has_permission
from app.db.session import get_db
from app.models.inventory import Location
from app.models.kitchen_playbook import KitchenPlaybook
from app.models.prep_planning import PrepBaseline, PrepObservation
from app.models.user import User
from app.services.operational_authorization import require_scoped_locations, visible_location_ids

router = APIRouter(prefix="/prep-planning", tags=["prep-planning"])
Code = Annotated[str, StringConstraints(min_length=1, max_length=60, pattern=r"^[A-Za-z0-9._-]+$")]
Positive = Annotated[float, Field(gt=0, le=1_000_000, allow_inf_nan=False)]
Amount = Annotated[float, Field(ge=0, le=1_000_000, allow_inf_nan=False)]


class Ingredient(BaseModel):
    name: str = Field(min_length=1, max_length=150)
    quantity: Amount
    unit: str = Field(min_length=1, max_length=24)


class Baseline(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    ingredients: list[Ingredient] = Field(min_length=1, max_length=40)
    servings: Positive | None = None


class Observation(BaseModel):
    id: UUID
    location_id: str = Field(min_length=1, max_length=36)
    batch_label: Annotated[str, StringConstraints(strip_whitespace=True, to_upper=True, min_length=3,
                                                 max_length=60, pattern=r"^[A-Za-z0-9][A-Za-z0-9._-]+$")]
    prepared_at: AwareDatetime
    name: str = Field(min_length=1, max_length=100)
    ingredients: list[Ingredient] = Field(min_length=1, max_length=40)
    actual_servings: Amount
    expected_servings: Amount | None = None
    notes: str = Field(default="", max_length=500)

    @field_validator("prepared_at")
    @classmethod
    def preparation_cannot_be_in_future(cls, value: datetime) -> datetime:
        if value > datetime.now(timezone.utc) + timedelta(minutes=5):
            raise ValueError("Preparation time cannot be in the future.")
        return value.astimezone(timezone.utc)


def current_card(db, code):
    playbook = db.get(KitchenPlaybook, 1)
    row = next((r for r in playbook.payload["cards"] if r["code"] == code), None) if playbook else None
    if not row:
        raise HTTPException(404, "This recipe isn't in the current kitchen playbook.")
    return playbook.edition


def view(row):
    return {**row.payload, "recorded_at": row.created_at.replace(tzinfo=timezone.utc).isoformat(),
            "recorded_by": row.actor, "edition": row.edition}


@router.get("/{code}")
def get_planning(code: Code, db: Session = Depends(get_db), user: User = Depends(require_permission("recipes.read"))):
    edition = current_card(db, code)
    allowed = visible_location_ids(db, user)
    locations = select(Location).where(Location.is_active.is_(True)).order_by(Location.name)
    entries = select(PrepObservation).where(PrepObservation.code == code)
    if allowed is not None:
        locations = locations.where(Location.id.in_(allowed))
        entries = entries.where(PrepObservation.location_id.in_(allowed))
    if not has_permission(user.role, "prep.manage"):
        entries = entries.where(PrepObservation.user_id == user.id)
    baseline = db.get(PrepBaseline, code)
    return {"actor_id": user.id, "edition": edition, "baseline": (baseline.payload if baseline and baseline.edition == edition else None),
            "can_edit": has_permission(user.role, "prep.manage"), "can_log": has_permission(user.role, "prep.record"),
            "locations": [{"id": l.id, "name": l.name} for l in db.scalars(locations)],
            "entries": [view(r) for r in db.scalars(entries.order_by(PrepObservation.created_at.desc(), PrepObservation.id).limit(50))]}


@router.put("/{code}/baseline")
def put_baseline(code: Code, payload: Baseline, edition: Annotated[str, Query(max_length=60)], actor: Annotated[str, Header(alias="X-Prep-Actor")], db: Session = Depends(get_db),
                 user: User = Depends(require_permission("prep.manage"))):
    if actor != user.id:
        raise HTTPException(409, "The signed-in account changed. Reopen the recipe.")
    if current_card(db, code) != edition:
        raise HTTPException(409, "The playbook changed. Reopen this recipe before saving.")
    if visible_location_ids(db, user) is not None:
        raise HTTPException(403, "A shared baseline needs unrestricted access.")
    if not any(i.quantity > 0 for i in payload.ingredients):
        raise HTTPException(422, "At least one baseline amount must be greater than zero.")
    db.merge(PrepBaseline(code=code, edition=edition, payload=payload.model_dump()))
    db.commit()
    return payload


@router.post("/{code}/observations", status_code=201)
def record_prep(code: Code, payload: Observation, edition: Annotated[str, Query(max_length=60)], actor: Annotated[str, Header(alias="X-Prep-Actor")], db: Session = Depends(get_db),
                user: User = Depends(require_permission("prep.record"))):
    if actor != user.id:
        raise HTTPException(409, "The signed-in account changed. Reopen the recipe.")
    data = payload.model_dump(mode="json")
    prior = db.get(PrepObservation, str(payload.id))
    if prior:
        if prior.user_id != user.id or prior.code != code or prior.edition != edition or prior.payload != data:
            raise HTTPException(409, "This batch reference is already in use.")
        require_scoped_locations(db, user, {prior.location_id})
        return view(prior)
    if current_card(db, code) != edition:
        raise HTTPException(409, "The playbook changed. Reopen this recipe before recording.")
    require_scoped_locations(db, user, {payload.location_id})
    location = db.get(Location, payload.location_id)
    if not location or not location.is_active:
        raise HTTPException(422, "Choose an active preparation location.")
    row = PrepObservation(id=str(payload.id), code=code, edition=edition, user_id=user.id,
                          location_id=location.id, batch_key=payload.batch_label, actor=user.full_name,
                          created_at=datetime.now(timezone.utc), payload=data)
    db.add(row)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        row = db.get(PrepObservation, str(payload.id))
        if not row or row.user_id != user.id or row.code != code or row.edition != edition or row.payload != data:
            raise HTTPException(409, {"code": "PREP_BATCH_ALREADY_LOGGED",
                                      "message": "This batch label is already recorded at this location. Check the prep log or ask the owner instead of entering it again."})
    return view(row)
