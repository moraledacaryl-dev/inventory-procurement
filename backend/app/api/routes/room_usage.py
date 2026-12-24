"""Audited, owner-calibrated, room consumables only. No deductions from cleaning state."""
import hmac
import json
import os
from decimal import Decimal
from datetime import date
from typing import Annotated, Literal
from fastapi import APIRouter, Depends, Header, HTTPException
from pydantic import BaseModel, ConfigDict, Field, StrictBool, StringConstraints
from sqlalchemy import select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session
from app.db.session import get_db
from app.models.inventory import Item, Location, UnitOfMeasure, StockDocument, StockMovement
from app.models.classification import OperationalDimension
from app.models.room_usage import RoomUsageConfiguration as Config
from app.models.user import User
from app.models.inventory_operations import InventoryLot,LotBalance
from app.api.deps import get_current_user
from app.services.inventory import InventoryError, post_document, _balance
from app.services.controls import add_audit

router=APIRouter(tags=["room-usage"])
ACTOR_ID="b74cb83d-eab4-4d35-bbb8-2291a984c401"

def fail(code,message):raise HTTPException(code,message)
def authorize(x_integration_api_key:str|None=Header(default=None)):
    key=os.getenv("ROOM_USAGE_COMMAND_KEY","").strip()
    if len(key)<32:fail(503,"Room supplies are not configured")
    if not x_integration_api_key or not hmac.compare_digest(key,x_integration_api_key):fail(401,"Room supplies credential is invalid")
def owner(user=Depends(get_current_user)):
    if user.role!="owner":fail(403,"Owner access required")
    return user

def lock(db,key):
    if db.bind is not None and db.bind.dialect.name=="postgresql":
        db.execute(text("select pg_advisory_xact_lock(hashtext(:key))"),{"key":key})

def latest(db):
    return db.scalar(select(Config).order_by(Config.revision.desc()).limit(1))

def item_valid(db,item,location_id):
    if not item or not item.track_stock or not item.is_active or item.allow_negative_stock or item.default_location_id!=location_id:return False
    typ=db.get(OperationalDimension,item.item_type_id) if item.item_type_id else None
    rc=db.get(OperationalDimension,item.record_class_id) if item.record_class_id else None
    unit=db.get(UnitOfMeasure,item.base_unit_id)
    return bool(typ and typ.is_active and typ.behavior_key=="hotel_consumable" and rc and rc.is_active and rc.behavior_key=="stock_consumable" and unit and unit.is_active)

class Calibration(BaseModel):
    model_config=ConfigDict(extra="forbid")
    expected_revision:Annotated[int,Field(ge=0)]
    enabled:StrictBool
    location_id:str
    item_ids:Annotated[list[str],Field(max_length=200)]
    physical_location_and_consumables_verified:StrictBool

def config_view(c):
    return {"revision":c.revision,"enabled":c.enabled,"location_id":c.location_id,"item_ids":c.item_ids} if c else {"revision":0,"enabled":False,"location_id":"","item_ids":[]}

@router.get("/room-usage-configuration")
def config_get(db:Session=Depends(get_db),_=Depends(owner)):
    c=latest(db)
    locations=[{"id":l.id,"name":l.name} for l in db.scalars(select(Location).where(Location.is_active==True).order_by(Location.name)).all()]
    options=[]
    for item in db.scalars(select(Item).where(Item.is_active==True,Item.track_stock==True)).all():
        if item.default_location_id and item_valid(db,item,item.default_location_id):
            unit=db.get(UnitOfMeasure,item.base_unit_id)
            options.append({"id":item.id,"name":item.name,"unit":unit.code,"location_id":item.default_location_id})
    return {**config_view(c),"locations":locations,"eligible_items":options}

@router.put("/room-usage-configuration")
def config_put(p:Calibration,db:Session=Depends(get_db),user=Depends(owner)):
    lock(db,"room-usage-calibration")
    current=latest(db)
    if p.expected_revision!=(current.revision if current else 0):fail(409,"Configuration changed; refresh before saving")
    loc=db.get(Location,p.location_id)
    if not loc or not loc.is_active:fail(422,"Choose the actual active Housekeeping stock location")
    if not p.physical_location_and_consumables_verified:fail(422,"Confirm the physical location and consumable classification; exclude reusable linen")
    if len(set(p.item_ids))!=len(p.item_ids) or (p.enabled and not p.item_ids):fail(422,"Choose at least one unique classified consumable")
    if any(not item_valid(db,db.get(Item,i),loc.id) for i in p.item_ids):fail(422,"An item is not an active classified consumable at this location")
    c=Config(revision=p.expected_revision+1,enabled=p.enabled,location_id=loc.id,item_ids=sorted(p.item_ids),authorized_by=user.id)
    try:
        db.add(c);db.flush()
        add_audit(db,actor_user_id=user.id,action="room_usage.calibration_authorized",entity_type="room_usage_configuration",entity_id=str(c.revision),details={"previous_revision":p.expected_revision,**config_view(c)})
        db.commit()
    except IntegrityError:db.rollback();fail(409,"Configuration changed; refresh before saving")
    return config_view(c)

def configuration(db,c):
    if not c or not c.enabled:fail(503,"Owner has not enabled room supplies")
    loc=db.get(Location,c.location_id)
    if not loc or not loc.is_active:fail(503,"Room supplies require the approved active location")
    items={}
    for i in c.item_ids:
        item=db.get(Item,i)
        if not item_valid(db,item,loc.id):fail(503,"Owner must update invalid consumable classification")
        items[i]=(item,db.get(UnitOfMeasure,item.base_unit_id))
    return loc,items

class Line(BaseModel):
    model_config=ConfigDict(extra="forbid")
    item_id:str
    lot_id:str|None=None
    unit:str|None=None
    quantity:Annotated[Decimal,Field(gt=0,max_digits=18,decimal_places=4,allow_inf_nan=False)]
class Usage(BaseModel):
    model_config=ConfigDict(extra="forbid")
    turnover_id:Annotated[int,Field(gt=0)]
    room_id:Annotated[int,Field(gt=0)]
    service_date:Annotated[str,StringConstraints(pattern=r"^\d{4}-\d{2}-\d{2}$")]
    cycle:Annotated[int,Field(gt=0)]
    operations_user_id:Annotated[int,Field(gt=0)]
    operations_user_name:Annotated[str,StringConstraints(min_length=1,max_length=180)]
    approved_by_id:Annotated[int,Field(gt=0)]
    approved_by_name:Annotated[str,StringConstraints(min_length=1,max_length=180)]
    approved_by_role:Literal["owner","lead","manager","admin","housekeeper"]
    configuration_revision:Annotated[int,Field(gt=0)]
    usage_revision:Annotated[int,Field(gt=0)]=1
    original_record_id:str|None=None
    mode:Literal["initial","additional","return"]="initial"
    reason:Annotated[str,StringConstraints(max_length=300)]=""
    lines:Annotated[list[Line],Field(min_length=1,max_length=40)]

@router.post("/integrations/room-usage/catalog")
def catalog(db:Session=Depends(get_db),_=Depends(authorize)):
    c=latest(db);loc,items=configuration(db,c)
    rows=[]
    for i,(item,unit) in items.items():
        lots=db.scalars(select(InventoryLot).join(LotBalance,LotBalance.lot_id==InventoryLot.id).where(InventoryLot.item_id==i,LotBalance.location_id==loc.id)).all()
        options=[{"id":lot.id,"number":lot.lot_number,"expiry":str(lot.expiry_date) if lot.expiry_date else None} for lot in lots if lot.status=="active" and (not lot.expiry_date or lot.expiry_date>=date.today())]
        rows.append({"id":i,"name":item.name,"unit":unit.code,"precision":min(4,unit.precision),"lot_required":bool(lots),"lots":options})
    return {"configuration_revision":c.revision,"location":loc.name,"items":rows}

def principal(db):
    actor=db.get(User,ACTOR_ID)
    if not actor:
        actor=User(id=ACTOR_ID,email="room-usage-posting@system.invalid",full_name="Room consumables posting service",password_hash="NO_LOGIN",role="internal_room_usage_service",is_active=False)
        db.add(actor);db.flush()
    if actor.is_active or actor.role!="internal_room_usage_service":fail(503,"Room supplies posting configuration is invalid")
    return actor.id

def result(doc):return {"status":"recorded","record_id":doc.id}
def key_for(turnover_id,revision):
    base=f"operations:room-usage:{turnover_id}"
    return base if revision==1 else base+f":revision:{revision}"

def prior_movements(db,p,loc_id):
    original=db.get(StockDocument,p.original_record_id) if p.original_record_id else None
    if not original or original.idempotency_key!=key_for(p.turnover_id,1):fail(422,"Supplement must reference original turnover usage")
    if p.usage_revision<2 or not p.reason.strip():fail(422,"A supplemental usage revision needs an actual reason")
    origin=json.loads(original.notes)
    if any(origin.get(k)!=v for k,v in {"room_id":p.room_id,"service_date":p.service_date,"cycle":p.cycle}.items()):fail(422,"Original turnover identity changed")
    prior=[]
    for revision in range(1,p.usage_revision):
        doc=db.scalar(select(StockDocument).where(StockDocument.idempotency_key==key_for(p.turnover_id,revision)))
        if not doc:fail(409,"Previous usage revision is not posted")
        if any(m.location_id!=loc_id for m in doc.movements):fail(409,"Original stock location changed; manager reconciliation required")
        raw=json.loads(doc.notes)
        ordered=sorted(doc.movements,key=lambda m:m.line_number)
        lines=raw.get("lines",[])
        if len(lines)!=len(ordered):fail(409,"Original usage predates verified line records; manager reconciliation required")
        prior.extend((m,line.get("lot_id")) for m,line in zip(ordered,lines))
    return prior

@router.post("/integrations/room-usage/issue")
def issue(p:Usage,db:Session=Depends(get_db),_=Depends(authorize)):
    if p.mode=="return" and p.approved_by_role!="owner":fail(403,"Owner must approve physical stock correction")
    # Only the private Operations command can attest to a named worker confirmation.
    if p.approved_by_role=="housekeeper":
        if (p.operations_user_id,p.operations_user_name)!=(p.approved_by_id,p.approved_by_name):
            fail(403,"The assigned worker must confirm their own report")
    elif p.operations_user_id==p.approved_by_id:fail(403,"A different lead must approve actual usage")
    if len({line.item_id for line in p.lines})!=len(p.lines):fail(422,"Combine duplicate supply lines")
    try:
        # Serializes all revisions for one turnover; also keeps calibration immutable while posting.
        lock(db,"room-usage-calibration");lock(db,f"room-usage-turnover:{p.turnover_id}")
        c=db.get(Config,p.configuration_revision)
        doc_key=key_for(p.turnover_id,p.usage_revision)
        existing=db.scalar(select(StockDocument).where(StockDocument.idempotency_key==doc_key))
        # Explicit canonical request equality enables recovery even after calibration is disabled/changed.
        canonical=p.model_dump(mode="json")
        canonical["lines"]=[{"item_id":l.item_id,"quantity":str(l.quantity.normalize()),"lot_id":l.lot_id} for l in sorted(p.lines,key=lambda x:x.item_id)]
        if p.approved_by_role=="housekeeper":
            canonical["lines"]=[{**row,"unit":line.unit} for row,line in zip(canonical["lines"],sorted(p.lines,key=lambda x:x.item_id))]
        notes=json.dumps(canonical,sort_keys=True,separators=(",",":"))
        if existing:
            if existing.notes!=notes:fail(409,"Usage revision already posted with different quantities")
            return result(existing)
        if not c or c!=latest(db):fail(409,"Room consumables configuration changed. Recalibrate before approval; no stock was deducted.")
        loc,items=configuration(db,c)
        prior=[]
        if p.mode=="initial":
            if p.usage_revision!=1 or p.original_record_id:fail(422,"Initial usage must be first")
        else:
            prior=prior_movements(db,p,loc.id)
        entries=[];lot_changes=[]
        # Match stock services' balance lock ordering before locking individual lots.
        for item_id in sorted({l.item_id for l in p.lines}):
            if item_id not in items:fail(422,"Only approved room consumables may be recorded")
            _balance(db,item_id,loc.id)
        for line in sorted(p.lines,key=lambda x:x.item_id):
            if line.item_id not in items:fail(422,"Only approved room consumables may be recorded")
            item,unit=items[line.item_id]
            if p.approved_by_role=="housekeeper" and line.unit!=unit.code:
                fail(409,"Stock unit changed. Recheck actual quantities.")
            if line.quantity!=line.quantity.quantize(Decimal(1).scaleb(-min(4,unit.precision))):fail(422,"Quantity does not match stock unit")
            existing_lots=db.scalars(select(LotBalance).join(InventoryLot,InventoryLot.id==LotBalance.lot_id).where(InventoryLot.item_id==item.id,LotBalance.location_id==loc.id)).all()
            lot=None;balance=None
            if line.lot_id:
                lot=db.get(InventoryLot,line.lot_id)
                if not lot or lot.item_id!=item.id or lot.status!="active" or (lot.expiry_date and lot.expiry_date<date.today()):fail(422,"Choose the actual active and unexpired lot")
                balance=db.scalar(select(LotBalance).where(LotBalance.lot_id==lot.id,LotBalance.location_id==loc.id).with_for_update())
                if not balance:fail(422,"Verified lot is not held at the approved location")
                if p.mode!="return" and Decimal(balance.quantity)<line.quantity:fail(409,"Insufficient quantity in verified lot")
                lot_changes.append((balance,line.quantity if p.mode=="return" else -line.quantity))
            elif existing_lots:fail(409,"Lot-tracked supplies require the verified lot; select the actual lot. No stock was deducted.")
            # A return is actual unused material returned to the same store, not inferred reversal.
            unit_cost=Decimal(0)
            if p.mode=="return":
                movements=[m for m,lot_id in prior if m.item_id==item.id and lot_id==line.lot_id]
                used=-sum((Decimal(m.quantity) for m in movements),Decimal(0))
                if line.quantity>used:fail(409,"Return exceeds actual net prior usage")
                # Conserve original issue value; where multiple issue costs differ, require supervised reconciliation.
                costs={Decimal(m.unit_cost) for m in movements if m.quantity<0}
                if len(costs)!=1 or not next(iter(costs),Decimal(0)):fail(409,"Original unit costs require manager reconciliation")
                unit_cost=next(iter(costs))
            entries.append({"item_id":item.id,"location_id":loc.id,"quantity":line.quantity if p.mode=="return" else -line.quantity,
                            "unit_cost":unit_cost,"lot_managed_externally":bool(lot),"reason":"Actual unused room consumables returned" if p.mode=="return" else "Actual room consumables used"})
        actor=principal(db)
        doc=post_document(db,kind="adjustment" if p.mode=="return" else "issue",actor_id=actor,entries=entries,reference=f"operations:turnover:{p.turnover_id}",notes=notes,idempotency_key=doc_key,commit=False)
        for balance,delta in lot_changes:balance.quantity=Decimal(balance.quantity)+delta
        add_audit(db,actor_user_id=actor,action="room_usage.recorded",entity_type="stock_document",entity_id=doc.id,details=canonical)
        db.commit();return result(doc)
    except InventoryError as exc:
        db.rollback()
        if "Lot-tracked stock" in str(exc):fail(409,"Lot-tracked supplies require the verified lot; ask your manager to reconcile. No stock was deducted.")
        fail(409,"Room supplies already recorded or unavailable. Ask your manager to reconcile; do not enter again.")
    except IntegrityError:
        db.rollback();fail(409,"Room supplies confirmation could not be completed; retry the same record.")
