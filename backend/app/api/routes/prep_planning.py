"""Kitchen planning and observations, intentionally isolated from stock and POS."""
import re
from datetime import datetime, timedelta, timezone
from uuid import UUID

from fastapi import APIRouter, Depends, Header, HTTPException, Query
from pydantic import AwareDatetime, BaseModel, Field, StringConstraints, field_validator
from sqlalchemy import or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session
from typing import Annotated, Literal

from app.api.deps import require_permission
from app.core.roles import has_permission
from app.db.session import get_db
from app.models.inventory import Location
from app.models.kitchen_playbook import KitchenPlaybook
from app.models.prep_planning import (PrepBaseline, PrepCorrectionRequest, PrepCorrectionRevision,
                                     PrepObservation, PrepProductionDraft, PrepReviewReceipt)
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
    lot_evidence: Annotated[str, StringConstraints(strip_whitespace=True, max_length=300)] = ""

    @field_validator("prepared_at")
    @classmethod
    def preparation_cannot_be_in_future(cls, value: datetime) -> datetime:
        if value > datetime.now(timezone.utc) + timedelta(minutes=5):
            raise ValueError("Preparation time cannot be in the future.")
        return value.astimezone(timezone.utc)


def current_card(db, code, *, for_write=False):
    playbook = db.get(KitchenPlaybook, 1)
    row = next((r for r in playbook.payload["cards"] if r["code"] == code), None) if playbook else None
    if not row:
        raise HTTPException(404, "This recipe isn't in the current kitchen playbook.")
    if for_write and (not row["ingredients"] or re.search(
        r"\b(hold|held|archived?|unverified|not verified|do not use|withdrawn|obsolete|superseded)\b",
        row["label"], re.IGNORECASE,
    )):
        raise HTTPException(409, "This card is for reference only. Check the current recipe.")
    return playbook.edition


def view(row):
    return {**row.payload, "recorded_at": row.created_at.replace(tzinfo=timezone.utc).isoformat(),
            "recorded_by": row.actor, "edition": row.edition}


class ReviewReceiptInput(BaseModel):
    note: Annotated[str, StringConstraints(strip_whitespace=True, max_length=500)] = ""


class RequestCorrectionInput(BaseModel):
    reason: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=500)]


class CorrectActualsInput(BaseModel):
    actual_servings: Amount
    ingredients: list[Ingredient] = Field(min_length=1, max_length=40)
    lot_evidence: Annotated[str, StringConstraints(strip_whitespace=True, max_length=300)] = ""
    notes: Annotated[str, StringConstraints(strip_whitespace=True, max_length=500)] = ""


def correction_view(request, revision):
    if request is None:
        return None
    return {"reason": request.reason, "requested_by": request.requester,
            "requested_at": request.requested_at.replace(tzinfo=timezone.utc).isoformat(),
            "revision": ({"actuals": revision.payload, "submitted_by": revision.submitter,
                          "submitted_at": revision.submitted_at.replace(tzinfo=timezone.utc).isoformat()} if revision else None)}


def scoped_observation(db, user, observation_id, *, original_cook_only=False, lock=True):
    # All decisions on the same source serialize here in the production database.
    statement = select(PrepObservation).where(PrepObservation.id == str(observation_id))
    row = db.scalar(statement.with_for_update() if lock else statement)
    allowed = visible_location_ids(db, user)
    if row is None or (allowed is not None and row.location_id not in allowed) or (original_cook_only and row.user_id != user.id):
        raise HTTPException(404, "This prep record isn't available to your account.")
    return row


def check_actor(actor, user):
    if actor != user.id:
        raise HTTPException(409, "The signed-in account changed. Reopen this prep record.")


def receipt_view(receipt):
    if not receipt:
        return None
    return {"reviewer": receipt.reviewer, "reviewed_at": receipt.reviewed_at.replace(tzinfo=timezone.utc).isoformat(),
            "note": receipt.note}


@router.get("/review/queue")
def review_queue(status: Literal["waiting", "needs_correction", "reviewed"] = "waiting",
                 page: Annotated[int, Query(ge=1, le=1_000_000)] = 1,
                 db: Session = Depends(get_db), user: User = Depends(require_permission("inventory.*"))):
    allowed = visible_location_ids(db, user)
    correction_pending = (PrepCorrectionRequest.observation_id.is_not(None)
                          & PrepCorrectionRevision.observation_id.is_(None))
    filter_by_status = {
        "waiting": PrepReviewReceipt.observation_id.is_(None) & (or_(
            PrepCorrectionRequest.observation_id.is_(None), PrepCorrectionRevision.observation_id.is_not(None))),
        "needs_correction": PrepReviewReceipt.observation_id.is_(None) & correction_pending,
        "reviewed": PrepReviewReceipt.observation_id.is_not(None),
    }
    rows = (select(PrepObservation, Location.name, PrepReviewReceipt, PrepCorrectionRequest, PrepCorrectionRevision, PrepProductionDraft)
            .join(Location, PrepObservation.location_id == Location.id)
            .outerjoin(PrepReviewReceipt, PrepReviewReceipt.observation_id == PrepObservation.id)
            .outerjoin(PrepCorrectionRequest, PrepCorrectionRequest.observation_id == PrepObservation.id)
            .outerjoin(PrepCorrectionRevision, PrepCorrectionRevision.observation_id == PrepObservation.id)
            .outerjoin(PrepProductionDraft, PrepProductionDraft.observation_id == PrepObservation.id)
            .where(filter_by_status[status]))
    if allowed is not None:
        rows = rows.where(PrepObservation.location_id.in_(allowed))
    result = db.execute(rows.order_by(PrepObservation.created_at.desc(), PrepObservation.id.desc())
                        .offset((page - 1) * 25).limit(26)).all()
    return {
        "actor_id": user.id, "has_next": len(result) > 25,
        "rows": [{**view(row), "code": row.code, "location_name": location_name,
                  "review": receipt_view(receipt), "correction": correction_view(request, revision),
                  "production_draft_id": draft.observation_id if draft else None,
                  "posting_blockers": [
                      "No verified approved production recipe is linked to this prep record.",
                      "Recorded ingredient amounts and yield are not mapped to stock items and stock units.",
                      "Verify stock lot allocations where required. The recorded batch label and lot notes are evidence only.",
                  ]}
                 for row, location_name, receipt, request, revision, draft in result[:25]],
    }


@router.put("/review/{observation_id}/receipt")
def review_receipt(observation_id: UUID, payload: ReviewReceiptInput,
                   actor: Annotated[str, Header(alias="X-Prep-Actor")],
                   db: Session = Depends(get_db), user: User = Depends(require_permission("inventory.*"))):
    check_actor(actor, user)
    row = scoped_observation(db, user, observation_id)
    if db.get(PrepCorrectionRequest, row.id) and not db.get(PrepCorrectionRevision, row.id):
        raise HTTPException(409, "Wait for the cook to submit corrected actuals before reviewing this record.")
    prior = db.get(PrepReviewReceipt, row.id)
    if prior is not None:
        if prior.reviewer_id == user.id and prior.note == payload.note:
            return receipt_view(prior)
        raise HTTPException(409, "This prep record has already been reviewed. Refresh the queue.")
    receipt = PrepReviewReceipt(observation_id=row.id, reviewer_id=user.id, reviewer=user.full_name,
                                reviewed_at=datetime.now(timezone.utc), note=payload.note)
    db.add(receipt)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        prior = db.get(PrepReviewReceipt, row.id)
        if prior is not None and prior.reviewer_id == user.id and prior.note == payload.note:
            return receipt_view(prior)
        raise HTTPException(409, "This prep record has already been reviewed. Refresh the queue.") from None
    return receipt_view(receipt)


@router.put("/review/{observation_id}/correction-request")
def request_correction(observation_id: UUID, payload: RequestCorrectionInput,
                       actor: Annotated[str, Header(alias="X-Prep-Actor")],
                       db: Session = Depends(get_db), user: User = Depends(require_permission("inventory.*"))):
    check_actor(actor, user)
    row = scoped_observation(db, user, observation_id)
    prior = db.get(PrepCorrectionRequest, row.id)
    if prior and prior.requested_by == user.id and prior.reason == payload.reason:
        return correction_view(prior, db.get(PrepCorrectionRevision, row.id))
    if prior or db.get(PrepReviewReceipt, row.id):
        raise HTTPException(409, "This record has already been returned or reviewed.")
    request = PrepCorrectionRequest(observation_id=row.id, requested_by=user.id, requester=user.full_name,
                                    requested_at=datetime.now(timezone.utc), reason=payload.reason)
    db.add(request)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        prior = db.get(PrepCorrectionRequest, row.id)
        if prior and prior.requested_by == user.id and prior.reason == payload.reason:
            return correction_view(prior, db.get(PrepCorrectionRevision, row.id))
        raise HTTPException(409, "This record was already returned for correction.") from None
    return correction_view(request, None)


@router.put("/review/{observation_id}/corrected-actuals")
def submit_corrected_actuals(observation_id: UUID, payload: CorrectActualsInput,
                             actor: Annotated[str, Header(alias="X-Prep-Actor")],
                             db: Session = Depends(get_db), user: User = Depends(require_permission("prep.record"))):
    check_actor(actor, user)
    row = scoped_observation(db, user, observation_id, original_cook_only=True)
    request = db.get(PrepCorrectionRequest, row.id)
    prior = db.get(PrepCorrectionRevision, row.id)
    data = payload.model_dump(mode="json")
    if prior and prior.submitted_by == user.id and prior.payload == data:
        return correction_view(request, prior)
    if not request or prior or db.get(PrepReviewReceipt, row.id):
        raise HTTPException(409, "This prep record is not open for corrections.")
    original_actuals = {key: row.payload.get(key, "") for key in data}
    if data == original_actuals:
        raise HTTPException(422, "Change at least one amount, ingredient, lot note, or prep note.")
    revision = PrepCorrectionRevision(observation_id=row.id, submitted_by=user.id, submitter=user.full_name,
                                      submitted_at=datetime.now(timezone.utc), payload=data)
    db.add(revision)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        prior = db.get(PrepCorrectionRevision, row.id)
        if prior and prior.submitted_by == user.id and prior.payload == data:
            return correction_view(request, prior)
        raise HTTPException(409, "Corrected actuals were already submitted.") from None
    return correction_view(request, revision)


def draft_view(db, row, draft):
    receipt = db.get(PrepReviewReceipt, row.id)
    revision = db.get(PrepCorrectionRevision, row.id)
    request = db.get(PrepCorrectionRequest, row.id)
    # The source, its optional correction, and the review are all immutable.
    # Derive actuals from those records instead of duplicating typed values.
    keys = ("actual_servings", "ingredients", "lot_evidence", "notes")
    original = {key: row.payload.get(key, "") for key in keys}
    location = db.get(Location, row.location_id)
    return {"id": draft.observation_id, "name": row.payload["name"], "source_code": row.code,
            "source_edition": row.edition, "batch_label": row.batch_key,
            "location_id": row.location_id, "location_name": location.name if location else "Archived location",
            "prepared_at": row.payload["prepared_at"], "logged_by": row.actor,
            "review": receipt_view(receipt), "correction": correction_view(request, revision),
            "actuals": revision.payload if revision else original, "original": original,
            "expected_servings": row.payload.get("expected_servings"),
            "draft_created_by": draft.creator, "draft_created_at": draft.created_at.replace(tzinfo=timezone.utc).isoformat()}


@router.put("/review/{observation_id}/production-draft")
def open_production_draft(observation_id: UUID, actor: Annotated[str, Header(alias="X-Prep-Actor")],
                          db: Session = Depends(get_db), user: User = Depends(require_permission("inventory.*"))):
    check_actor(actor, user)
    row = scoped_observation(db, user, observation_id)
    receipt = db.get(PrepReviewReceipt, row.id)
    if receipt is None:
        raise HTTPException(409, "Review the latest submitted actuals before opening a Production draft.")
    draft = db.get(PrepProductionDraft, row.id)
    if draft is None:
        if current_card(db, row.code, for_write=True) != row.edition:
            raise HTTPException(409, "Check the current edition before creating a draft.")
        draft = PrepProductionDraft(observation_id=row.id, created_by=user.id, creator=user.full_name,
                                    created_at=datetime.now(timezone.utc))
        db.add(draft)
        try:
            db.commit()
        except IntegrityError:
            db.rollback()
            draft = db.get(PrepProductionDraft, row.id)
            if draft is None:
                raise HTTPException(409, "The draft could not be saved. Refresh and retry.") from None
    return draft_view(db, row, draft)


@router.get("/review/{observation_id}/production-draft")
def get_production_draft(observation_id: UUID, db: Session = Depends(get_db),
                         user: User = Depends(require_permission("inventory.*"))):
    row = scoped_observation(db, user, observation_id, lock=False)
    draft = db.get(PrepProductionDraft, row.id)
    if draft is None:
        raise HTTPException(404, "No Production draft exists for this prep record.")
    return draft_view(db, row, draft)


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
    records = db.scalars(entries.order_by(PrepObservation.created_at.desc(), PrepObservation.id).limit(50)).all()
    record_ids = [row.id for row in records]
    corrections = {row.observation_id: row for row in db.scalars(select(PrepCorrectionRequest).where(PrepCorrectionRequest.observation_id.in_(record_ids)))}
    revisions = {row.observation_id: row for row in db.scalars(select(PrepCorrectionRevision).where(PrepCorrectionRevision.observation_id.in_(record_ids)))}
    baseline = db.get(PrepBaseline, code)
    return {"actor_id": user.id, "edition": edition, "baseline": (baseline.payload if baseline and baseline.edition == edition else None),
            "can_edit": has_permission(user.role, "prep.manage"), "can_log": has_permission(user.role, "prep.record"),
            "locations": [{"id": l.id, "name": l.name} for l in db.scalars(locations)],
            "entries": [{**view(r), "correction": correction_view(corrections.get(r.id), revisions.get(r.id)),
                         "can_correct": r.user_id == user.id and has_permission(user.role, "prep.record")}
                        for r in records]}


@router.put("/{code}/baseline")
def put_baseline(code: Code, payload: Baseline, edition: Annotated[str, Query(max_length=60)], actor: Annotated[str, Header(alias="X-Prep-Actor")], db: Session = Depends(get_db),
                 user: User = Depends(require_permission("prep.manage"))):
    if actor != user.id:
        raise HTTPException(409, "The signed-in account changed. Reopen the recipe.")
    if current_card(db, code, for_write=True) != edition:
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
    # Keep empty optional evidence absent so an older exact request still retries.
    if not data["lot_evidence"]:
        del data["lot_evidence"]
    prior = db.get(PrepObservation, str(payload.id))
    if prior:
        if prior.user_id != user.id or prior.code != code or prior.edition != edition or prior.payload != data:
            raise HTTPException(409, "This batch reference is already in use.")
        require_scoped_locations(db, user, {prior.location_id})
        return view(prior)
    if current_card(db, code, for_write=True) != edition:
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
