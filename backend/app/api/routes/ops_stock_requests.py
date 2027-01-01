"""Operations named staff stock requests — one external requester, one normal PR queue item."""
import hmac,os,uuid
from decimal import Decimal
from urllib.parse import urlsplit
from uuid import UUID
import httpx
from fastapi import APIRouter,Depends,Header,HTTPException
from pydantic import BaseModel,ConfigDict,Field,StrictBool
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session,selectinload
from app.api.deps import get_current_user
from app.db.session import get_db
from app.models.user import User
from app.models.inventory import Item,Location,UnitOfMeasure
from app.models.ops_stock_request import OperationsStockRequestGrant as Grant
from app.models.procurement import PurchaseRequisition as PR,PurchaseRequisitionLine
from app.services.staff_stock_requests import RESTRICTED_DEPARTMENTS, inherited_department, request_catalog
from app.models.request_department import RequestDepartmentAssignment
from sqlalchemy import delete, or_
from typing import Literal
from app.services.controls import add_audit
from app.services.stock_request_continuation import submission_staff_id
router=APIRouter(tags=['operations-stock-requests'])
KEYS=('INVENTORY_STOCK_REQUEST_ROSTER_KEY','OPERATIONS_STOCK_REQUEST_COMMAND_KEY','OPERATIONS_DELIVERY_COMMAND_KEY','INVENTORY_DELIVERY_ROSTER_KEY','INVENTORY_STAFF_PURCHASE_REVIEW_KEY','ROOM_USAGE_COMMAND_KEY','STAFF_INTEGRATION_TOKEN','ACCOUNTING_INTEGRATION_TOKEN','COMMAND_CENTER_INTEGRATION_TOKEN','JWT_SECRET')
def secret(name):
    key=os.getenv(name,'').strip()
    if len(key)<32 or any(key==os.getenv(k,'').strip() for k in KEYS if k!=name):raise HTTPException(503,'Stock request bridge is not configured')
    return key

def ops_call(path):
    base=os.getenv('OPERATIONS_STOCK_REQUEST_URL','').rstrip('/')
    try:u=urlsplit(base);port=u.port
    except ValueError:raise HTTPException(503,'Stock request bridge is not configured')
    if u.scheme!='http' or u.hostname not in {'127.0.0.1','::1','localhost'} or not port or u.username or u.password or u.path or u.query or u.fragment:raise HTTPException(503,'Stock request bridge is not configured')
    try:
        with httpx.Client(timeout=8,trust_env=False,follow_redirects=False) as c:r=c.post(base+'/api/integrations/stock-request-staff/'+path,headers={'X-Integration-Api-Key':secret('INVENTORY_STOCK_REQUEST_ROSTER_KEY')},json={})
        if r.status_code in (401,403,404):raise HTTPException(403,'Staff account no longer eligible')
        r.raise_for_status();data=r.json()
        rows=data if path=='roster' else [data]
        if not isinstance(rows,list) or any(not isinstance(x,dict) or type(x.get('operations_user_id')) is not int or x['operations_user_id']<=0 or not isinstance(x.get('display_name'),str) or not x['display_name'] or len(x['display_name'])>120 or not isinstance(x.get('departments'),list) or not x['departments'] or any(y not in ('Front Desk','Housekeeping') for y in x['departments']) for x in rows):raise ValueError('Invalid roster response')
        return data
    except (httpx.HTTPError,ValueError):raise HTTPException(503,'Staff roster unavailable')

def owner(user:User=Depends(get_current_user)):
    if user.role!='owner':raise HTTPException(403,'Owner access required')
    return user

def command_auth(x_integration_token:str|None=Header(default=None)):
    if not hmac.compare_digest(secret('OPERATIONS_STOCK_REQUEST_COMMAND_KEY'),x_integration_token or ''):raise HTTPException(401,'Invalid stock request command credential')

class GrantInput(BaseModel):
    model_config=ConfigDict(extra='forbid')
    operations_user_id:int=Field(gt=0)
    location_id:UUID
    department_name:str=Field(min_length=1,max_length=100)
    enabled:StrictBool
    expected_revision:int=Field(ge=0)

def grant_view(row):return {k:getattr(row,k) for k in ('id','operations_user_id','display_name','department_name','location_id','enabled','revision')}
@router.get('/operations-stock-request-grants')
def grants(db:Session=Depends(get_db),user=Depends(owner)):
    rows=db.scalars(select(Grant).order_by(Grant.display_name,Grant.location_id)).all()
    locations=db.scalars(select(Location).where(Location.is_active.is_(True)).order_by(Location.name)).all()
    try:secret('OPERATIONS_STOCK_REQUEST_COMMAND_KEY');roster=ops_call('roster');ready=True
    except HTTPException:roster=[];ready=False
    return {'configured':ready,'grants':[grant_view(x) for x in rows], 'locations':[{'id':l.id,'name':l.name} for l in locations],'roster':roster}
@router.put('/operations-stock-request-grants')
def set_grant(p:GrantInput,db:Session=Depends(get_db),user=Depends(owner)):
    loc=db.get(Location,str(p.location_id))
    if not loc:raise HTTPException(404,'Store not found')
    row=db.scalar(select(Grant).where(Grant.location_id==loc.id,Grant.operations_user_id==p.operations_user_id).with_for_update())
    if (row.revision if row else 0)!=p.expected_revision:raise HTTPException(409,'Grant changed; refresh')
    if p.enabled:
        secret('OPERATIONS_STOCK_REQUEST_COMMAND_KEY')
        eligible=ops_call(f'{p.operations_user_id}/verify')
        if not loc.is_active or eligible.get('operations_user_id')!=p.operations_user_id or p.department_name not in eligible.get('departments',[]):raise HTTPException(403,'Staff member or store not eligible')
        name=eligible['display_name']
    elif row:name=row.display_name
    else:raise HTTPException(404,'Grant not found')
    if row and row.enabled==p.enabled and row.department_name==p.department_name:return grant_view(row)
    if not row:row=Grant(operations_user_id=p.operations_user_id,location_id=loc.id,revision=0);db.add(row)
    row.enabled=p.enabled;row.department_name=p.department_name;row.display_name=name;row.revision+=1;row.updated_by_user_id=user.id
    try:
        db.flush();add_audit(db,actor_user_id=user.id,action='operations_stock_request_grant.changed',entity_type='operations_stock_request_grant',entity_id=row.id,details={'operations_user_id':row.operations_user_id,'location_id':loc.id,'enabled':row.enabled,'revision':row.revision});db.commit()
    except IntegrityError:db.rollback();raise HTTPException(409,'Grant changed concurrently; refresh')
    return grant_view(row)

class Actor(BaseModel):
    model_config=ConfigDict(extra='forbid')
    operations_user_id:int=Field(gt=0)
class Catalog(Actor):location_id:UUID|None=None
class Submit(Actor):
    model_config=ConfigDict(extra='forbid',str_strip_whitespace=True)
    location_id:UUID
    item_id:UUID
    quantity:Decimal=Field(gt=0,max_digits=18,decimal_places=4,allow_inf_nan=False)
    note:str=Field(default='',max_length=300)
    client_reference:UUID
    grant_revision:int=Field(gt=0)

def active_grants(db,actor_id,location=None,lock=False):
    actor=ops_call(f'{actor_id}/verify')
    if actor.get('operations_user_id')!=actor_id:raise HTTPException(403,'Staff identity does not match')
    stmt=select(Grant,Location).join(Location,Grant.location_id==Location.id).where(Grant.operations_user_id==actor_id,Grant.enabled.is_(True),Location.is_active.is_(True),Grant.department_name.in_(actor.get('departments',[])))
    if location:stmt=stmt.where(Grant.location_id==location)
    if lock:stmt=stmt.with_for_update()
    return actor, list(db.execute(stmt.order_by(Location.name)))

def public_view(db,row):
    loc=db.get(Location,row.location_id)
    result=[]
    for line in row.lines:
        item=db.get(Item,line.item_id);unit=db.get(UnitOfMeasure,item.base_unit_id)
        result.append({'item_id':item.id,'item_name':item.name,'unit':unit.code,'quantity':str(line.quantity)})
    return {'id':row.id,'reference':row.requisition_number,'status':row.status,'location_id':row.location_id,'location_name':loc.name,'note':row.justification,'lines':result}

@router.post('/integrations/stock-requests/catalog')
def catalog(p:Catalog,db:Session=Depends(get_db),_=Depends(command_auth)):
    _,grants=active_grants(db,p.operations_user_id)
    location=str(p.location_id) if p.location_id else (grants[0][1].id if grants else None)
    if location and not any(x[1].id==location for x in grants):raise HTTPException(403,'Store not assigned')
    selected = next((g for g,l in grants if l.id == location), None)
    return {'locations':[{'id':l.id,'name':l.name,'grant_revision':g.revision} for g,l in grants],'location_id':location,'items':[{'id':i.id,'name':i.name,'unit':u.code,'precision':min(u.precision,4)} for i,u in request_catalog(db,location,{selected.department_name})] if selected else []}

@router.post('/integrations/stock-requests/history')
def history(p:Actor,db:Session=Depends(get_db),_=Depends(command_auth)):
    _,grants=active_grants(db,p.operations_user_id)
    allowed=[l.id for g,l in grants]
    rows=db.scalars(select(PR).options(selectinload(PR.lines)).where(PR.operations_requester_id==p.operations_user_id,PR.location_id.in_(allowed)).order_by(PR.created_at.desc()).limit(100)).all()
    return [public_view(db,r) for r in rows]

@router.post('/integrations/stock-requests/submit',status_code=201)
def submit(p:Submit,db:Session=Depends(get_db),_=Depends(command_auth)):
    actor,grants=active_grants(db,p.operations_user_id,str(p.location_id),lock=True)
    if not grants:raise HTTPException(403,'Store not assigned')
    grant,loc=grants[0]
    if grant.revision!=p.grant_revision:raise HTTPException(409,'Store assignment changed; refresh')
    ident=str(uuid.uuid5(uuid.NAMESPACE_URL,f'hidden-oasis/operations-stock-request/{p.operations_user_id}/{p.client_reference}'))
    def replay(row):
        if row.operations_requester_id!=p.operations_user_id or row.operations_grant_revision!=p.grant_revision or row.location_id!=loc.id or row.justification!=p.note or len(row.lines)!=1 or row.lines[0].item_id!=str(p.item_id) or Decimal(row.lines[0].quantity)!=p.quantity:raise HTTPException(409,'Request changed; review existing request')
        return public_view(db,row)
    existing=db.get(PR,ident)
    if existing:return replay(existing)
    db.scalar(select(Item).where(Item.id == str(p.item_id)).with_for_update())
    pair=next(((i,u) for i,u in request_catalog(db,loc.id,{grant.department_name}) if i.id==str(p.item_id)),None)
    if not pair:raise HTTPException(422,'Choose an item from your assigned store')
    item,unit=pair
    if p.quantity.normalize().as_tuple().exponent < -min(unit.precision,4):raise HTTPException(422,'Check the stock unit and quantity')
    row=PR(id=ident,requisition_number=f'PR-OP-{ident}',department=grant.department_name,location_id=loc.id,justification=p.note,status='submitted',requested_by_user_id=None,operations_requester_id=p.operations_user_id,operations_requester_name=actor['display_name'],operations_grant_revision=grant.revision)
    row.lines=[PurchaseRequisitionLine(item_id=item.id,quantity=p.quantity,estimated_unit_cost=item.standard_cost,notes='Operations stock request')];db.add(row)
    try:
        db.flush()
        evidence={'source':'operations','operations_user_id':p.operations_user_id,'location_id':loc.id,'grant_revision':grant.revision}
        linked_staff_id=submission_staff_id(db,p.operations_user_id,grant.department_name,ops_call)
        if linked_staff_id is not None:
            evidence['source_staff_id']=linked_staff_id
        add_audit(db,actor_user_id=None,action='requisition.submitted',entity_type='purchase_requisition',entity_id=ident,details=evidence);db.commit()
    except IntegrityError:
        db.rollback();existing=db.get(PR,ident)
        if existing:
            # A concurrent revoke must not grant a replay receipt.
            _,live=active_grants(db,p.operations_user_id,str(p.location_id),lock=True)
            if not live or live[0][0].revision!=p.grant_revision:raise HTTPException(403,'Store assignment changed')
            return replay(existing)
        raise HTTPException(409,'Request not confirmed; retry unchanged')
    return public_view(db,db.get(PR,ident))


class SupplyDepartmentsInput(BaseModel):
    model_config = ConfigDict(extra='forbid')
    departments: list[Literal['Housekeeping','Kitchen','Cafe','Bar']] = Field(max_length=4)
    expected_departments: list[Literal['Housekeeping','Kitchen','Cafe','Bar']] = Field(max_length=4)


def supply_view(db, item):
    current = sorted(db.scalars(select(RequestDepartmentAssignment.department).where(RequestDepartmentAssignment.item_id == item.id)))
    inherited = inherited_department(db, item)
    return {'id':item.id,'name':item.name,'sku':item.sku,'departments':current,'inherited_department':inherited if inherited in RESTRICTED_DEPARTMENTS else None}


@router.get('/stock-request-item-departments')
def supply_items(search: str = '', db: Session=Depends(get_db), user=Depends(owner)):
    if len(search.strip()) < 2: return []
    term = '%' + search.strip()[:100].replace('\\','\\\\').replace('%','\\%').replace('_','\\_') + '%'
    stmt = select(Item).where(Item.is_active.is_(True),Item.track_stock.is_(True),or_(Item.name.ilike(term,escape='\\'),Item.sku.ilike(term,escape='\\'))).order_by(Item.name,Item.id).limit(50)
    return [supply_view(db,item) for item in db.scalars(stmt)]


@router.put('/stock-request-item-departments/{item_id}')
def set_supply_departments(item_id: UUID, p: SupplyDepartmentsInput, db: Session=Depends(get_db), user=Depends(owner)):
    item = db.scalar(select(Item).where(Item.id == str(item_id),Item.is_active.is_(True),Item.track_stock.is_(True)).with_for_update())
    if not item: raise HTTPException(404,'Supply not found')
    current = supply_view(db,item)
    if set(current['departments']) != set(p.expected_departments): raise HTTPException(409,'Supply access changed. Search again.')
    departments = sorted(set(p.departments))
    if current['departments'] == departments: return current
    db.execute(delete(RequestDepartmentAssignment).where(RequestDepartmentAssignment.item_id == item.id))
    db.add_all([RequestDepartmentAssignment(item_id=item.id,department=d) for d in departments])
    add_audit(db,actor_user_id=user.id,action='stock_request_item_departments.changed',entity_type='item',entity_id=item.id,details={'departments':departments})
    db.commit()
    return supply_view(db,item)
