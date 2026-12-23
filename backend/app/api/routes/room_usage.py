"""Staged room consumables issue, enabled only by owner-verified configuration.

One immutable actual-quantity report per turnover. No deductions from status changes,
no package defaults, reusable linen, lot-managed items or corrections on this endpoint.
"""
import hmac
import json
import os
from decimal import Decimal
from typing import Annotated
from fastapi import APIRouter, Depends, Header, HTTPException
from pydantic import BaseModel, ConfigDict, Field, StringConstraints
from sqlalchemy import select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session
from app.db.session import get_db
from app.models.inventory import Item, Location, UnitOfMeasure, StockDocument
from app.models.user import User
from app.services.inventory import InventoryError, post_document
from app.services.controls import add_audit

router = APIRouter(prefix="/integrations/room-usage", tags=["room-usage"])
ACTOR_ID = "b74cb83d-eab4-4d35-bbb8-2291a984c401"

def authorize(x_integration_api_key: str | None = Header(default=None)):
    key = os.getenv("ROOM_USAGE_COMMAND_KEY", "").strip()
    if len(key) < 32:
        raise HTTPException(503, "Room supplies are not configured")
    if not x_integration_api_key or not hmac.compare_digest(key, x_integration_api_key):
        raise HTTPException(401, "Room supplies credential is invalid")

def configuration(db):
    try:
        config = json.loads(os.environ["ROOM_USAGE_APPROVED_CONSUMABLES_JSON"])
        location_id = config["location_id"]
        item_ids = config["item_ids"]
        assert type(location_id) is str and type(item_ids) is list and item_ids and all(type(i) is str for i in item_ids)
        assert len(set(item_ids)) == len(item_ids)
        location = db.get(Location, location_id)
        assert location and location.is_active
        items = {}
        for i in item_ids:
            item = db.get(Item, i)
            assert item and item.track_stock and item.is_active and not item.allow_negative_stock
            assert item.default_location_id == location_id
            unit = db.get(UnitOfMeasure, item.base_unit_id)
            assert unit and unit.is_active
            items[i] = (item, unit)
        return location, items
    except (AssertionError, KeyError, TypeError, ValueError):
        raise HTTPException(503, "Room supplies require an approved stock location and consumables list")

class Line(BaseModel):
    model_config = ConfigDict(extra="forbid")
    item_id: str
    quantity: Annotated[Decimal, Field(gt=0, max_digits=18, decimal_places=4, allow_inf_nan=False)]

class Usage(BaseModel):
    model_config = ConfigDict(extra="forbid")
    turnover_id: Annotated[int, Field(gt=0)]
    room_id: Annotated[int, Field(gt=0)]
    service_date: Annotated[str, StringConstraints(pattern=r"^\d{4}-\d{2}-\d{2}$")]
    cycle: Annotated[int, Field(gt=0)]
    operations_user_id: Annotated[int, Field(gt=0)]
    operations_user_name: Annotated[str, StringConstraints(min_length=1,max_length=180)]
    approved_by_id: Annotated[int, Field(gt=0)]
    approved_by_name: Annotated[str, StringConstraints(min_length=1,max_length=180)]
    lines: Annotated[list[Line], Field(min_length=1,max_length=40)]

@router.post("/catalog")
def catalog(db: Session = Depends(get_db), _=Depends(authorize)):
    loc, items = configuration(db)
    return {"location":loc.name,"items":[{"id":i,"name":item.name,"unit":unit.code} for i,(item,unit) in items.items()]}

def principal(db):
    actor = db.get(User, ACTOR_ID)
    if not actor:
        actor = User(id=ACTOR_ID, email="room-usage-posting@system.invalid",full_name="Room consumables posting service",
                     password_hash="NO_LOGIN",role="internal_room_usage_service",is_active=False)
        db.add(actor)
        db.flush()
    if actor.is_active or actor.role != "internal_room_usage_service":
        raise HTTPException(503,"Room supplies posting configuration is invalid")
    return actor.id

def result(doc):
    return {"status":"recorded","record_id":doc.id}

@router.post("/issue")
def issue(p: Usage, db: Session = Depends(get_db), _=Depends(authorize)):
    loc, items = configuration(db)
    if p.operations_user_id == p.approved_by_id:
        raise HTTPException(403,"A different lead must approve actual usage")
    if len({line.item_id for line in p.lines}) != len(p.lines):
        raise HTTPException(422,"Combine duplicate supply lines")
    entries=[]
    for line in sorted(p.lines,key=lambda x:x.item_id):
        if line.item_id not in items:
            raise HTTPException(422,"Only approved room consumables may be recorded")
        item,unit=items[line.item_id]
        if line.quantity != line.quantity.quantize(Decimal(1).scaleb(-min(4,unit.precision))):
            raise HTTPException(422,"Quantity does not match the item's stock unit")
        entries.append({"item_id":item.id,"location_id":loc.id,"quantity":-line.quantity,
                        "reason":"Actual room consumables used"})
    key=f"operations:room-usage:{p.turnover_id}"
    reference=f"operations:turnover:{p.turnover_id}"
    notes=json.dumps({"room_id":p.room_id,"service_date":p.service_date,"cycle":p.cycle,
                      "operations_user_id":p.operations_user_id,"operations_user_name":p.operations_user_name,
                      "approved_by_id":p.approved_by_id,"approved_by_name":p.approved_by_name},
                     sort_keys=True,separators=(",",":"))
    try:
        if db.bind is not None and db.bind.dialect.name == "postgresql":
            db.execute(text("select pg_advisory_xact_lock(hashtext(:key))"), {"key":key})
        actor=principal(db)
        existing=db.scalar(select(StockDocument).where(StockDocument.idempotency_key==key))
        doc=post_document(db,kind="issue",actor_id=actor,entries=entries,reference=reference,notes=notes,idempotency_key=key,commit=False)
        if not existing:
            add_audit(db,actor_user_id=actor,action="room_usage.recorded",entity_type="stock_document",entity_id=doc.id,
                      details=json.loads(notes))
        db.commit()
        return result(doc)
    except InventoryError as exc:
        db.rollback()
        if "Lot-tracked stock" in str(exc):
            raise HTTPException(409,"Lot-tracked supplies require the verified lot; ask your manager to reconcile. No stock was deducted.")
        raise HTTPException(409,"Room supplies already recorded or unavailable. Ask your manager to reconcile; do not enter again.")
    except IntegrityError:
        db.rollback()
        raise HTTPException(409,"Room supplies confirmation could not be completed; retry the same record.")
