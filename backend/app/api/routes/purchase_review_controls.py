"""Owner-reviewed staff stock receipts and expected delivery discrepancy dispositions."""
import hashlib,json,os
from decimal import Decimal,ROUND_HALF_UP
from typing import Annotated,Literal
import httpx
from sqlalchemy import select,text,func
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session
from fastapi import APIRouter,Depends,HTTPException
from pydantic import Field,StringConstraints,model_validator
from app.db.session import get_db
from app.models.expected_delivery import StaffPurchaseStockPosting as SP,StaffPurchaseStockLine as SL,ExpectedDeliveryDiscrepancyReview as DR,ExpectedDelivery as D,ExpectedDeliveryLine as L,ExpectedDeliveryReceipt as R,ExpectedDeliveryReceiptLine as RL
from app.models.inventory import Location,Item
from app.models.procurement import Supplier
from app.services.supplier_source_reference import claim_reference
from app.services.controls import add_audit,enqueue_event
from app.services.inventory import post_document,InventoryError
from app.api.routes.expected_delivery import Strict,Qty,PositiveQty,owner,fail

router=APIRouter(tags=['purchase-review-controls'])
Money=Annotated[Decimal,Field(gt=0,max_digits=18,decimal_places=2,allow_inf_nan=False)]
Key=Annotated[str,StringConstraints(strip_whitespace=True,min_length=1,max_length=70)]
Note=Annotated[str,StringConstraints(strip_whitespace=True,min_length=1,max_length=1000)]

def canonical(value):return hashlib.sha256(json.dumps(value,sort_keys=True,separators=(',',':'),default=str).encode()).hexdigest()
def fetch_staff(path):
    base=os.getenv('OPERATIONS_DELIVERY_URL','').rstrip('/')
    key=os.getenv('INVENTORY_STAFF_PURCHASE_REVIEW_KEY','').strip()
    if not base or len(key)<32:fail(503,'Staff purchase review service unavailable')
    try:
        r=httpx.post(f'{base}/api/integrations/staff-supply-purchase-review/{path}',headers={'X-Integration-Api-Key':key},timeout=5,follow_redirects=False,trust_env=False)
        if r.status_code in (404,409):fail(r.status_code,'Staff purchase is not owner-approved for follow-up')
        r.raise_for_status();return r.json()
    except (httpx.HTTPError,ValueError):fail(503,'Staff purchase review service unavailable')

def source_verified(purchase_id):
    src=fetch_staff(f'{purchase_id}/verify')
    try:
        if (not isinstance(src,dict) or src['id']!=purchase_id or src['status']!='approved_for_followup' or type(src['paid']) is not bool or src['currency']!='PHP' or not src['reviewed_by_owner_id'] or not src['submitted_by_id'] or not src['receipt_reference'] or not src['reviewed_at'] or src['source_event_id']!=f'staff-supply-purchase:{purchase_id}:owner-approved' or (not src['paid'] and not src['supplier_name'])):raise ValueError()
        amount=Decimal(src['actual_amount'])
        if not amount.is_finite() or amount<=0 or amount.quantize(Decimal('.01'))!=amount:raise ValueError()
    except (ValueError,KeyError,TypeError,ArithmeticError):fail(503,'Invalid owner-approved staff purchase source')
    return src,amount

class StaffStockLine(Strict):
    item_id:str
    accepted_quantity:Qty
    rejected_quantity:Qty
    unit_cost:Qty
    rejection_reason:Annotated[str,StringConstraints(strip_whitespace=True,max_length=240)]=''
    @model_validator(mode='after')
    def rule(self):
        if self.accepted_quantity+self.rejected_quantity<=0:raise ValueError('Actual quantity must be positive')
        if self.rejected_quantity and not self.rejection_reason:raise ValueError('Rejection reason required')
        return self
class StaffStockReceipt(Strict):
    supplier_id:str
    supplier_document_reference:Annotated[str,StringConstraints(strip_whitespace=True,min_length=1,max_length=120)]
    location_id:str
    idempotency_key:Key
    lines:list[StaffStockLine]=Field(min_length=1,max_length=100)
    allocation_note:Annotated[str,StringConstraints(strip_whitespace=True,max_length=1000)]=''

@router.get('/staff-purchase-stock')
def staff_purchase_stock_list(db:Session=Depends(get_db),_=Depends(owner)):
    rows=fetch_staff('list')
    if not isinstance(rows,list):fail(503,'Staff purchase review list unavailable')
    # Owner-only: source purchase contents and posting state. No Reception endpoint.
    posted={r.operations_purchase_id:r for r in db.scalars(select(SP)).all()}
    return [{**{k:r.get(k) for k in ('id','submitted_by_name','item_description','actual_amount','paid','supplier_name','receipt_reference','payment_reference','reviewed_at','reviewed_by_owner_name','source_event_id')},'stock_status':'posted' if r['id'] in posted else 'awaiting_actual_stock_review'} for r in rows]

@router.post('/staff-purchase-stock/{purchase_id}/receipt',status_code=201)
def staff_stock_receipt(purchase_id:int,p:StaffStockReceipt,user=Depends(owner),db:Session=Depends(get_db)):
    src,amount=source_verified(purchase_id);source_hash=canonical({k:src.get(k) for k in ('id','status','paid','actual_amount','currency','reviewed_by_owner_id','submitted_by_id','receipt_reference','payment_reference','supplier_name','reviewed_at','source_event_id','item_description')});fp=canonical({'source':source_hash,'owner':user.id,'purchase':purchase_id,'payload':p.model_dump(mode='json')})
    if db.bind.dialect.name=='postgresql':db.execute(text('select pg_advisory_xact_lock(hashtext(:key))'),{'key':f'staff-purchase-stock:{purchase_id}'})
    old=db.scalar(select(SP).where(SP.idempotency_key==p.idempotency_key))
    if old:
        if old.operations_purchase_id!=purchase_id or old.request_fingerprint!=fp:fail(409,'Stock receipt key already used')
        return {'posting_id':old.id,'status':'posted'}
    if db.scalar(select(SP.id).where(SP.operations_purchase_id==purchase_id)):fail(409,'This staff purchase already has a reviewed stock receipt')
    supplier=db.get(Supplier,p.supplier_id)
    if not supplier or not supplier.is_active:fail(422,'Active actual supplier required')
    loc=db.get(Location,p.location_id)
    if not loc or not loc.is_active:fail(422,'Active destination required')
    if len({r.item_id for r in p.lines})!=len(p.lines):fail(422,'Duplicate item line')
    allocated=sum(((r.accepted_quantity+r.rejected_quantity)*r.unit_cost for r in p.lines),Decimal('0')).quantize(Decimal('.01'),rounding=ROUND_HALF_UP)
    if allocated>amount:fail(422,'Allocated physical items exceed the approved staff purchase total')
    if allocated!=amount and not p.allocation_note:fail(422,'Explain difference from actual purchase total (fees, non-stock items, etc.)')
    for r in p.lines:
        item=db.get(Item,r.item_id)
        if not item or not item.is_active or not item.track_stock:fail(422,'Active stock item required')
    entries=[{'item_id':r.item_id,'location_id':p.location_id,'quantity':r.accepted_quantity,'unit_cost':r.unit_cost,'reason':'owner reviewed staff purchase actual receipt'} for r in p.lines if r.accepted_quantity]
    claim_reference(db,supplier_id=p.supplier_id,kind='parcel',reference=p.supplier_document_reference,source_kind='staff_purchase',source_id=str(purchase_id))
    try:
        doc=post_document(db,kind='staff_purchase_receipt',actor_id=user.id,entries=entries,reference=f'operations-staff-purchase:{purchase_id}',idempotency_key=f'staff-purchase:{p.idempotency_key}',commit=False,allow_empty=True)
        row=SP(operations_purchase_id=purchase_id,source_event_id=src['source_event_id'],source_fingerprint=source_hash,source_paid=src['paid'],source_actual_amount=amount,supplier_id=p.supplier_id,supplier_document_reference=p.supplier_document_reference,location_id=p.location_id,owner_id=user.id,stock_document_id=doc.id,idempotency_key=p.idempotency_key,request_fingerprint=fp,allocation_note=p.allocation_note or None)
        db.add(row);db.flush()
        for line in p.lines:db.add(SL(posting_id=row.id,item_id=line.item_id,accepted_quantity=line.accepted_quantity,rejected_quantity=line.rejected_quantity,unit_cost=line.unit_cost,rejection_reason=line.rejection_reason or None))
        add_audit(db,actor_user_id=user.id,action='staff_purchase.actual_stock_reviewed',entity_type='staff_purchase_stock_posting',entity_id=row.id,details={'operations_purchase_id':purchase_id,'source_event_id':src['source_event_id'],'stock_document_id':doc.id})
        # Existing stock-document reference event is retained, not another liability.
        enqueue_event(db,destination_system='accounting',event_type='procurement.staff_purchase.stock_received',aggregate_type='staff_purchase_stock_posting',aggregate_id=row.id,idempotency_key=f'staff-purchase-stock:{row.id}',payload={'staff_purchase_stock_posting_id':row.id,'operations_purchase_id':purchase_id,'original_owner_review_event_id':src['source_event_id'],'source_paid':src['paid'],'source_amount':str(amount),'stock_document_id':doc.id,'supplier_id':p.supplier_id,'supplier_document_reference':p.supplier_document_reference,'currency':'PHP','reconciliation_status':'linked_stock_review_only','lines':[{'item_id':l.item_id,'accepted_quantity':str(l.accepted_quantity),'rejected_quantity':str(l.rejected_quantity),'unit_cost':str(l.unit_cost)} for l in p.lines]})
        db.commit();return {'posting_id':row.id,'status':'posted'}
    except InventoryError:db.rollback();fail(409,'Inventory check failed; no stock posted')
    except IntegrityError:db.rollback();fail(409,'Stock receipt changed; retry same key')

class Discrepancy(Strict):
    receipt_line_id:str
    action:Literal['replacement_requested','refund_requested','refund_reported','correct_accepted_down','correct_accepted_up']
    quantity:PositiveQty
    refund_amount:Money|None=None
    refund_reference:Annotated[str,StringConstraints(strip_whitespace=True,min_length=1,max_length=180)]|None=None
    evidence:Note
    note:Note
    idempotency_key:Key
    @model_validator(mode='after')
    def rule(self):
        if self.action=='refund_reported' and (not self.refund_amount or not self.refund_reference):raise ValueError('Actual refund report requires amount and original refund reference')
        if self.action!='refund_reported' and (self.refund_amount or self.refund_reference):raise ValueError('Do not record a refund unless verified actual evidence is available')
        return self

@router.get('/expected-deliveries/{delivery_id}/review-discrepancies')
def discrepancy_view(delivery_id:str,db:Session=Depends(get_db),_=Depends(owner)):
    if not db.get(D,delivery_id):fail(404,'Delivery not found')
    receipts=db.scalars(select(R).where(R.delivery_id==delivery_id)).all()
    lines=[{'receipt_line_id':line.id,'item_name':db.get(Item,db.get(L,line.delivery_line_id).item_id).name,'parcel_reference':r.parcel_reference,'accepted':str(line.accepted),'rejected':str(line.rejected),'unit_cost':str(line.unit_cost),'reason':line.rejection_reason} for r in receipts for line in db.scalars(select(RL).where(RL.receipt_id==r.id)).all()]
    reviews=[{'id':row.id,'receipt_line_id':row.receipt_line_id,'action':row.action,'quantity':str(row.quantity),'status':row.status,'refund_amount':str(row.refund_amount) if row.refund_amount is not None else None,'note':row.note} for row in db.scalars(select(DR).where(DR.delivery_id==delivery_id).order_by(DR.created_at)).all()]
    return {'lines':lines,'reviews':reviews}

@router.post('/expected-deliveries/{delivery_id}/review-discrepancies',status_code=201)
def review_discrepancy(delivery_id:str,p:Discrepancy,user=Depends(owner),db:Session=Depends(get_db)):
    d=db.scalar(select(D).where(D.id==delivery_id).with_for_update());line=db.get(RL,p.receipt_line_id)
    receipt=db.get(R,line.receipt_id) if line else None
    if not d or not line or not receipt or receipt.delivery_id!=d.id:fail(404,'Receipt line not found')
    fp=canonical({'delivery':d.id,'owner':user.id,'payload':p.model_dump(mode='json')})
    old=db.scalar(select(DR).where(DR.idempotency_key==p.idempotency_key))
    if old:
        if old.fingerprint!=fp:fail(409,'Review key already used')
        return {'review_id':old.id,'status':old.status}
    dl=db.get(L,line.delivery_line_id); rows=db.scalars(select(DR).where(DR.receipt_line_id==line.id)).all()
    sums={k:sum((r.quantity for r in rows if r.action==k),Decimal('0')) for k in ('replacement_requested','refund_requested','refund_reported','correct_accepted_down','correct_accepted_up')}
    net_accepted=line.accepted+sums['correct_accepted_up']-sums['correct_accepted_down'];net_rejected=line.rejected-sums['correct_accepted_up']+sums['correct_accepted_down']
    if p.action=='correct_accepted_down' and (p.quantity>net_accepted or p.quantity>dl.accepted_quantity):fail(409,'Correction exceeds originally accepted usable stock')
    if p.action=='correct_accepted_up' and (p.quantity>net_rejected or p.quantity>dl.quantity-dl.accepted_quantity-dl.refund_hold_quantity or sums['refund_reported']+sums['replacement_requested']+sums['refund_requested']>0):fail(409,'Correction exceeds unresolved rejected quantity or conflicts with open remedy')
    if p.action in ('replacement_requested','refund_requested') and p.quantity+sums['replacement_requested']+sums['refund_requested']+max(Decimal(0),sums['refund_reported']-sums['refund_requested'])>net_rejected:fail(409,'Remedy already requested/reported or exceeds discrepancy')
    if p.action=='refund_reported':
        if p.quantity+sums['refund_reported']>net_rejected-sums['replacement_requested'] or p.refund_amount>(p.quantity*line.unit_cost).quantize(Decimal('.01'),rounding=ROUND_HALF_UP):fail(409,'Refund exceeds unresolved rejected value')
        if any(r.refund_reference==p.refund_reference for r in db.scalars(select(DR).where(DR.delivery_id==d.id,DR.refund_reference.is_not(None))).all()):fail(409,'Refund reference already reported')
    try:
        stock_id=None
        if p.action in ('correct_accepted_down','correct_accepted_up'):
            direction=Decimal(-1) if p.action=='correct_accepted_down' else Decimal(1)
            doc=post_document(db,kind='issue' if direction<0 else 'receipt',actor_id=user.id,entries=[{'item_id':dl.item_id,'location_id':d.location_id,'quantity':direction*p.quantity,'unit_cost':line.unit_cost,'reason':'owner reviewed expected delivery correction'}],reference=f'expected-receipt-correction:{receipt.id}',idempotency_key=f'exp-correction:{p.idempotency_key}',commit=False)
            stock_id=doc.id;dl.accepted_quantity+=direction*p.quantity;d.revision+=1
        if p.action in ('refund_requested','refund_reported'):
            old_hold=max(sums['refund_requested'],sums['refund_reported'])
            new_hold=max(sums['refund_requested']+(p.quantity if p.action=='refund_requested' else 0),sums['refund_reported']+(p.quantity if p.action=='refund_reported' else 0))
            # Pending refund claims hold corresponding remaining receipt quantities; no implicit financial closure.
            if dl.refund_hold_quantity+new_hold-old_hold>dl.quantity-dl.accepted_quantity:fail(409,'Refund request would exceed currently outstanding quantity; review existing replacement receipt')
            dl.refund_hold_quantity+=new_hold-old_hold;d.revision+=1
        line_states=db.scalars(select(L).where(L.delivery_id==d.id)).all()
        d.status='complete' if all(l.accepted_quantity==l.quantity for l in line_states) else ('refund_review' if all(l.accepted_quantity+l.refund_hold_quantity>=l.quantity for l in line_states) else 'partial')
        status='stock_corrected' if stock_id else 'pending_accounting_refund_review' if p.action=='refund_reported' else 'remedy_requested'
        row=DR(receipt_line_id=line.id,delivery_id=d.id,action=p.action,quantity=p.quantity,refund_amount=p.refund_amount,refund_reference=p.refund_reference,evidence=p.evidence,note=p.note,status=status,owner_id=user.id,stock_document_id=stock_id,idempotency_key=p.idempotency_key,fingerprint=fp)
        db.add(row);db.flush();add_audit(db,actor_user_id=user.id,action='expected_delivery.discrepancy_reviewed',entity_type='expected_delivery_discrepancy_review',entity_id=row.id,details={'receipt_id':receipt.id,'action':p.action,'stock_document_id':stock_id})
        enqueue_event(db,destination_system='accounting',event_type='procurement.expected_delivery.discrepancy_reviewed',aggregate_type='expected_delivery_discrepancy_review',aggregate_id=row.id,idempotency_key=f'expected-discrepancy:{row.id}',payload={'delivery_id':d.id,'original_receipt_id':receipt.id,'original_receipt_line_id':line.id,'review_id':row.id,'action':p.action,'quantity':str(p.quantity),'stock_document_id':stock_id,'refund_amount':str(p.refund_amount) if p.refund_amount else None,'refund_reference':p.refund_reference,'evidence':p.evidence,'payment_mode':d.payment_mode,'original_payment_reference':d.payment_reference,'currency':d.currency,'reconciliation_status':status})
        db.commit();return {'review_id':row.id,'status':row.status}
    except InventoryError:db.rollback();fail(409,'Inventory cannot post correction; verify actual available stock')
    except IntegrityError:db.rollback();fail(409,'Review changed; retry same key')
