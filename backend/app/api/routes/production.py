from datetime import datetime, timezone
from decimal import Decimal
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, selectinload
from app.api.deps import require_permission
from app.api.integration_auth import require_integration_actor
from app.db.session import get_db
from app.models.user import User
from app.models.inventory import Item, Location, StockBalance, StockDocument, StockMovement, UnitOfMeasure
from app.models.classification import OperationalDimension, ItemWorkspaceAssignment
from app.models.operations import IntegrationEvent
from app.models.production import Recipe, RecipeLine, ProductionBatch, PosProductMapping, PosSaleEvent
from app.schemas.production import *
from app.services.controls import add_audit, add_notification, enqueue_event, next_document_number
from app.services.pos_reversal_evidence import KEY as REVERSAL_EVIDENCE_KEY, source_identity, stock_neutral_reversal, verify_replay
from app.services.inventory import InventoryError, post_document
from app.services.recipe_validation import assert_acyclic_recipe
from app.services.material_bom import physical_requirements, validate_formulation
from app.services.batch_execution import validate_co_products
from app.services.pos_lots import allocate_sale_lots
from app.services.inventory import _balance, stock_quantity
from app.services.recipe_dependencies import dependency_review
from app.services.ingredient_identity_import import is_identity_only_item
from app.services.operational_authorization import visible_location_ids, require_scoped_locations, require_global_operational_access

router=APIRouter(tags=['production'])
INGREDIENT_BEHAVIORS={'ingredient','recipe_output','recipe_packaging'}
OUTPUT_BEHAVIORS={'recipe_output'}
def fail(code:int,message:str): raise HTTPException(code,message)
def now(): return datetime.now(timezone.utc)


def _pos_sale_line_key(line: PosSaleLine):
    # Compare immutable original product and exact modifier combination, not
    # current mappings or a joined key that can conflate separate modifiers.
    return line.external_product_id, tuple(sorted(line.inventory_modifier_keys))


class ResolveRecipeReview(BaseModel):
    resolved_blockers:list[str]=Field(min_length=1)
    evidence:str=Field(min_length=20,max_length=3000)
    measured_yield_quantity:Decimal=Field(gt=0)
    source_and_kitchen_test_verified:bool


@router.patch('/recipes/{recipe_id}/review')
def resolve_recipe_review(recipe_id:str,p:ResolveRecipeReview,db:Session=Depends(get_db),user:User=Depends(require_permission('inventory.*'))):
    if user.role!='owner':fail(403,'Only the owner may resolve source and kitchen-test holds')
    row=db.scalar(select(Recipe).where(Recipe.id==recipe_id).with_for_update())
    if not row:fail(404,'Recipe not found')
    if row.status!='draft':fail(409,'Review evidence can only update a draft')
    if not p.source_and_kitchen_test_verified:fail(422,'Verify source, conversions, actual yield and kitchen test first')
    current=set(row.release_blockers or [])
    if not set(p.resolved_blockers).issubset(current):fail(422,'Resolve only blockers present on this draft')
    row.release_blockers=sorted(current-set(p.resolved_blockers));row.yield_quantity=p.measured_yield_quantity
    add_audit(db,actor_user_id=user.id,action='recipe.review_hold_resolved',entity_type='recipe',entity_id=row.id,
        details={'resolved_blockers':p.resolved_blockers,'evidence':p.evidence,'measured_yield_quantity':str(p.measured_yield_quantity),'remaining_blockers':row.release_blockers})
    db.commit();return {'id':row.id,'status':row.status,'release_blockers':row.release_blockers}
def load_recipe(db,id): return db.scalar(select(Recipe).where(Recipe.id==id).options(selectinload(Recipe.lines)))
def balance(db,item_id,location_id):
    row=db.scalar(select(StockBalance).where(StockBalance.item_id==item_id,StockBalance.location_id==location_id))
    return Decimal(row.quantity) if row else Decimal('0')
def avg_cost(db,item_id,location_id):
    row=db.scalar(select(StockBalance).where(StockBalance.item_id==item_id,StockBalance.location_id==location_id))
    if row: return Decimal(row.average_cost)
    item=db.get(Item,item_id); return Decimal(item.standard_cost if item else 0)

def fnb_workspace_ids(db:Session)->set[str]:
    return set(db.scalars(select(OperationalDimension.id).where(OperationalDimension.dimension_type=='workspace',OperationalDimension.behavior_key=='fnb',OperationalDimension.is_active.is_(True))).all())

def item_workspace_ids(db:Session,item:Item)->set[str]:
    values=set(db.scalars(select(ItemWorkspaceAssignment.workspace_id).where(ItemWorkspaceAssignment.item_id==item.id)).all())
    if item.primary_workspace_id:values.add(item.primary_workspace_id)
    return values

def recipe_item_behavior(db:Session,item:Item|None)->str|None:
    if not item or not item.is_active or not item.item_type_id:return None
    fnb_ids=fnb_workspace_ids(db)
    if not item_workspace_ids(db,item).intersection(fnb_ids):return None
    item_type=db.get(OperationalDimension,item.item_type_id)
    return item_type.behavior_key if item_type and item_type.dimension_type=='item_type' and item_type.is_active else None

def is_legacy_unclassified(db:Session,item:Item)->bool:
    """Permit existing pre-classification recipes during the controlled migration window.

    Once any workspace or item-type classification exists, normal F&B behavioral
    enforcement applies. The focused recipe-options endpoint never exposes these
    legacy items, so new UI-driven recipes remain fully classified.
    """
    return not item.item_type_id and not item.record_class_id and not item_workspace_ids(db,item)

def require_recipe_item(db:Session,item_id:str,allowed:set[str],label:str)->Item:
    item=db.get(Item,item_id)
    if not item or not item.is_active:fail(422,f'{label} was not found or is inactive')
    if is_legacy_unclassified(db,item):return item
    behavior=recipe_item_behavior(db,item)
    if behavior not in allowed:fail(422,f'{label} must be an active F&B item with a compatible item type')
    return item

def recipe_entries(db,recipe:Recipe,location_id:str,output_quantity:Decimal,consume_only:bool=False):
    entries=[]; total_cost=Decimal('0')
    for item_id,qty in physical_requirements(db,recipe,output_quantity).items():
        cost=avg_cost(db,item_id,location_id)
        if consume_only:
            # Issue lots and value the sale at the exact stock-document precision.
            qty = stock_quantity(qty)
            if qty <= 0:
                raise InventoryError('POS component quantity is below stock precision. Review recipe yield.')
            if not cost.is_finite() or cost <= 0:
                raise InventoryError('POS ingredient cost not verified at this location. Review the mapping and receipts.')
        elif is_identity_only_item(db.get(Item,item_id)):
            stock=db.scalar(select(StockBalance).where(StockBalance.item_id==item_id,StockBalance.location_id==location_id))
            if not stock or Decimal(stock.average_cost)<=0:
                raise InventoryError('Ingredient cost not verified; record a positive verified stock receipt before consumption.')
        total_cost+=qty*cost
        entries.append({'item_id':item_id,'location_id':location_id,'quantity':-qty,'unit_cost':cost,'reason':'recipe consumption'})
    if not consume_only: entries.append({'item_id':recipe.output_item_id,'location_id':location_id,'quantity':output_quantity,'unit_cost':total_cost/output_quantity,'reason':'production output'})
    return entries,total_cost

@router.get('/recipes/item-options')
def recipe_item_options(db:Session=Depends(get_db),_:User=Depends(require_permission('inventory.read'))):
    items=db.scalars(select(Item).where(Item.is_active.is_(True)).order_by(Item.sku)).all();ingredients=[];outputs=[]
    unit_codes=dict(db.execute(select(UnitOfMeasure.id,UnitOfMeasure.code)).all())
    for item in items:
        behavior=recipe_item_behavior(db,item)
        row={'id':item.id,'sku':item.sku,'name':item.name,'item_type_behavior':behavior,'base_unit':unit_codes.get(item.base_unit_id)}
        if behavior in INGREDIENT_BEHAVIORS:ingredients.append(row)
        if behavior in OUTPUT_BEHAVIORS:outputs.append(row)
    return {'ingredients':ingredients,'outputs':outputs}

@router.get('/recipes',response_model=list[RecipeOut])
def recipes(status:str|None=None,db:Session=Depends(get_db),_:User=Depends(require_permission('inventory.read'))):
    stmt=select(Recipe).options(selectinload(Recipe.lines)).order_by(Recipe.code)
    if status: stmt=stmt.where(Recipe.status==status)
    return db.scalars(stmt).unique().all()
@router.post('/recipes',response_model=RecipeOut,status_code=201)
def create_recipe(p:RecipeCreate,db:Session=Depends(get_db),user:User=Depends(require_permission('inventory.*'))):
    require_recipe_item(db,p.output_item_id,OUTPUT_BEHAVIORS,'Output item')
    ids=[x.ingredient_item_id for x in p.lines]
    if len(ids)!=len(set(ids)) or p.output_item_id in ids: fail(422,'Recipe ingredients must be unique and cannot equal output item')
    for item_id in ids:require_recipe_item(db,item_id,INGREDIENT_BEHAVIORS,'Ingredient')
    try:
        assert_acyclic_recipe(db,p.output_item_id,ids)
        validate_formulation(db,p.output_item_id,p.formulation_role,p.lines)
        validate_co_products(db,p.output_item_id,p.co_products,ids)
    except ValueError as exc:fail(422,str(exc))
    row=Recipe(code=p.code.upper().strip(),name=p.name.strip(),output_item_id=p.output_item_id,yield_quantity=p.yield_quantity,notes=p.notes,created_by_user_id=user.id,formulation_role=p.formulation_role,source_reference=p.source_reference,release_blockers=p.release_blockers,co_products=[x.model_dump(mode='json') for x in p.co_products])
    row.lines=[RecipeLine(**x.model_dump()) for x in p.lines]; db.add(row)
    try:
        db.flush(); add_audit(db,actor_user_id=user.id,action='recipe.created',entity_type='recipe',entity_id=row.id,details={'line_count':len(row.lines)}); db.commit(); return load_recipe(db,row.id)
    except IntegrityError: db.rollback(); fail(409,'Duplicate recipe code or ingredient')
@router.post('/recipes/{recipe_id}/approve',response_model=RecipeOut)
def approve_recipe(recipe_id:str,db:Session=Depends(get_db),user:User=Depends(require_permission('inventory.*'))):
    row=load_recipe(db,recipe_id)
    if not row: fail(404,'Recipe not found')
    if row.status!='draft': fail(409,'Only draft recipes can be approved')
    if row.requires_owner_approval and user.role!='owner':fail(403,'New culinary formulations require the owner to approve kitchen-tested release')
    if row.release_blockers:fail(422,'Resolve source, unit, selection and measured-yield blockers before approval')
    if row.created_by_user_id==user.id: fail(409,'Recipe creator cannot approve their own recipe')
    try:
        assert_acyclic_recipe(db,row.output_item_id,[line.ingredient_item_id for line in row.lines])
        validate_formulation(db,row.output_item_id,row.formulation_role,row.lines,exclude_recipe_id=row.id,require_approved_components=True)
    except ValueError as exc:fail(422,str(exc))
    if any(line.optional for line in row.lines):fail(422,'Resolve optional trial ingredients into a tested fixed formulation before approval')
    require_recipe_item(db,row.output_item_id,OUTPUT_BEHAVIORS,'Output item')
    for line in row.lines:require_recipe_item(db,line.ingredient_item_id,INGREDIENT_BEHAVIORS,'Ingredient')
    row.status='approved'; row.approved_by_user_id=user.id; row.approved_at=now(); add_audit(db,actor_user_id=user.id,action='recipe.approved',entity_type='recipe',entity_id=row.id); db.commit(); return load_recipe(db,row.id)
@router.get('/recipes/{recipe_id}/cost',response_model=RecipeCostOut)
def recipe_cost(recipe_id:str,location_id:str,db:Session=Depends(get_db),user:User=Depends(require_permission('reports.read'))):
    require_scoped_locations(db,user,{location_id})
    recipe=load_recipe(db,recipe_id)
    if not recipe or not db.get(Location,location_id): fail(404,'Recipe or location not found')
    try:
        review=dependency_review(db,recipe,location_id)
        required=physical_requirements(db,recipe,recipe.yield_quantity)
    except InventoryError as exc:fail(409,str(exc))
    if review.get('unverified_identity_cost_lines'):
        fail(409,'Ingredient cost not verified; review material valuation before estimating recipe cost.')
    possible=[balance(db,item_id,location_id)/quantity*Decimal(recipe.yield_quantity) for item_id,quantity in required.items() if quantity>0]
    return RecipeCostOut(recipe_id=recipe.id,yield_quantity=recipe.yield_quantity,total_cost=Decimal(review['total_batch_cost']),
        cost_per_output_unit=Decimal(review['cost_per_output_unit']),available_output_quantity=min(possible) if possible else Decimal('0'))

@router.get('/production-batches',response_model=list[ProductionOut])
def batches(db:Session=Depends(get_db),user:User=Depends(require_permission('inventory.read'))):
    stmt=select(ProductionBatch).order_by(ProductionBatch.created_at.desc())
    allowed=visible_location_ids(db,user)
    if allowed is not None: stmt=stmt.where(ProductionBatch.location_id.in_(allowed))
    return db.scalars(stmt).all()
@router.post('/production-batches',response_model=ProductionOut,status_code=201)
def create_batch(p:ProductionCreate,db:Session=Depends(get_db),user:User=Depends(require_permission('inventory.*'))):
    recipe=load_recipe(db,p.recipe_id)
    if not recipe or recipe.status!='approved' or recipe.release_blockers: fail(409,'Production requires a resolved approved recipe')
    if not db.get(Item,recipe.output_item_id).track_stock:fail(422,'This is an on-demand reference recipe; it does not manufacture physical stock')
    if not db.get(Location,p.location_id): fail(422,'Location not found')
    require_scoped_locations(db,user,{p.location_id})
    row=ProductionBatch(batch_number=next_document_number(db,'BATCH'),recipe_id=p.recipe_id,location_id=p.location_id,planned_quantity=p.planned_quantity,notes=p.notes,created_by_user_id=user.id); db.add(row); db.flush(); add_audit(db,actor_user_id=user.id,action='production.planned',entity_type='production_batch',entity_id=row.id); db.commit(); db.refresh(row); return row
@router.post('/production-batches/{batch_id}/complete',response_model=ProductionOut)
def complete_batch(batch_id:str,p:ProductionComplete,db:Session=Depends(get_db),user:User=Depends(require_permission('inventory.*'))):
    batch=db.scalar(select(ProductionBatch).where(ProductionBatch.id==batch_id).with_for_update())
    if not batch: fail(404,'Production batch not found')
    require_scoped_locations(db,user,{batch.location_id})
    if batch.status!='planned': fail(409,'Only planned batches can be completed')
    if load_recipe(db,batch.recipe_id).co_products:fail(422,'Co-products require explicit actual output allocation through Start and Execute')
    if Decimal(p.actual_quantity)!=Decimal(batch.planned_quantity):fail(422,'Record actual material consumption through Start and Execute for a changed batch yield')
    recipe=load_recipe(db,batch.recipe_id)
    if not recipe or recipe.status!='approved' or recipe.release_blockers:fail(409,'The resolved approved recipe version is required')
    if db.get(Item,recipe.output_item_id).material_kind=='semi_finished':fail(422,'Prepared stock requires actual batch execution with its production lot label')
    try:
        entries,total=recipe_entries(db,recipe,batch.location_id,p.actual_quantity)
        doc=post_document(db,kind='production',actor_id=user.id,entries=entries,reference=batch.batch_number,notes=batch.notes,commit=False)
        batch.actual_quantity=p.actual_quantity; batch.status='completed'; batch.completed_by_user_id=user.id; batch.completed_at=now(); batch.stock_document_id=doc.id
        add_audit(db,actor_user_id=user.id,action='production.completed',entity_type='production_batch',entity_id=batch.id,details={'actual_quantity':str(p.actual_quantity),'total_cost':str(total)})
        enqueue_event(db,destination_system='accounting',event_type='inventory.production.completed',aggregate_type='production_batch',aggregate_id=batch.id,idempotency_key=f'production-completed:{batch.id}',payload={'batch_id':batch.id,'batch_number':batch.batch_number,'output_item_id':recipe.output_item_id,'actual_quantity':str(p.actual_quantity),'total_cost':str(total)})
        db.commit(); db.refresh(batch); return batch
    except (InventoryError,IntegrityError) as exc: db.rollback(); fail(409,str(exc))

@router.get('/pos-mappings',response_model=list[PosMappingOut])
def mappings(db:Session=Depends(get_db),user:User=Depends(require_permission('integrations.read'))):
    stmt=select(PosProductMapping).order_by(PosProductMapping.pos_system,PosProductMapping.external_product_id)
    allowed=visible_location_ids(db,user)
    if allowed is not None: stmt=stmt.where(PosProductMapping.location_id.in_(allowed))
    return db.scalars(stmt).all()
@router.post('/pos-mappings',response_model=PosMappingOut,status_code=201)
def create_mapping(p:PosMappingCreate,db:Session=Depends(get_db),user:User=Depends(require_permission('integrations.*'))):
    recipe=load_recipe(db,p.recipe_id)
    if not recipe or recipe.status!='approved' or recipe.release_blockers or not db.get(Location,p.location_id): fail(422,'Resolved approved recipe or location not found')
    require_scoped_locations(db,user,{p.location_id})
    for key,recipe_id in p.modifier_recipe_ids.items():
        keys=key.split('|')
        if not key or key!='|'.join(sorted(set(keys))) or any(not value.strip() for value in keys):fail(422,'Modifier route keys must be unique sorted combinations separated by |')
        candidate=load_recipe(db,recipe_id)
        if not candidate or candidate.status!='approved' or candidate.release_blockers:fail(422,'Every modifier route needs a resolved approved full service recipe')
    row=PosProductMapping(**p.model_dump(mode='json')); db.add(row)
    try: db.flush(); add_audit(db,actor_user_id=user.id,action='pos.mapping_created',entity_type='pos_product_mapping',entity_id=row.id,details={'recipe_id':row.recipe_id,'location_id':row.location_id,'quantity_multiplier':str(row.quantity_multiplier),'modifier_recipe_ids':row.modifier_recipe_ids}); db.commit(); db.refresh(row); return row
    except IntegrityError: db.rollback(); fail(409,'POS product is already mapped')
@router.post('/integrations/pos/events',response_model=PosSaleEventOut,status_code=201)
def process_pos_event(p:PosSaleEventIn,db:Session=Depends(get_db),user:User=Depends(require_integration_actor('hidden-oasis-pos'))):
    if p.pos_system!='hidden-oasis-pos': fail(422,'Unsupported POS system')
    existing=db.scalar(select(PosSaleEvent).where(PosSaleEvent.external_event_id==p.external_event_id))
    if existing:
        # One POS event identity may be retried, but never reused with different
        # quantities, sale identity, disposition or lifecycle type. A silent
        # success here would hide an upstream conflict and an incorrect stock
        # deduction/reversal even though the immutable row was unchanged.
        # Compare typed business values, not raw JSON serialization: 2 and
        # 2.000 represent the same POS quantity, while a different quantity,
        # disposition, sale, or event type must fail closed.
        try:
            original_request = PosSaleEventIn.model_validate(existing.payload)
        except ValueError:
            fail(409, 'POS external event ID has invalid stored evidence')
        if (existing.pos_system != p.pos_system
                or existing.external_sale_id != p.external_sale_id
                or existing.event_type != p.event_type
                or original_request != p):
            fail(409, 'POS external event ID was already used for a different event')
        try:
            verify_replay(db, existing, p)
        except (ValueError, TypeError, KeyError, AttributeError, ArithmeticError):
            fail(409, 'Original POS reversal evidence requires review')
        return existing
    original=None
    if p.event_type=='sale_completed':
        prior_sale=db.scalar(select(PosSaleEvent).where(PosSaleEvent.pos_system==p.pos_system,PosSaleEvent.external_sale_id==p.external_sale_id,PosSaleEvent.event_type=='sale_completed'))
        if prior_sale: fail(409,'Sale has already been consumed')
    else:
        original=db.scalar(select(PosSaleEvent).where(PosSaleEvent.pos_system==p.pos_system,PosSaleEvent.external_sale_id==p.external_sale_id,PosSaleEvent.event_type=='sale_completed',PosSaleEvent.status=='processed').with_for_update())
        if not original or not original.stock_document_id: fail(409,'Original completed sale was not found')
        prior=db.scalar(select(PosSaleEvent).where(PosSaleEvent.pos_system==p.pos_system,PosSaleEvent.external_sale_id==p.external_sale_id,PosSaleEvent.event_type.in_(['sale_voided','sale_refunded'])))
        if prior and (p.event_type != 'sale_returned' or prior.stock_document_id): fail(409,'Sale has already been reversed')
        try:
            reversal_evidence = stock_neutral_reversal(db, p, original)
        except (ValueError, TypeError, KeyError, AttributeError, ArithmeticError):
            fail(409, 'Original POS stock consumption evidence requires review')
    if p.event_type=='sale_returned':
        # A financial refund is not a stock return. Explicit waste remains
        # consumed; a resellable finished item needs a separate controlled receipt.
        if any(line.inventory_disposition not in {'restore_stock','waste'} for line in p.lines):
            fail(422,'Every physical return line requires restore_stock or waste disposition')
        original_lines=PosSaleEventIn.model_validate(original.payload).lines
        sold={}
        for line in original_lines:
            key=_pos_sale_line_key(line)
            sold[key]=sold.get(key,Decimal('0'))+line.quantity
        previous=db.scalars(select(PosSaleEvent).where(
            PosSaleEvent.pos_system==p.pos_system,
            PosSaleEvent.external_sale_id==p.external_sale_id,
            PosSaleEvent.event_type=='sale_returned',
            PosSaleEvent.status=='processed',
        ).limit(1001)).all()
        if len(previous) > 1000: fail(409, 'Prior physical return evidence exceeds review limit')
        returned={}
        for event in previous:
            try:
                recorded = PosSaleEventIn.model_validate(event.payload)
                source_identity(recorded)
                if (event.reversal_of_event_id != original.id or event.stock_document_id is not None
                        or recorded.external_event_id != event.external_event_id
                        or recorded.external_sale_id != p.external_sale_id or recorded.pos_system != p.pos_system
                        or recorded.event_type != 'sale_returned'
                        or any(line.inventory_disposition != 'waste' for line in recorded.lines)):
                    raise ValueError
                for line in recorded.lines:
                    key = _pos_sale_line_key(line)
                    returned[key] = returned.get(key, Decimal('0')) + line.quantity
                    if key not in sold or returned[key] > sold[key]:
                        raise ValueError
            except (ValueError, TypeError, KeyError, AttributeError, ArithmeticError):
                fail(409, 'Prior physical return evidence requires review')
        for line in p.lines:
            key=_pos_sale_line_key(line)
            returned[key]=returned.get(key,Decimal('0'))+line.quantity
            if key not in sold or returned[key]>sold[key]:
                fail(409,f'Returned quantity exceeds sold quantity for {line.external_product_id} and its original modifiers')
        # This integration consumes recipe ingredients at sale time. Returning
        # a prepared item cannot reconstruct those ingredients. Record physical
        # waste disposition without a second stock movement or COGS reversal.
        # Resellable finished-goods returns require a distinct SKU-level stock
        # receipt workflow, not a recipe-consumption reversal.
        if any(line.inventory_disposition=='restore_stock' for line in p.lines):
            fail(409,'Recipe-consumed POS items cannot restore ingredients; use a controlled finished-goods stock receipt')
        try:
            # Record the verified waste disposition and original consumption
            # linkage only. The consumed ingredients and book cost remain
            # exactly as posted; no restoration movement or COGS event.
            row=PosSaleEvent(external_event_id=p.external_event_id,event_type=p.event_type,
                external_sale_id=p.external_sale_id,pos_system=p.pos_system,
                payload={**p.model_dump(mode='json'),REVERSAL_EVIDENCE_KEY:reversal_evidence},
                stock_document_id=None, reversal_of_event_id=original.id)
            db.add(row);db.flush()
            add_audit(db,actor_user_id=user.id,action='pos.sale_returned',
                entity_type='pos_sale_event',entity_id=row.id,
                details={'external_sale_id':p.external_sale_id})
            db.commit();db.refresh(row);return row
        except (InventoryError,IntegrityError) as exc:
            db.rollback();fail(409,str(exc))
    try:
        if p.event_type=='sale_completed':
            entries=[]; accounting_lines=[]; selected=[]; lock_keys=set()
            for sale_line in p.lines:
                mapping=db.scalar(select(PosProductMapping).where(PosProductMapping.pos_system==p.pos_system,PosProductMapping.external_product_id==sale_line.external_product_id,PosProductMapping.is_active==True))
                if not mapping: fail(422,f'POS product {sale_line.external_product_id} is not mapped')
                keys=sale_line.inventory_modifier_keys
                if mapping.modifier_recipe_ids and 'inventory_modifier_keys' not in sale_line.model_fields_set:
                    fail(422,'POS must send an explicit inventory modifier selection for this configured SKU')
                if any('|' in key or not key.strip() for key in keys):
                    fail(422,'Send each inventory modifier as a separate nonblank key')
                if len(set(keys))!=len(keys):fail(422,'Duplicate inventory modifier keys')
                route='|'.join(sorted(keys))
                recipe_id=mapping.modifier_recipe_ids.get(route) if keys else mapping.recipe_id
                if not recipe_id:fail(422,'This exact modifier combination has no approved inventory service route')
                recipe=load_recipe(db,recipe_id)
                if not recipe or recipe.status!='approved' or recipe.release_blockers:fail(409,'POS consumption requires its resolved approved recipe version')
                selected.append((sale_line,mapping,recipe))
                lock_keys.update((item_id,mapping.location_id) for item_id in physical_requirements(db,recipe,sale_line.quantity*Decimal(mapping.quantity_multiplier)))
            for item_id,location_id in sorted(lock_keys):_balance(db,item_id,location_id)
            for sale_line,mapping,recipe in selected:
                line_entries,cost=recipe_entries(db,recipe,mapping.location_id,sale_line.quantity*Decimal(mapping.quantity_multiplier),consume_only=True)
                if not line_entries:
                    raise InventoryError('POS recipe has no stock components. Review its mapping.')
                first = len(entries) + 1
                entries.extend(line_entries)
                accounting_lines.append({
                    'external_product_id': sale_line.external_product_id, 'quantity': str(sale_line.quantity),
                    'mapping_id': mapping.id, 'location_id': mapping.location_id,
                    'recipe_id': recipe.id, 'recipe_version': recipe.version, 'yield_quantity': str(recipe.yield_quantity),
                    'quantity_multiplier': str(mapping.quantity_multiplier),
                    'inventory_modifier_keys': sale_line.inventory_modifier_keys,
                    'movement_lines': list(range(first, len(entries) + 1)), 'cost': str(cost),
                })
            lot_allocations=allocate_sale_lots(db,entries)
            total_cost=sum((Decimal(line['cost']) for line in accounting_lines),Decimal('0'))
            doc=post_document(db,kind='pos_sale_consumption',actor_id=user.id,entries=entries,reference=p.external_sale_id,idempotency_key=f'pos:sale:{p.pos_system}:{p.external_sale_id}',commit=False)
            # The flushed book deltas, not a fresh recipe calculation, are authoritative.
            movements = db.scalars(select(StockMovement).where(StockMovement.document_id == doc.id)
                                   .order_by(StockMovement.line_number)).all()
            if len(movements) != len(entries) or any(
                (m.line_number, m.item_id, m.location_id, m.quantity, m.book_value_delta) !=
                (n, e['item_id'], e['location_id'], e['quantity'], e['quantity'] * e['unit_cost'])
                for n, (m, e) in enumerate(zip(movements, entries), 1)
            ):
                raise InventoryError('POS sale cost does not match the stock document.')
            row=PosSaleEvent(external_event_id=p.external_event_id,event_type=p.event_type,external_sale_id=p.external_sale_id,pos_system=p.pos_system,payload={**p.model_dump(mode='json'),'inventory_lot_allocations':lot_allocations,'resolved_recipes':accounting_lines},stock_document_id=doc.id)
            db.add(row); db.flush(); enqueue_event(db,destination_system='accounting',event_type='inventory.pos_sale_consumed',aggregate_type='pos_sale_event',aggregate_id=row.id,idempotency_key=f'accounting-pos:{p.external_event_id}',payload={'sale_id':p.external_sale_id,'stock_document_id':doc.id,'total_cost':str(total_cost),'lines':accounting_lines})
        else:
            # Refund/void is financial evidence, never proof that ingredients
            # physically returned. Correct an unused-sale mistake through an
            # authorized, audited inventory adjustment after physical review.
            if any(line.inventory_disposition not in {None, 'waste'} for line in p.lines):
                fail(409, 'Financial refunds and voids cannot restore recipe ingredients; use a controlled stock correction')
            sold = {}
            for line in PosSaleEventIn.model_validate(original.payload).lines:
                key = _pos_sale_line_key(line)
                sold[key] = sold.get(key, Decimal('0')) + line.quantity
            requested = {}
            for line in p.lines:
                key = _pos_sale_line_key(line)
                requested[key] = requested.get(key, Decimal('0')) + line.quantity
                if key not in sold or requested[key] > sold[key]:
                    fail(409, f'Refunded or voided quantity exceeds sold quantity for {line.external_product_id} and its original modifiers')
            row = PosSaleEvent(external_event_id=p.external_event_id, event_type=p.event_type,
                external_sale_id=p.external_sale_id, pos_system=p.pos_system,
                payload={**p.model_dump(mode='json'),REVERSAL_EVIDENCE_KEY:reversal_evidence}, stock_document_id=None,
                reversal_of_event_id=original.id)
            db.add(row)
            db.flush()
        add_audit(db,actor_user_id=user.id,action=f'pos.{p.event_type}',entity_type='pos_sale_event',entity_id=row.id,details={'external_sale_id':p.external_sale_id,'source_system':'hidden-oasis-pos'}); db.commit(); db.refresh(row); return row
    except IntegrityError:
        db.rollback(); fail(409,'POS sale lifecycle conflict')
    except InventoryError as exc:
        db.rollback(); fail(409,str(exc))

@router.get('/integrations/reconciliation',response_model=ReconciliationOut)
def reconciliation(db:Session=Depends(get_db),user:User=Depends(require_permission('integrations.read'))):
    require_global_operational_access(db,user)
    counts=dict(db.execute(select(IntegrationEvent.status,func.count()).group_by(IntegrationEvent.status)).all()); latest=db.scalar(select(func.max(PosSaleEvent.processed_at))); unprocessed=db.scalar(select(func.count()).select_from(PosSaleEvent).where(PosSaleEvent.status!='processed')) or 0
    return ReconciliationOut(pending_events=counts.get('pending',0)+counts.get('processing',0),failed_events=counts.get('failed',0),dead_letter_events=counts.get('dead_letter',0),unprocessed_pos_events=unprocessed,latest_pos_event_at=latest)
