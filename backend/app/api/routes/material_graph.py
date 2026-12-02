"""Audited review workspaces, never an automatic culinary import."""
import json
from datetime import timezone
from decimal import Decimal
from typing import Literal
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import select, text
from sqlalchemy.orm import Session, selectinload
from app.api.deps import require_permission
from app.db.session import get_db
from app.models.inventory import Item, UnitOfMeasure, Location
from app.models.production import Recipe, RecipeLine
from app.models.readiness import DataImportJob
from app.models.user import User
from app.schemas.production import RecipeCreate, RecipeLineIn
from app.services.controls import add_audit
from app.services.material_graph_review import analyze_graph, graph_digest
from app.services.material_bom import production_plan
from app.services.inventory import InventoryError
from app.services.operational_authorization import require_global_operational_access, require_scoped_locations
from app.api.routes.production import require_recipe_item, INGREDIENT_BEHAVIORS, OUTPUT_BEHAVIORS
from app.services.recipe_validation import assert_acyclic_recipe
from app.services.material_bom import validate_formulation
from app.services.recipe_dependencies import dependency_review
from app.models.inventory_operations import InventoryLot, LotBalance
from app.services.inventory import _balance, post_document
from app.services.count_entry import checked_quantity
from sqlalchemy.exc import IntegrityError

router=APIRouter(tags=['material-graph'])


def catalogue(db):
    return [{key:getattr(i,key) for key in ['id','sku','name','base_unit_id','material_kind','is_active','track_stock']}
            for i in db.scalars(select(Item)).all()]


def job_row(db,job_id,lock=False):
    stmt=select(DataImportJob).where(DataImportJob.id==job_id,DataImportJob.import_type=='material_graph')
    if lock:stmt=stmt.with_for_update()
    job=db.scalar(stmt)
    if not job:raise HTTPException(404,'Material graph review not found')
    return job


def reviewed(db,job):
    return {'job_id':job.id,**analyze_graph(job.summary['graph'],catalogue(db),job.summary.get('mappings',{}),job.summary.get('dispositions',{}))}


class GraphPreview(BaseModel):
    filename:str=Field(default='inventory_graph.json',max_length=240)
    graph:dict


@router.post('/material-graph/preview',status_code=201)
def preview(payload:GraphPreview,db:Session=Depends(get_db),user:User=Depends(require_permission('inventory.*'))):
    require_global_operational_access(db,user)
    try:report=analyze_graph(payload.graph,catalogue(db))
    except (ValueError,KeyError,TypeError,RecursionError) as exc:raise HTTPException(422,f'Invalid review graph: {exc}')
    digest=report['sha256']
    if db.bind.dialect.name=='postgresql':
        db.execute(text('select pg_advisory_xact_lock(hashtext(:key))'),{'key':'material-graph:'+digest})
    for job in db.scalars(select(DataImportJob).where(DataImportJob.import_type=='material_graph')).all():
        if job.summary.get('sha256')==digest:return reviewed(db,job)
    job=DataImportJob(import_type='material_graph',filename=payload.filename,status='review',
        summary={'sha256':digest,'graph':payload.graph,'mappings':{},'draft_recipes':{}},errors=[],created_by_user_id=user.id)
    db.add(job);db.flush()
    add_audit(db,actor_user_id=user.id,action='material_graph.reviewed',entity_type='data_import_job',entity_id=job.id,details={'sha256':digest,**report['summary']})
    db.commit();return {'job_id':job.id,**report}


@router.get('/material-graph')
def reviews(db:Session=Depends(get_db),user:User=Depends(require_permission('reports.read'))):
    require_global_operational_access(db,user)
    return [{'id':j.id,'filename':j.filename,'status':j.status,'created_at':j.created_at if j.created_at.tzinfo else j.created_at.replace(tzinfo=timezone.utc),'sha256':j.summary.get('sha256')}
            for j in db.scalars(select(DataImportJob).where(DataImportJob.import_type=='material_graph').order_by(DataImportJob.created_at.desc())).all()]


@router.get('/material-graph/{job_id}')
def review(job_id:str,db:Session=Depends(get_db),user:User=Depends(require_permission('reports.read'))):
    require_global_operational_access(db,user)
    return reviewed(db,job_row(db,job_id))


class ItemMapping(BaseModel):
    review_key:str
    item_id:str
    verified_physical_product:bool
    evidence:str=Field(min_length=5,max_length=1000)


@router.post('/material-graph/{job_id}/mappings')
def map_item(job_id:str,payload:ItemMapping,db:Session=Depends(get_db),user:User=Depends(require_permission('inventory.*'))):
    require_global_operational_access(db,user)
    job=job_row(db,job_id,True)
    source=next((r for r in job.summary['graph']['items'] if r['item_id']==payload.review_key),None)
    item=db.get(Item,payload.item_id)
    if not source or not item or not item.is_active:raise HTTPException(422,'Review key and active real item UUID are required')
    if not payload.verified_physical_product:raise HTTPException(422,'Verify product, pack, raw/cooked form and unit first')
    kinds={'RAW_PURCHASED':'purchased','STOCKED_SEMI':'semi_finished','FINISHED_MENU':'menu',
           'ON_DEMAND_COMPONENT':'non_stocked','PACKAGING':'packaging','UTILITY':'utility'}
    if item.material_kind!=kinds[source['kind']]:raise HTTPException(422,'Classify the actual item material kind before mapping')
    if source['kind']=='ON_DEMAND_COMPONENT' and item.track_stock:raise HTTPException(422,'An on-demand component must be non-stocked')
    if source['kind'] in {'RAW_PURCHASED','STOCKED_SEMI','PACKAGING'} and not item.track_stock:
        raise HTTPException(422,'Purchased and stocked preparation mappings require a physical stock item')
    mapping={'item_id':item.id,'sku':item.sku,'name':item.name,'base_unit_id':item.base_unit_id,'material_kind':item.material_kind,'track_stock':item.track_stock,'evidence':payload.evidence}
    job.summary={**job.summary,'mappings':{**job.summary.get('mappings',{}),payload.review_key:mapping},
        'dispositions':{**job.summary.get('dispositions',{}),payload.review_key:{'disposition':'mapped','reason':payload.evidence}}}
    add_audit(db,actor_user_id=user.id,action='material_graph.item_mapped',entity_type='data_import_job',entity_id=job.id,
              details={'review_key':payload.review_key,**mapping})
    db.commit();return reviewed(db,job)


class CandidateDisposition(BaseModel):
    review_key:str
    disposition:Literal['exclude_candidate','reference_only','held','unresolved']
    reason:str=Field(min_length=5,max_length=1000)
    confirmed:bool


@router.post('/material-graph/{job_id}/dispositions')
def disposition(job_id:str,payload:CandidateDisposition,db:Session=Depends(get_db),user:User=Depends(require_permission('inventory.*'))):
    require_global_operational_access(db,user);job=job_row(db,job_id,True)
    if not payload.confirmed:raise HTTPException(422,'Confirm the candidate decision and evidence')
    if not any(row['item_id']==payload.review_key for row in job.summary['graph']['items']):raise HTTPException(404,'Review key not found')
    mappings=dict(job.summary.get('mappings',{}))
    if payload.disposition in {'exclude_candidate','reference_only'}:mappings.pop(payload.review_key,None)
    job.summary={**job.summary,'mappings':mappings,'dispositions':{**job.summary.get('dispositions',{}),
        payload.review_key:{'disposition':payload.disposition,'reason':payload.reason}}}
    add_audit(db,actor_user_id=user.id,action='material_graph.candidate_decided',entity_type='data_import_job',entity_id=job.id,details=payload.model_dump())
    db.commit();return reviewed(db,job)


class ResolvedSourceLine(BaseModel):
    source_line_index:int=Field(ge=0)
    include:bool
    quantity_in_item_base_unit:Decimal|None=Field(default=None,gt=0)
    component_recipe_id:str|None=None
    evidence:str=Field(min_length=5,max_length=1000)


class DraftFromSource(BaseModel):
    code:str=Field(min_length=1,max_length=60)
    measured_yield_quantity:Decimal=Field(gt=0)
    yield_evidence:str=Field(min_length=5,max_length=1000)
    source_verified:bool
    lines:list[ResolvedSourceLine]


@router.post('/material-graph/{job_id}/formulas/{formula_key}/draft',status_code=201)
def draft(job_id:str,formula_key:str,payload:DraftFromSource,db:Session=Depends(get_db),user:User=Depends(require_permission('inventory.*'))):
    require_global_operational_access(db,user)
    job=job_row(db,job_id,True);report=reviewed(db,job)
    formula=next((r for r in report['formulas'] if r['formula_id']==formula_key),None)
    if not formula:raise HTTPException(404,'Formula review key not found')
    prior=job.summary.get('draft_recipes',{}).get(formula_key)
    request_digest=graph_digest(payload.model_dump(mode='json'))
    if prior:
        if prior['request_sha256']!=request_digest:raise HTTPException(409,'Source already has a different draft; use recipe versioning')
        return {'recipe_id':prior['recipe_id'],'status':'draft','replayed':True}
    source_indices={line['source_line_index'] for line in formula['inputs']}
    if len(payload.lines)!=len({line.source_line_index for line in payload.lines}) or {line.source_line_index for line in payload.lines}!=source_indices:
        raise HTTPException(422,'Resolve every source line exactly once, including excluded alternatives')
    if not source_indices:raise HTTPException(422,'A held formula with no inputs cannot create a recipe')
    verified={r['item_id']:r['mapped_item_id'] for r in report['items']}
    output=verified.get(formula['output_item_id'])
    if not output:raise HTTPException(422,'Map and verify the actual output item first')
    source={line['source_line_index']:line for line in formula['inputs']};lines=[]
    for resolved in payload.lines:
        if not resolved.include:continue
        item_id=verified.get(source[resolved.source_line_index]['input_item_id'])
        if not item_id or resolved.quantity_in_item_base_unit is None:raise HTTPException(422,'Included lines need verified mappings and measured base-unit quantities')
        lines.append(RecipeLineIn(ingredient_item_id=item_id,quantity=resolved.quantity_in_item_base_unit,component_recipe_id=resolved.component_recipe_id))
    blockers=[]
    if not payload.source_verified:blockers.append('SOURCE_VERIFICATION_REQUIRED')
    if formula['status'].startswith('HOLD'):blockers.append(formula['status'])
    role='control' if formula['status']=='CONTROL_REVIEW' else 'trial'
    if not lines or len({line.ingredient_item_id for line in lines})!=len(lines):
        raise HTTPException(422,'Include at least one input; combine verified phase totals once or exclude alternatives with evidence')
    definition=RecipeCreate(code=payload.code,name=formula_key,output_item_id=output,
        yield_quantity=payload.measured_yield_quantity,lines=lines,formulation_role=role,
        source_reference=json.dumps({'review_sha256':report['sha256'],'formula_key':formula_key,'source':formula['source'],
            'yield_evidence':payload.yield_evidence,
            'menu_configurations':[row for row in job.summary['graph']['menu_variants'] if row['formula_id']==formula_key],
            'line_resolutions':[{**row,'canonical_item_id':verified.get(source[row['source_line_index']]['input_item_id']),
                'base_unit_id':db.get(Item,verified[source[row['source_line_index']]['input_item_id']]).base_unit_id if verified.get(source[row['source_line_index']]['input_item_id']) else None}
                for row in payload.model_dump(mode='json')['lines']]},sort_keys=True),release_blockers=blockers)
    if not lines:raise HTTPException(422,'At least one resolved input is required')
    require_recipe_item(db,output,OUTPUT_BEHAVIORS,'Output item')
    for line in lines:require_recipe_item(db,line.ingredient_item_id,INGREDIENT_BEHAVIORS,'Ingredient')
    try:
        assert_acyclic_recipe(db,output,[line.ingredient_item_id for line in lines])
        validate_formulation(db,output,role,lines)
    except ValueError as exc:raise HTTPException(422,str(exc))
    data=definition.model_dump(exclude={'lines'})
    data['code']=definition.code.upper().strip()
    recipe=Recipe(**data,created_by_user_id=user.id)
    recipe.lines=[RecipeLine(**line.model_dump()) for line in lines]
    db.add(recipe)
    try:db.flush()
    except IntegrityError:
        db.rollback();raise HTTPException(409,'Draft recipe code already exists; choose its existing version or a different code')
    add_audit(db,actor_user_id=user.id,action='material_graph.draft_created',entity_type='recipe',entity_id=recipe.id,
        details={'job_id':job.id,'formula_key':formula_key,'sha256':report['sha256'],'release_blockers':blockers})
    job=job_row(db,job_id,True)
    job.summary={**job.summary,'draft_recipes':{**job.summary.get('draft_recipes',{}),formula_key:{'recipe_id':recipe.id,'request_sha256':request_digest}}}
    db.commit();return {'recipe_id':recipe.id,'status':recipe.status,'release_blockers':recipe.release_blockers,'replayed':False}


class PlanRequest(BaseModel):
    location_id:str
    target_output_quantity:Decimal=Field(gt=0)


@router.post('/recipes/{recipe_id}/material-plan')
def plan(recipe_id:str,payload:PlanRequest,db:Session=Depends(get_db),user:User=Depends(require_permission('reports.read'))):
    require_scoped_locations(db,user,{payload.location_id})
    location=db.get(Location,payload.location_id)
    if not location or not location.is_active:raise HTTPException(422,'Choose an actual active location')
    recipe=db.scalar(select(Recipe).where(Recipe.id==recipe_id).options(selectinload(Recipe.lines)))
    if not recipe or recipe.status!='approved' or recipe.release_blockers:raise HTTPException(409,'Select a resolved approved recipe')
    try:return production_plan(db,recipe,payload.target_output_quantity,payload.location_id)
    except InventoryError as exc:raise HTTPException(422,str(exc))


@router.get('/recipes/{recipe_id}/dependencies')
def dependencies(recipe_id:str,location_id:str,db:Session=Depends(get_db),user:User=Depends(require_permission('reports.read'))):
    require_scoped_locations(db,user,{location_id})
    if not db.get(Location,location_id):raise HTTPException(422,'Choose an actual location')
    recipe=db.scalar(select(Recipe).where(Recipe.id==recipe_id).options(selectinload(Recipe.lines)))
    if not recipe:raise HTTPException(404,'Recipe not found')
    try:return dependency_review(db,recipe,location_id)
    except InventoryError as exc:raise HTTPException(422,str(exc))


class LotTransfer(BaseModel):
    lot_id:str
    source_location_id:str
    destination_location_id:str
    quantity:Decimal=Field(gt=0)
    idempotency_key:str=Field(min_length=8,max_length=100)


@router.post('/lot-transfers',status_code=201)
def transfer_lot(payload:LotTransfer,db:Session=Depends(get_db),user:User=Depends(require_permission('inventory.*'))):
    require_scoped_locations(db,user,{payload.source_location_id,payload.destination_location_id})
    if payload.source_location_id==payload.destination_location_id:raise HTTPException(422,'Select different actual storage locations')
    lot=db.get(InventoryLot,payload.lot_id)
    if not lot:raise HTTPException(404,'Lot not found')
    try:checked_quantity(payload.quantity,db.get(UnitOfMeasure,db.get(Item,lot.item_id).base_unit_id).precision)
    except ValueError as exc:raise HTTPException(422,str(exc))
    if db.bind.dialect.name=='postgresql':db.execute(text('select pg_advisory_xact_lock(hashtext(:key))'),{'key':payload.idempotency_key})
    from app.models.inventory import StockDocument
    prior=db.scalar(select(StockDocument).where(StockDocument.idempotency_key==payload.idempotency_key))
    entries=[{'item_id':lot.item_id,'location_id':payload.source_location_id,'quantity':-payload.quantity,'unit_cost':0,'reason':'lot storage transfer out','lot_managed_externally':True},
             {'item_id':lot.item_id,'location_id':payload.destination_location_id,'quantity':payload.quantity,'unit_cost':0,'cost_from_location_id':payload.source_location_id,'reason':'lot storage transfer in','lot_managed_externally':True}]
    try:
        if prior:
            doc=post_document(db,kind='transfer',actor_id=user.id,entries=entries,reference=lot.lot_number,idempotency_key=payload.idempotency_key,commit=False)
            return {'document_id':doc.id,'lot_id':lot.id,'replayed':True}
        for location_id in sorted({payload.source_location_id,payload.destination_location_id}):_balance(db,lot.item_id,location_id)
        source=db.scalar(select(LotBalance).where(LotBalance.lot_id==lot.id,LotBalance.location_id==payload.source_location_id).with_for_update())
        if not source or Decimal(source.quantity)<payload.quantity:raise InventoryError('Insufficient quantity in this lot at the source')
        target=db.scalar(select(LotBalance).where(LotBalance.lot_id==lot.id,LotBalance.location_id==payload.destination_location_id).with_for_update())
        if not target:target=LotBalance(lot_id=lot.id,location_id=payload.destination_location_id,quantity=0);db.add(target)
        source.quantity=Decimal(source.quantity)-payload.quantity;target.quantity=Decimal(target.quantity)+payload.quantity
        doc=post_document(db,kind='transfer',actor_id=user.id,entries=entries,reference=lot.lot_number,idempotency_key=payload.idempotency_key,commit=False)
        add_audit(db,actor_user_id=user.id,action='inventory.lot_transferred',entity_type='inventory_lot',entity_id=lot.id,
            details={**payload.model_dump(mode='json'),'document_id':doc.id})
        db.commit();return {'document_id':doc.id,'lot_id':lot.id,'replayed':False}
    except (InventoryError,IntegrityError) as exc:db.rollback();raise HTTPException(409,str(exc))
