from datetime import date, datetime, timezone
from decimal import Decimal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, selectinload

from app.api.deps import require_permission
from app.db.session import get_db
from app.models.inventory import Item, UnitOfMeasure, StockBalance, StockDocument, StockMovement
from app.models.inventory_operations import InventoryLot, LotBalance
from app.models.production import ProductionBatch, ProductionLotMovement, Recipe
from app.models.user import User
from app.services.controls import add_audit, add_notification, enqueue_event
from app.services.inventory import InventoryError, post_document
from app.services.operational_authorization import require_scoped_locations
from app.services.material_bom import physical_requirements
from app.services.ingredient_identity_import import is_identity_only_item
from app.services.batch_execution import execute_actual, fingerprint
from app.services.inventory import _balance

router = APIRouter(tags=["production-execution"])


def fail(status: int, message: str):
    raise HTTPException(status, message)


def utcnow():
    return datetime.now(timezone.utc)


def load_recipe(db: Session, recipe_id: str) -> Recipe | None:
    return db.scalar(select(Recipe).where(Recipe.id == recipe_id).options(selectinload(Recipe.lines)))


def load_batch(db: Session, batch_id: str, *, lock: bool = False) -> ProductionBatch | None:
    stmt = select(ProductionBatch).where(ProductionBatch.id == batch_id)
    if lock:
        stmt = stmt.with_for_update()
    return db.scalar(stmt)


def item_cost(db: Session, item_id: str, location_id: str) -> Decimal:
    balance = db.scalar(select(StockBalance).where(StockBalance.item_id == item_id, StockBalance.location_id == location_id))
    if balance:
        return Decimal(balance.average_cost)
    item = db.get(Item, item_id)
    return Decimal(item.standard_cost if item else 0)


class LotActual(BaseModel):
    lot_id: str
    quantity: Decimal = Field(gt=0)


class BatchOutput(BaseModel):
    item_id: str
    quantity: Decimal = Field(gt=0)
    waste_quantity: Decimal = Field(default=Decimal('0'),ge=0)
    unit_id: str | None = None
    lot_number: str | None = Field(default=None,min_length=1,max_length=100)
    manufactured_date: date | None = None
    expiry_date: date | None = None


class MaterialActual(BaseModel):
    item_id: str
    actual_quantity: Decimal = Field(ge=0)
    unit_id: str | None = None
    lots: list[LotActual] = Field(default_factory=list,max_length=100)
    zero_cost_evidence: str | None = Field(default=None,min_length=5,max_length=500)


class ExecuteProduction(BaseModel):
    actual_output_quantity: Decimal = Field(gt=0, description="Total output before rejected/waste output")
    output_waste_quantity: Decimal = Field(default=Decimal('0'), ge=0)
    materials: list[MaterialActual]
    output_unit_id: str | None = None
    output_lot_number: str | None = Field(default=None,min_length=1,max_length=100)
    manufactured_date: date | None = None
    expiry_date: date | None = None
    co_products: list[BatchOutput] = Field(default_factory=list,max_length=20)
    notes: str | None = None


class CancelProduction(BaseModel):
    reason: str = Field(min_length=3, max_length=500)
    material_disposition: str | None = Field(default=None, max_length=500)


def execution_snapshot(db: Session, batch: ProductionBatch) -> dict:
    recipe = load_recipe(db, batch.recipe_id)
    if not recipe:
        fail(409, "Batch recipe is unavailable")
    factor = Decimal(batch.planned_quantity) / Decimal(recipe.yield_quantity)
    materials = []
    total_planned_cost = Decimal("0")
    frozen={m['item_id']:m for m in (batch.execution_details or {}).get('materials',[])}
    requirements={item_id:Decimal(row['planned_quantity']) for item_id,row in frozen.items()} if frozen else physical_requirements(db,recipe,batch.planned_quantity)
    for item_id,planned in requirements.items():
        cost=Decimal(frozen[item_id]['unit_cost']) if frozen else item_cost(db,item_id,batch.location_id)
        total_planned_cost+=planned*cost
        item=db.get(Item,item_id)
        lots=db.execute(select(LotBalance,InventoryLot).join(InventoryLot,InventoryLot.id==LotBalance.lot_id).where(
            InventoryLot.item_id==item_id,LotBalance.location_id==batch.location_id,LotBalance.quantity>0)).all()
        materials.append({'item_id':item_id,'item_name':item.name,'base_unit_id':item.base_unit_id,
            'base_unit_code':db.get(UnitOfMeasure,item.base_unit_id).code,
            'lots':[{'lot_id':lot.id,'lot_number':lot.lot_number,'quantity':balance.quantity,'expiry_date':lot.expiry_date,'status':lot.status} for balance,lot in lots],
            'planned_quantity':planned,'unit_cost':cost,'planned_cost':planned*cost,'identity_cost_unverified':is_identity_only_item(item) and cost<=0,'optional':False})
    return {
        "batch": {
            "id": batch.id,
            "batch_number": batch.batch_number,
            "recipe_id": batch.recipe_id,
            "location_id": batch.location_id,
            "planned_quantity": batch.planned_quantity,
            "actual_quantity": batch.actual_quantity,
            "status": batch.status,
            "notes": batch.notes,
            "stock_document_id": batch.stock_document_id,
            "created_at": batch.created_at,
            "completed_at": batch.completed_at,
            "completed_by_name":db.get(User,batch.completed_by_user_id).full_name if batch.completed_by_user_id else None,
            "execution_details":batch.execution_details,
            "reversal_document_id":batch.reversal_document_id,
        },
        "recipe": {
            "id": recipe.id,
            "code": recipe.code,
            "name": recipe.name,
            "version": recipe.version,
            "output_item_id": recipe.output_item_id,
            "yield_quantity": recipe.yield_quantity,
            "base_unit_code":db.get(UnitOfMeasure,db.get(Item,recipe.output_item_id).base_unit_id).code,
            "material_kind":db.get(Item,recipe.output_item_id).material_kind,
            "co_products":[{**p,'name':db.get(Item,p['item_id']).name,'base_unit_code':db.get(UnitOfMeasure,db.get(Item,p['item_id']).base_unit_id).code} for p in recipe.co_products or []],
        },
        "materials": materials,
        "planned_total_cost": total_planned_cost,
        "unverified_identity_cost_lines":sum(1 for line in materials if line["identity_cost_unverified"]),
        "planned_cost_per_output_unit": total_planned_cost / Decimal(batch.planned_quantity),
    }


@router.get("/production-batches/{batch_id}/execution-detail")
def get_execution_detail(batch_id: str, db: Session = Depends(get_db), user: User = Depends(require_permission("inventory.read"))):
    batch = load_batch(db, batch_id)
    if not batch:
        fail(404, "Production batch not found")
    require_scoped_locations(db, user, {batch.location_id})
    try:return execution_snapshot(db, batch)
    except InventoryError as exc:fail(409,str(exc))


@router.post("/production-batches/{batch_id}/start")
def start_batch(batch_id: str, db: Session = Depends(get_db), user: User = Depends(require_permission("inventory.*"))):
    batch = load_batch(db, batch_id, lock=True)
    if not batch:
        fail(404, "Production batch not found")
    require_scoped_locations(db, user, {batch.location_id})
    if batch.status != "planned":
        fail(409, "Only planned batches can be started")
    recipe = load_recipe(db, batch.recipe_id)
    if not recipe or recipe.status != "approved":
        fail(409, "The approved recipe version is no longer available")
    try:physical_requirements(db,recipe,batch.planned_quantity)
    except InventoryError as exc:fail(409,str(exc))
    batch.status = "in_progress"
    add_audit(db, actor_user_id=user.id, action="production.started", entity_type="production_batch", entity_id=batch.id, details={"batch_number": batch.batch_number})
    db.commit()
    return execution_snapshot(db, batch)


@router.post("/production-batches/{batch_id}/execute")
def execute_batch(batch_id: str, payload: ExecuteProduction, db: Session = Depends(get_db), user: User = Depends(require_permission("inventory.*"))):
    batch = load_batch(db, batch_id, lock=True)
    if not batch:
        fail(404, "Production batch not found")
    require_scoped_locations(db, user, {batch.location_id})
    if batch.status == 'completed' and batch.execution_fingerprint:
        if batch.execution_fingerprint!=fingerprint(payload):fail(409,'Batch already completed with different actuals')
        return {'execution':execution_snapshot(db,batch),'variance':batch.execution_details}
    if batch.status != "in_progress":
        fail(409, "Only in-progress batches can be completed")
    recipe = load_recipe(db, batch.recipe_id)
    if not recipe:
        fail(409, "Batch recipe is unavailable")

    if recipe.status != 'approved' or recipe.release_blockers:
        fail(409,'The resolved approved recipe version is no longer available')
    try:
        required=physical_requirements(db,recipe,batch.planned_quantity)
        if len({m.item_id for m in payload.materials})!=len(payload.materials) or {m.item_id for m in payload.materials}!=set(required):
            fail(422,'Actual quantities are required for every immediate physical material exactly once')
        main=BatchOutput(item_id=recipe.output_item_id,quantity=payload.actual_output_quantity,
            waste_quantity=payload.output_waste_quantity,unit_id=payload.output_unit_id,
            lot_number=payload.output_lot_number,manufactured_date=payload.manufactured_date,expiry_date=payload.expiry_date)
        document,details=execute_actual(db,batch,recipe,payload,user.id,main)
        batch.actual_quantity=Decimal(details['good_output_quantity'])
        batch.status='completed';batch.completed_by_user_id=user.id;batch.completed_at=utcnow()
        batch.stock_document_id=document.id;batch.execution_details=details;batch.execution_fingerprint=fingerprint(payload)
        add_audit(db,actor_user_id=user.id,action='production.executed',entity_type='production_batch',entity_id=batch.id,details=details)
        enqueue_event(db,destination_system='accounting',event_type='inventory.production.executed',aggregate_type='production_batch',
            aggregate_id=batch.id,idempotency_key=f'production-executed:{batch.id}',
            payload={'batch_id':batch.id,'batch_number':batch.batch_number,'stock_document_id':document.id,**details})
        if Decimal(details['yield_variance'])<0 or payload.output_waste_quantity>0:
            add_notification(db,user_id=user.id,title='Production variance recorded',message=f'{batch.batch_number} has recorded yield or waste variance.',severity='warning')
        db.commit()
        return {'execution':execution_snapshot(db,batch),'variance':details}
    except (InventoryError,IntegrityError,ValueError) as exc:
        db.rollback();fail(409,str(exc))


@router.post("/production-batches/{batch_id}/cancel")
def cancel_batch(batch_id: str, payload: CancelProduction, db: Session = Depends(get_db), user: User = Depends(require_permission("inventory.*"))):
    batch = load_batch(db, batch_id, lock=True)
    if not batch:
        fail(404, "Production batch not found")
    require_scoped_locations(db, user, {batch.location_id})
    if batch.status not in {"planned", "in_progress"}:
        fail(409, "Only open batches can be cancelled")
    if batch.status == "in_progress" and not payload.material_disposition:
        fail(422, "In-progress cancellation requires material disposition")
    previous = batch.status
    batch.status = "cancelled"
    add_audit(db, actor_user_id=user.id, action="production.cancelled", entity_type="production_batch", entity_id=batch.id, details={"previous_status": previous, "reason": payload.reason, "material_disposition": payload.material_disposition})
    db.commit()
    return execution_snapshot(db, batch)


class ReverseProduction(BaseModel):
    reason:str=Field(min_length=5,max_length=500)
    physical_recording_error_verified:bool


@router.post('/production-batches/{batch_id}/reverse')
def reverse_batch(batch_id:str,payload:ReverseProduction,db:Session=Depends(get_db),user:User=Depends(require_permission('inventory.*'))):
    if user.role!='owner':fail(403,'Production recording reversals require the owner')
    batch=load_batch(db,batch_id,lock=True)
    if not batch:fail(404,'Production batch not found')
    require_scoped_locations(db,user,{batch.location_id})
    if not payload.physical_recording_error_verified:fail(422,'Verify a recording error; cooked ingredients cannot be restored by cancelling a real batch')
    if batch.status=='reversed':
        if (batch.execution_details or {}).get('reversal_reason')!=payload.reason:fail(409,'Reversal already recorded with different evidence')
        return execution_snapshot(db,batch)
    if batch.status!='completed' or not batch.stock_document_id:fail(409,'Only completed recorded batches can be reversed')
    original=db.get(StockDocument,batch.stock_document_id)
    movements=db.scalars(select(StockMovement).where(StockMovement.document_id==original.id).order_by(StockMovement.line_number)).all()
    for item_id,location_id in sorted({(m.item_id,m.location_id) for m in movements}):_balance(db,item_id,location_id)
    try:
        for movement in movements:
            if movement.quantity<=0:continue
            later=db.scalar(select(StockMovement.id).where(StockMovement.item_id==movement.item_id,
                StockMovement.location_id==movement.location_id,StockMovement.document_id!=original.id,
                StockMovement.created_at>=movement.created_at).limit(1))
            balance=_balance(db,movement.item_id,movement.location_id)
            if later or Decimal(balance.average_cost)!=Decimal(movement.unit_cost):
                raise InventoryError('Output has subsequent movements or mixed valuation; use a reviewed stock correction')
        lot_rows=db.scalars(select(ProductionLotMovement).where(ProductionLotMovement.batch_id==batch.id).order_by(ProductionLotMovement.lot_id)).all()
        for movement in lot_rows:
            balance=db.scalar(select(LotBalance).where(LotBalance.lot_id==movement.lot_id,LotBalance.location_id==movement.location_id).with_for_update())
            if not balance or Decimal(balance.quantity)-Decimal(movement.quantity)<0:raise InventoryError('Produced lot has been consumed; reversal is blocked')
            balance.quantity=Decimal(balance.quantity)-Decimal(movement.quantity)
        document=post_document(db,kind='production_reversal',actor_id=user.id,
            entries=[{'item_id':m.item_id,'location_id':m.location_id,'quantity':-Decimal(m.quantity),
                      'unit_cost':Decimal(m.unit_cost),'reason':'verified production recording correction','lot_managed_externally':True} for m in movements],
            reference=batch.batch_number,notes=payload.reason,idempotency_key=f'production-reversal:{batch.id}',commit=False)
        document.reversed_document_id=original.id
        batch.reversal_document_id=document.id;batch.status='reversed'
        batch.execution_details={**(batch.execution_details or {}),'reversal_reason':payload.reason}
        add_audit(db,actor_user_id=user.id,action='production.recording_reversed',entity_type='production_batch',entity_id=batch.id,
            details={'reason':payload.reason,'document_id':document.id,'original_document_id':original.id})
        db.commit();return execution_snapshot(db,batch)
    except (InventoryError,IntegrityError) as exc:
        db.rollback();fail(409,str(exc))
