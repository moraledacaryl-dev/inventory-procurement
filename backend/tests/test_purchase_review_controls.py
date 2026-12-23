from decimal import Decimal
from sqlalchemy import select
from app.db.session import SessionLocal
from app.core.security import hash_password
from app.models import User,Category,UnitOfMeasure,Location,Item,Supplier,StockBalance,StockDocument
from app.models.expected_delivery import StaffPurchaseStockPosting, ExpectedDeliveryReceipt, ExpectedDeliveryReceiptLine, ExpectedDeliveryDiscrepancyReview
from app.models.operations import IntegrationEvent,DocumentSequence
from app.api.routes import expected_delivery as ed,purchase_review_controls as pr
from app.services.integration_worker import accounting_envelope

BASE='/api/v1'

def test_cross_purchase_dedup_and_review(client,monkeypatch):
    monkeypatch.setenv('OPERATIONS_DELIVERY_COMMAND_KEY','A'*32)
    monkeypatch.setattr(ed,'ops_fetch',lambda path:{'operations_user_id':7,'display_name':'Synthetic reception','grant_revision':1})
    with SessionLocal() as db:
        counter=User(email='buyer@example.com',full_name='Buyer',role='procurement_officer',password_hash=hash_password('password123')); receiver=User(email='receiver@example.com',full_name='Receiver',role='receiver',password_hash=hash_password('password123'));c=Category(name='Synthetic CSS');u=UnitOfMeasure(name='Synthetic piece',code='SYN-PC');l=Location(name='HK',code='SYN-HK');s=Supplier(name='Synthetic vendor',code='SYN-VENDOR');db.add_all([counter,receiver,c,u,l,s]);db.flush();i=Item(sku='SYN-ITEM',name='Soap',category_id=c.id,base_unit_id=u.id);db.add(i);db.flush();loc,supplier,item=l.id,s.id,i.id;db.commit()
    def login(email):
        r=client.post(BASE+'/auth/login',json={'email':email,'password':'password123'});assert r.status_code==200,r.text;return {'Authorization':'Bearer '+r.json()['access_token']}
    owner=login('owner@example.com');buyer=login('buyer@example.com');receiver=login('receiver@example.com');client.cookies.clear();service={'X-Integration-Token':'A'*32}
    def post(path,data,headers,status):
        r=client.post(BASE+path,json=data,headers=headers);assert r.status_code==status,(path,r.status_code,r.text);return r.json()
    def order(ref):return {'supplier_id':supplier,'location_id':loc,'receiver_id':7,'order_reference':ref,'payment_reference':'P1','payment_evidence':'private original','lines':[{'item_id':item,'quantity':'10','unit_cost':'25'}]}
    def po(ref):return {'supplier_id':supplier,'delivery_location_id':loc,'external_order_reference':ref,'lines':[{'item_id':item,'ordered_quantity':'10','unit_price':'25'}]}
    p=post('/purchase-orders',po('Order-001'),buyer,201)
    post('/expected-deliveries',order(' order-001 '),owner,409)
    d=post('/expected-deliveries',order('Order-002'),owner,201)
    post('/purchase-orders',po('ORDER-002'),buyer,409)
    no_ref=post('/purchase-orders',{**po(None),'external_order_reference':None},buyer,201)
    post(f'/purchase-orders/{no_ref["id"]}/external-order-reference',{'reference':'ORDER-002'},owner,409)
    post(f'/purchase-orders/{no_ref["id"]}/external-order-reference',{'reference':'ORDER-003'},buyer,403)
    post(f'/purchase-orders/{no_ref["id"]}/external-order-reference',{'reference':'ORDER-003'},owner,200)
    post('/expected-deliveries',order('order-003'),owner,409)
    p=post(f'/purchase-orders/{p["id"]}/approve',None,owner,200)
    # Expected first then ordinary duplicate physical parcel falls closed even across separate orders.
    url=f'/integrations/expected-deliveries/{d["id"]}/receipt';line=d['lines'][0]['id'];r={'receiver_id':7,'revision':1,'parcel_reference':'Parcel-A','idempotency_key':'a','lines':[{'line_id':line,'accepted':'8','rejected':'2','rejection_reason':'damaged'}]}
    rec=post(url,r,service,201)
    ordinary={'delivery_reference':'parcel-a','idempotency_key':'ordinary-a','lines':[{'purchase_order_line_id':p['lines'][0]['id'],'received_quantity':'10','accepted_quantity':'10','rejected_quantity':'0'}]}
    post(f'/receiving/purchase-orders/{p["id"]}',ordinary,receiver,409)
    # Rejected receipt's idempotent retry should still return original.
    assert post(url,r,service,201)==rec
    with SessionLocal() as db:
        rr=db.get(ExpectedDeliveryReceipt,rec['receipt_id']);rl=db.scalar(select(ExpectedDeliveryReceiptLine).where(ExpectedDeliveryReceiptLine.receipt_id==rr.id));rlid=rl.id
    review=f'/expected-deliveries/{d["id"]}/review-discrepancies'
    refund={'receipt_line_id':rlid,'action':'refund_requested','quantity':'1','evidence':'provider claim','note':'actual rejection','idempotency_key':'refund-1'}
    post(review,refund,receiver,403);rv=post(review,refund,owner,201);assert post(review,refund,owner,201)==rv
    post(review,{**refund,'idempotency_key':'refund-over','quantity':'2'},owner,409)
    rpt={**refund,'action':'refund_reported','refund_amount':'25.00','refund_reference':'credit-actual','idempotency_key':'refund-actual'}
    post(review,rpt,owner,201);post(review,{**rpt,'idempotency_key':'refund-dup'},owner,409)
    # Hold one refunded unit; the other unrefunded expected unit remains receivable.
    current=post('/integrations/expected-deliveries/list',{'receiver_id':7},service,200)[0];assert Decimal(current['lines'][0]['remaining_quantity'])==1
    post(url,{**r,'revision':current['revision'],'parcel_reference':'Parcel-B','idempotency_key':'b','lines':[{'line_id':line,'accepted':'2','rejected':'0'}]},service,409)
    # Correction down is a real stock issue, never a refund/payment.
    correction={**refund,'action':'correct_accepted_down','quantity':'1','idempotency_key':'correction-1','note':'verified actual accepted quantity over-recorded'}
    cor=post(review,correction,owner,201);assert post(review,correction,owner,201)==cor
    with SessionLocal() as db:
        b=db.scalar(select(StockBalance).where(StockBalance.item_id==item,StockBalance.location_id==loc));assert b.quantity==7
        ev=db.scalars(select(IntegrationEvent).where(IntegrationEvent.event_type=='procurement.expected_delivery.discrepancy_reviewed')).all();assert len(ev)==3;assert all(accounting_envelope(x)['financial_effect']=='reference_only' for x in ev)

    # Exact owner-approved staff source (server verified, no submitted client pricing authority).
    def src(id,paid=True):return {'id':id,'status':'approved_for_followup','paid':paid,'actual_amount':'75.00','currency':'PHP','reviewed_by_owner_id':1,'reviewed_by_owner_name':'Synthetic owner','submitted_by_id':20,'submitted_by_name':'Staff','receipt_reference':'staff evidence','payment_reference':'staff payment' if paid else None,'supplier_name':'Vendor','reviewed_at':'2026-12-01T00:00:00Z','source_event_id':f'staff-supply-purchase:{id}:owner-approved','item_description':'Actual stock'}
    monkeypatch.setattr(pr,'fetch_staff',lambda path:src(int(path.split('/')[0]),paid=int(path.split('/')[0])==14))
    stock={'supplier_id':supplier,'supplier_document_reference':'staff-doc-1','location_id':loc,'idempotency_key':'staff-r1','lines':[{'item_id':item,'accepted_quantity':'2','rejected_quantity':'1','unit_cost':'25','rejection_reason':'broken'}]}
    sp='/staff-purchase-stock/14/receipt'
    post(sp,stock,receiver,403);post(sp,{**stock,'lines':[dict(stock['lines'][0],unit_cost='30')]},owner,422)
    good=post(sp,stock,owner,201);assert post(sp,stock,owner,201)==good
    post(sp,{**stock,'idempotency_key':'staff-r2'},owner,409)
    post('/staff-purchase-stock/15/receipt',{**stock,'idempotency_key':'staff-unpaid'},owner,409)
    post('/staff-purchase-stock/15/receipt',{**stock,'idempotency_key':'staff-unpaid','supplier_document_reference':'staff-doc-2'},owner,201)
    with SessionLocal() as db:
        st=db.scalars(select(StaffPurchaseStockPosting).order_by(StaffPurchaseStockPosting.operations_purchase_id)).all();assert [x.source_paid for x in st]==[True,False]
        b=db.scalar(select(StockBalance).where(StockBalance.item_id==item,StockBalance.location_id==loc));assert b.quantity==11
        ev=db.scalars(select(IntegrationEvent).where(IntegrationEvent.event_type=='procurement.staff_purchase.stock_received')).all();assert len(ev)==2;assert all(accounting_envelope(e)['financial_effect']=='reference_only' for e in ev)
        series=db.scalars(select(DocumentSequence.prefix)).all();assert 'EXP-DEL-RCPT' in series and 'STAFF-PUR-RCPT' in series and all(len(x)<=20 for x in series)
        assert all(db.get(StockDocument,x.stock_document_id).document_number.startswith('STAFF-PUR-RCPT-') for x in st)
        import os,json
        if os.getenv('EXPORT_SYNTHETIC_PURCHASE_REVIEW_FIXTURE'):
            payloads=db.scalars(select(IntegrationEvent).where(IntegrationEvent.event_type.in_(['procurement.staff_purchase.stock_received','procurement.expected_delivery.discrepancy_reviewed','procurement.expected_delivery.prepaid_received']))).all()
            with open(os.environ['EXPORT_SYNTHETIC_PURCHASE_REVIEW_FIXTURE'],'w') as f:json.dump([accounting_envelope(e) for e in payloads],f,indent=2)
    # Prepaid evidence may be genuinely unavailable while parcel arrives.
    pending={**order('Prepaid-pending-proof'),'payment_evidence_pending':True,'payment_reference':None,'payment_evidence':None,'lines':[{'item_id':item,'quantity':'1','unit_cost':'25'}]}
    pd=post('/expected-deliveries',pending,owner,201);assert pd['payment_evidence_pending'] is True
    result=post(f'/integrations/expected-deliveries/{pd["id"]}/receipt',{'receiver_id':7,'revision':1,'parcel_reference':'pending-proof-parcel','idempotency_key':'pending-proof-receipt','lines':[{'line_id':pd['lines'][0]['id'],'accepted':'1','rejected':'0'}]},service,201)
    with SessionLocal() as db:
        assert db.scalar(select(IntegrationEvent.id).where(IntegrationEvent.event_type=='procurement.expected_delivery.prepaid_received',IntegrationEvent.aggregate_id==result['receipt_id'])) is None
        assert db.scalar(select(StockBalance.quantity).where(StockBalance.item_id==item,StockBalance.location_id==loc))==12
    proof_url=f'/expected-deliveries/{pd["id"]}/payment-evidence';proof={'payment_reference':'REAL-PROOF-REFERENCE','payment_evidence':'verified record link'}
    post(proof_url,proof,receiver,403);ready=post(proof_url,proof,owner,200);assert ready['payment_evidence_pending'] is False
    post(proof_url,proof,owner,200);post(proof_url,{**proof,'payment_reference':'changed-proof'},owner,409)
    with SessionLocal() as db:
        events=db.scalars(select(IntegrationEvent).where(IntegrationEvent.event_type=='procurement.expected_delivery.prepaid_received',IntegrationEvent.aggregate_id==result['receipt_id'])).all();assert len(events)==1;assert accounting_envelope(events[0])['financial_effect']=='reference_only';assert events[0].payload['payment_reference']=='REAL-PROOF-REFERENCE'
        assert db.scalar(select(StockBalance.quantity).where(StockBalance.item_id==item,StockBalance.location_id==loc))==12
