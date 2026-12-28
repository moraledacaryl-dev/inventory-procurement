"""Prepaid expected delivery vertical slice; explicitly no payable/payment creation."""
import hashlib, hmac, json, os
from decimal import Decimal
from typing import Literal, Annotated
import httpx
from fastapi import APIRouter, Depends, Header, HTTPException
from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator
from sqlalchemy import select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session
from app.api.deps import get_current_user
from app.db.session import get_db
from app.models.expected_delivery import ExpectedDelivery as D, ExpectedDeliveryLine as L, ExpectedDeliveryReceipt as R, ExpectedDeliveryReceiptLine as RL, ExpectedDeliveryCODPayment as CP
from app.models.inventory import Item, Location, UnitOfMeasure
from app.models.procurement import Supplier
from app.models.user import User
from app.services.controls import add_audit, enqueue_event
from app.services.supplier_source_reference import claim_reference
from app.services.inventory import EXPECTED_DELIVERY_SERVICE_ID, InventoryError, post_document

router=APIRouter(tags=['expected-delivery'])
Qty=Annotated[Decimal,Field(ge=0,max_digits=18,decimal_places=4,allow_inf_nan=False)]
PositiveQty=Annotated[Decimal,Field(gt=0,max_digits=18,decimal_places=4,allow_inf_nan=False)]
Ref=Annotated[str,StringConstraints(strip_whitespace=True,min_length=1,max_length=120)]
class Strict(BaseModel): model_config=ConfigDict(extra='forbid')
class OwnerLine(Strict):
    item_id:str
    quantity:PositiveQty
    unit_cost:Qty
class OwnerCreate(Strict):
    supplier_id:str
    location_id:str
    receiver_id:int=Field(gt=0)
    order_reference:Ref
    payment_mode:Literal['prepaid','cod']='prepaid'
    payment_evidence_pending:bool=False
    cod_amount_due:PositiveQty|None=None
    payment_reference:Annotated[str,StringConstraints(strip_whitespace=True,min_length=1,max_length=180)]|None=None
    payment_evidence:Annotated[str,StringConstraints(strip_whitespace=True,min_length=1,max_length=1000)]|None=None
    currency:Literal['PHP']='PHP' # No unsafe FX conversion to inventory base value.
    lines:list[OwnerLine]=Field(min_length=1,max_length=100)
    @model_validator(mode='after')
    def validate_payment(self):
        if self.payment_mode=='prepaid':
            if self.cod_amount_due is not None:raise ValueError('Prepaid cannot authorize COD')
            if self.payment_evidence_pending:
                if self.payment_reference or self.payment_evidence:raise ValueError('Payment evidence pending: leave private payment fields blank until exact evidence is available')
            elif not self.payment_reference or not self.payment_evidence:raise ValueError('Prepaid requires original payment reference/evidence or explicit pending status')
        if self.payment_mode=='cod' and (not self.cod_amount_due or self.payment_reference or self.payment_evidence or self.payment_evidence_pending):raise ValueError('COD requires explicit authorized amount due; no prepaid payment evidence')
        return self
class Actor(Strict): receiver_id:int=Field(gt=0)
class ReceiptLine(Strict):
    line_id:str
    accepted:Qty
    rejected:Qty
    rejection_reason:Annotated[str,StringConstraints(strip_whitespace=True,max_length=240)]=''
    @model_validator(mode='after')
    def validate(self):
        if self.accepted+self.rejected<=0:raise ValueError('Record positive delivered quantity')
        if self.rejected and not self.rejection_reason:raise ValueError('Rejection reason required')
        return self
class Receipt(Actor):
    revision:int=Field(gt=0)
    parcel_reference:Ref
    idempotency_key:Annotated[str,StringConstraints(strip_whitespace=True,min_length=1,max_length=70)]
    lines:list[ReceiptLine]=Field(min_length=1,max_length=100)


def fail(status,msg):raise HTTPException(status,msg)
def owner(user=Depends(get_current_user)):
    if user.role!='owner':fail(403,'Owner access required')
    return user

def ops_credential(x_integration_token:str|None=Header(default=None)):
    expected=os.getenv('OPERATIONS_DELIVERY_COMMAND_KEY','').strip()
    if len(expected)<32:fail(503,'Delivery command service unavailable')
    if not x_integration_token or not hmac.compare_digest(expected,x_integration_token):fail(401,'Invalid delivery command credential')

def ops_fetch(path):
    base=os.getenv('OPERATIONS_DELIVERY_URL','').strip().rstrip('/')
    key=os.getenv('INVENTORY_DELIVERY_ROSTER_KEY','').strip()
    if not base or len(key)<32:fail(503,'Delivery identity verification unavailable')
    try:
        r=httpx.post(f'{base}/api/integrations/delivery-receivers/{path}',headers={'X-Integration-Api-Key':key},timeout=4,follow_redirects=False,trust_env=False)
        if r.status_code in {403,404}: fail(403,'Reception permission not authorized')
        r.raise_for_status();return r.json()
    except (httpx.HTTPError,ValueError):fail(503,'Delivery identity verification unavailable')

def verified(receiver_id):
    data=ops_fetch(f'{receiver_id}/verify')
    if not isinstance(data,dict) or data.get('operations_user_id')!=receiver_id or not isinstance(data.get('grant_revision'),int) or not isinstance(data.get('display_name'),str):fail(503,'Invalid delivery identity response')
    return data

def lines_for(db,d):return db.scalars(select(L).where(L.delivery_id==d.id).order_by(L.id)).all()

def staff_view(db,d):
    # Intentional explicit allowlist: no price, payment, supplier order reference, owner metadata or totals.
    return {**({'cod_amount_due':str(d.cod_amount_due),'cod_payment_reported':bool(db.scalar(select(CP.id).where(CP.delivery_id==d.id)))} if d.payment_mode=='cod' else {}),'id':d.id,'revision':d.revision,'destination':db.get(Location,d.location_id).name,'status':d.status,'lines':[{'id':l.id,'item_name':db.get(Item,l.item_id).name,'unit':db.get(UnitOfMeasure,db.get(Item,l.item_id).base_unit_id).code,'expected_quantity':str(l.quantity),'remaining_quantity':str(max(Decimal(0),l.quantity-l.accepted_quantity-l.refund_hold_quantity))} for l in lines_for(db,d)]}

def owner_view(db,d):
    receipt_rows=db.scalars(select(R).where(R.delivery_id==d.id).order_by(R.posted_at.desc())).all()
    receipts=[{'receipt_id':r.id,'parcel_reference':r.parcel_reference,'receiver_name':r.receiver_name,'posted_at':r.posted_at,'lines':[{'item_name':db.get(Item,db.get(L,l.delivery_line_id).item_id).name,'accepted':str(l.accepted),'rejected':str(l.rejected),'reason':l.rejection_reason} for l in db.scalars(select(RL).where(RL.receipt_id==r.id)).all()]} for r in receipt_rows]
    cod=db.scalar(select(CP).where(CP.delivery_id==d.id)) if d.payment_mode=='cod' else None
    return {'receipts':receipts,'private_cod_report':{'actual_amount':str(cod.actual_amount),'payment_reference':cod.payment_reference,'payment_evidence':cod.payment_evidence,'discrepancy':cod.discrepancy} if cod else None,**staff_view(db,d),'supplier_id':d.supplier_id,'order_reference':d.order_reference,'receiver_id':d.receiver_id,'payment_mode':d.payment_mode,'payment_evidence_pending':d.payment_evidence_pending,'payment_reference':d.payment_reference,'payment_evidence':d.payment_evidence,'currency':d.currency,'private_lines':[{'id':l.id,'item_id':l.item_id,'unit_cost':str(l.unit_cost),'accepted_quantity':str(l.accepted_quantity),'refund_hold_quantity':str(l.refund_hold_quantity)} for l in lines_for(db,d)]}

@router.get('/expected-deliveries/receiver-options')
def roster(_=Depends(owner)):
    rows=ops_fetch('roster')
    if not isinstance(rows,list):fail(503,'Delivery roster unavailable')
    return [{'operations_user_id':r['operations_user_id'],'display_name':r['display_name']} for r in rows if isinstance(r,dict) and 'operations_user_id' in r and 'display_name' in r]
@router.get('/expected-deliveries')
def owner_list(db:Session=Depends(get_db),_=Depends(owner)):
    return [owner_view(db,d) for d in db.scalars(select(D).order_by(D.authorized_at.desc())).all()]
@router.post('/expected-deliveries',status_code=201)
def create(p:OwnerCreate,db:Session=Depends(get_db),user=Depends(owner)):
    receiver=verified(p.receiver_id)
    supplier=db.get(Supplier,p.supplier_id);loc=db.get(Location,p.location_id)
    if not supplier or not supplier.is_active or not loc or not loc.is_active:fail(422,'Active supplier and destination required')
    if len({l.item_id for l in p.lines})!=len(p.lines):fail(422,'Duplicate item lines')
    for line in p.lines:
        item=db.get(Item,line.item_id)
        if not item or not item.is_active or not item.track_stock:fail(422,'Active stock item required')
    d=D(supplier_id=p.supplier_id,location_id=p.location_id,receiver_id=p.receiver_id,receiver_grant_revision=receiver['grant_revision'],authorized_by=user.id,order_reference=p.order_reference, payment_reference=p.payment_reference,payment_evidence=p.payment_evidence,payment_mode=p.payment_mode,payment_evidence_pending=p.payment_evidence_pending,cod_amount_due=p.cod_amount_due,currency=p.currency)
    try:
        db.add(d);db.flush()
        claim_reference(db,supplier_id=d.supplier_id,kind='order',reference=d.order_reference,source_kind='expected_delivery',source_id=d.id,allow_same=True)
        for line in p.lines:db.add(L(delivery_id=d.id,**line.model_dump()))
        add_audit(db,actor_user_id=user.id,action='expected_delivery.owner_authorized',entity_type='expected_delivery',entity_id=d.id,details={'receiver_id':p.receiver_id,'authorization_revision':d.revision})
        db.commit()
    except IntegrityError:db.rollback();fail(409,'Order already exists; do not record twice')
    return owner_view(db,d)

@router.post('/integrations/expected-deliveries/list')
def assigned(p:Actor,db:Session=Depends(get_db),_=Depends(ops_credential)):
    current=verified(p.receiver_id)
    return [staff_view(db,d) for d in db.scalars(select(D).where(D.receiver_id==p.receiver_id,D.receiver_grant_revision==current['grant_revision'],D.status.in_(['expected','partial','complete']))).all() if d.status!='complete' or (d.payment_mode=='cod' and not db.scalar(select(CP.id).where(CP.delivery_id==d.id)))]

def receipt_view(r):return {'receipt_id':r.id,'status':'receipt_recorded','parcel_reference':r.parcel_reference}

def principal(db):
    actor=db.get(User,EXPECTED_DELIVERY_SERVICE_ID)
    if actor is None:
        actor=User(id=EXPECTED_DELIVERY_SERVICE_ID,email='expected-delivery-posting@system.invalid',full_name='Expected delivery posting service',password_hash='NO_LOGIN',role='internal_delivery_service',is_active=False)
        db.add(actor);db.flush()
    if actor.is_active or actor.role!='internal_delivery_service':fail(503,'Posting principal invalid')
    return actor.id

@router.post('/integrations/expected-deliveries/{delivery_id}/receipt',status_code=201)
def receive(delivery_id:str,p:Receipt,db:Session=Depends(get_db),_=Depends(ops_credential)):
    current=verified(p.receiver_id)
    d=db.scalar(select(D).where(D.id==delivery_id).with_for_update())
    if not d or d.receiver_id!=p.receiver_id or d.receiver_grant_revision!=current['grant_revision']:fail(404,'Assigned delivery not found')
    fingerprint=hashlib.sha256(json.dumps({'id':d.id,'receipt':p.model_dump(mode='json')},sort_keys=True,separators=(',',':')).encode()).hexdigest()
    existing=db.scalar(select(R).where(R.idempotency_key==p.idempotency_key))
    if existing:
        if (existing.delivery_id != d.id or existing.receiver_id != p.receiver_id
                or existing.grant_revision != current['grant_revision'] or existing.fingerprint != fingerprint):
            fail(409, 'Receipt key already used')
        return receipt_view(existing)
    if d.revision!=p.revision or d.status not in ('expected','partial'):fail(409,'Delivery changed; refresh')
    if db.scalar(select(R.id).where(R.delivery_id==d.id,R.parcel_reference==p.parcel_reference)):fail(409,'Parcel already recorded')
    claim_reference(db,supplier_id=d.supplier_id,kind='parcel',reference=p.parcel_reference,source_kind='expected_delivery',source_id=d.id)
    ls={l.id:l for l in lines_for(db,d)}
    if len({l.line_id for l in p.lines})!=len(p.lines):fail(422,'Duplicate line')
    entries=[];private_lines=[]
    for row in p.lines:
        line=ls.get(row.line_id)
        if not line:fail(422,'Delivery line not found')
        if row.accepted+row.rejected>line.quantity-line.accepted_quantity-line.refund_hold_quantity:fail(409,'Delivered quantity exceeds remaining order')
        if row.accepted:entries.append({'item_id':line.item_id,'location_id':d.location_id,'quantity':row.accepted,'unit_cost':line.unit_cost,'reason':'expected delivery accepted'})
        private_lines.append({'item_id':line.item_id,'accepted_quantity':str(row.accepted),'rejected_quantity':str(row.rejected),'unit_cost':str(line.unit_cost)})
    try:
        # Serializes technical principal creation across unrelated orders on PostgreSQL.
        if db.bind.dialect.name=='postgresql':db.execute(text("select pg_advisory_xact_lock(hashtext('expected-delivery-principal'))"))
        doc=post_document(db,kind='expected_delivery_receipt',actor_id=principal(db),entries=entries,reference=d.id,idempotency_key=f'exp-delivery:{p.idempotency_key}',commit=False,allow_empty=True,expected_delivery_service=True)
        r=R(delivery_id=d.id,parcel_reference=p.parcel_reference,idempotency_key=p.idempotency_key,fingerprint=fingerprint,receiver_id=p.receiver_id,receiver_name=current['display_name'],grant_revision=current['grant_revision'],authorization_revision=d.revision,stock_document_id=doc.id)
        db.add(r);db.flush()
        for row in p.lines:
            line=ls[row.line_id];line.accepted_quantity+=row.accepted
            db.add(RL(receipt_id=r.id,delivery_line_id=line.id,accepted=row.accepted,rejected=row.rejected,rejection_reason=row.rejection_reason or None,unit_cost=line.unit_cost))
        d.status='complete' if all(l.accepted_quantity==l.quantity for l in ls.values()) else ('refund_review' if all(l.accepted_quantity+l.refund_hold_quantity>=l.quantity for l in ls.values()) else 'partial');d.revision+=1
        add_audit(db,actor_user_id=None,action='expected_delivery.received',entity_type='expected_delivery_receipt',entity_id=r.id,details={'source':'operations','receiver_id':p.receiver_id,'receiver_name':current['display_name'],'stock_document_id':doc.id})
        queue_receipt_review(db,d,r,private_lines)
        db.commit();return receipt_view(r)
    except InventoryError: db.rollback();fail(409,'Receipt requires inventory review; no stock posted')
    except IntegrityError:db.rollback();fail(409,'Receipt changed concurrently; refresh and retry same key')

class Reassign(Strict):
    receiver_id:int=Field(gt=0)
    revision:int=Field(gt=0)
@router.post('/expected-deliveries/{delivery_id}/assign')
def reassign(delivery_id:str,p:Reassign,user=Depends(owner),db:Session=Depends(get_db)):
    current=verified(p.receiver_id)
    d=db.scalar(select(D).where(D.id==delivery_id).with_for_update())
    if not d:fail(404,'Delivery not found')
    if d.revision!=p.revision or d.status not in ('expected','partial'):fail(409,'Delivery changed; refresh')
    before=d.receiver_id;d.receiver_id=p.receiver_id;d.receiver_grant_revision=current['grant_revision'];d.revision+=1
    add_audit(db,actor_user_id=user.id,action='expected_delivery.reassigned',entity_type='expected_delivery',entity_id=d.id,details={'previous_receiver_id':before,'receiver_id':p.receiver_id,'revision':d.revision})
    db.commit();return owner_view(db,d)

class CODReport(Actor):
    revision:int=Field(gt=0)
    idempotency_key:Annotated[str,StringConstraints(strip_whitespace=True,min_length=1,max_length=70)]
    actual_amount:PositiveQty
    evidence:Annotated[str,StringConstraints(strip_whitespace=True,min_length=1,max_length=1000)]
    payment_reference:Annotated[str,StringConstraints(strip_whitespace=True,min_length=1,max_length=180)]|None=None
    discrepancy:Annotated[str,StringConstraints(strip_whitespace=True,max_length=240)]=''
@router.post('/integrations/expected-deliveries/{delivery_id}/cod-payment',status_code=201)
def record_cod(delivery_id:str,p:CODReport,db:Session=Depends(get_db),_=Depends(ops_credential)):
    current=verified(p.receiver_id);d=db.scalar(select(D).where(D.id==delivery_id).with_for_update())
    if not d or d.receiver_id!=p.receiver_id or d.receiver_grant_revision!=current['grant_revision']:fail(404,'Assigned delivery not found')
    if d.payment_mode!='cod':fail(409,'This delivery does not authorize COD')
    fingerprint=hashlib.sha256(json.dumps({'delivery':d.id,'report':p.model_dump(mode='json')},sort_keys=True).encode()).hexdigest()
    old=db.scalar(select(CP).where(CP.idempotency_key==p.idempotency_key))
    if old:
        if (old.delivery_id != d.id or old.receiver_id != p.receiver_id
                or old.grant_revision != current['grant_revision'] or old.fingerprint != fingerprint):
            fail(409, 'Payment report key already used')
        return {'status':'payment_reported','payment_report_id':old.id}
    if d.revision!=p.revision or db.scalar(select(CP.id).where(CP.delivery_id==d.id)):fail(409,'Payment report already exists or delivery changed; refresh')
    if not d.cod_amount_due or p.actual_amount>d.cod_amount_due:fail(422,'Actual payment exceeds owner authorization; contact owner')
    if p.actual_amount!=d.cod_amount_due and not p.discrepancy:fail(422,'Explain payment discrepancy')
    try:
        row=CP(delivery_id=d.id,receiver_id=p.receiver_id,grant_revision=current['grant_revision'],authorization_revision=d.revision,idempotency_key=p.idempotency_key,fingerprint=fingerprint,actual_amount=p.actual_amount,payment_reference=p.payment_reference,payment_evidence=p.evidence,discrepancy=p.discrepancy or None)
        db.add(row);db.flush();d.revision+=1
        enqueue_event(db,destination_system='accounting',event_type='procurement.expected_delivery.cod_payment_reported',aggregate_type='expected_delivery_cod_payment',aggregate_id=row.id,idempotency_key=f'expected-cod-report:{row.id}',payload={'delivery_id':d.id,'payment_report_id':row.id,'payment_mode':'cod','authorized_amount':str(d.cod_amount_due),'actual_amount':str(p.actual_amount),'payment_reference':p.payment_reference,'payment_evidence':p.evidence,'discrepancy':p.discrepancy,'currency':d.currency,'reconciliation_status':'pending_actual_payment_review'})
        add_audit(db,actor_user_id=None,action='expected_delivery.cod_payment_reported',entity_type='expected_delivery_cod_payment',entity_id=row.id,details={'source':'operations','receiver_id':p.receiver_id,'receiver_name':current['display_name']})
        db.commit();return {'status':'payment_reported','payment_report_id':row.id}
    except IntegrityError:db.rollback();fail(409,'Payment report changed; retry same key')


def queue_receipt_review(db,d,r,lines):
    # Stock ledger reference is already enqueued by post_document. Wait for
    # actual owner payment evidence before the source-specific prepaid review.
    if d.payment_mode=='prepaid' and d.payment_evidence_pending:return
    event_type='procurement.expected_delivery.prepaid_received' if d.payment_mode=='prepaid' else 'procurement.expected_delivery.cod_received'
    status='pending_original_payment_review' if d.payment_mode=='prepaid' else 'pending_cod_review'
    enqueue_event(db,destination_system='accounting',event_type=event_type,aggregate_type='expected_delivery_receipt',aggregate_id=r.id,idempotency_key=f'expected-delivery-receipt:{r.id}',payload={'delivery_id':d.id,'receipt_id':r.id,'stock_document_id':r.stock_document_id,'supplier_id':d.supplier_id,'payment_mode':d.payment_mode,'payment_reference':d.payment_reference,'payment_evidence':d.payment_evidence,'cod_amount_due':str(d.cod_amount_due) if d.cod_amount_due is not None else None,'currency':d.currency,'reconciliation_status':status,'lines':lines})

class PaymentEvidence(Strict):
    payment_reference:Annotated[str,StringConstraints(strip_whitespace=True,min_length=1,max_length=180)]
    payment_evidence:Annotated[str,StringConstraints(strip_whitespace=True,min_length=1,max_length=1000)]
@router.post('/expected-deliveries/{delivery_id}/payment-evidence')
def provide_payment_evidence(delivery_id:str,p:PaymentEvidence,user=Depends(owner),db:Session=Depends(get_db)):
    d=db.scalar(select(D).where(D.id==delivery_id).with_for_update())
    if not d:fail(404,'Delivery not found')
    if d.payment_mode!='prepaid':fail(409,'Not a prepaid owner order')
    if not d.payment_evidence_pending:
        if d.payment_reference==p.payment_reference and d.payment_evidence==p.payment_evidence:return owner_view(db,d)
        fail(409,'Payment evidence already recorded; request audited correction')
    d.payment_reference=p.payment_reference;d.payment_evidence=p.payment_evidence;d.payment_evidence_pending=False;d.revision+=1
    for r in db.scalars(select(R).where(R.delivery_id==d.id)).all():
        private_lines=[{'item_id':db.get(L,line.delivery_line_id).item_id,'accepted_quantity':str(line.accepted),'rejected_quantity':str(line.rejected),'unit_cost':str(line.unit_cost)} for line in db.scalars(select(RL).where(RL.receipt_id==r.id)).all()]
        queue_receipt_review(db,d,r,private_lines)
    add_audit(db,actor_user_id=user.id,action='expected_delivery.original_payment_evidence_supplied',entity_type='expected_delivery',entity_id=d.id,details={'evidence_pending':False,'authorization_revision':d.revision})
    db.commit();return owner_view(db,d)
