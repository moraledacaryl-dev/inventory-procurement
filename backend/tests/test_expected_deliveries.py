"""Expected-delivery privacy, accepted stock, idempotence and prepaid/COD evidence."""
from decimal import Decimal
from sqlalchemy import select
from app.db.session import SessionLocal
from app.models import User,Category,UnitOfMeasure,Location,Item,Supplier,StockBalance
from app.models.operations import IntegrationEvent
from app.models.expected_delivery import ExpectedDeliveryReceipt
from app.core.security import hash_password
from app.api.routes import expected_delivery as ed
from app.services.integration_worker import accounting_envelope


def test_expected_delivery_prepaid_and_cod(client,monkeypatch):
    monkeypatch.setenv('OPERATIONS_DELIVERY_COMMAND_KEY','A'*32)
    with SessionLocal() as db:
        n=User(email='non@example.com',full_name='Synthetic receiver',password_hash=hash_password('password123'),role='receiver')
        cat=Category(name='Synthetic delivery test');unit=UnitOfMeasure(code='PC-SYN',name='Synthetic Piece');loc=Location(code='HK-SYN',name='Synthetic Housekeeping');other=Location(code='KIT-SYN',name='Synthetic Kitchen');sup=Supplier(code='SUP-SYN',name='Synthetic supplier')
        db.add_all([n,cat,unit,loc,other,sup]);db.flush();item=Item(sku='SOAP-SYN',name='Soap',category_id=cat.id,base_unit_id=unit.id);db.add(item);db.flush();ids=(loc.id,other.id,sup.id,item.id);db.commit()
    loc,other,supplier,item=ids
    active={4:{'operations_user_id':4,'display_name':'Receiver Four','grant_revision':1},5:{'operations_user_id':5,'display_name':'Receiver Five','grant_revision':1}}
    def fetch(path):
        if path=='roster':return list(active.values())
        i=int(path.split('/')[0]);
        if i not in active:ed.fail(403,'Not authorized')
        return active[i]
    monkeypatch.setattr(ed,'ops_fetch',fetch)
    c=client;base='/api/v1'; service={'X-Integration-Token':'A'*32}
    def login(email):
        r=c.post(base+'/auth/login',json={'email':email,'password':'password123'});assert r.status_code==200,r.text;return {'Authorization':'Bearer '+r.json()['access_token']}
    a=login('owner@example.com');n=login('non@example.com');c.cookies.clear()
    def post(path,data,headers,status):
        r=c.post(base+path,json=data,headers=headers);assert r.status_code==status,(path,r.status_code,r.text);return r.json()
    p={'supplier_id':supplier,'location_id':loc,'receiver_id':4,'order_reference':'SYNTHETIC PRIVATE ORDER','payment_reference':'PRIVATE PAY REF','payment_evidence':'PRIVATE PAYMENT EVIDENCE','lines':[{'item_id':item,'quantity':'10','unit_cost':'25'}]}
    post('/expected-deliveries',p,n,403);d=post('/expected-deliveries',p,a,201);post('/expected-deliveries',p,a,409)
    path='/integrations/expected-deliveries/list';post(path,{'receiver_id':4},{},401);assert post(path,{'receiver_id':5},service,200)==[]
    visible=post(path,{'receiver_id':4},service,200)[0];assert set(visible)=={'id','revision','destination','status','lines'};assert set(visible['lines'][0])=={'id','item_name','unit','expected_quantity','remaining_quantity'};assert 'PRIVATE' not in str(visible)
    rp=f'/integrations/expected-deliveries/{d["id"]}/receipt';r={'receiver_id':4,'revision':1,'parcel_reference':'parcel-01','idempotency_key':'receipt-01','lines':[{'line_id':visible['lines'][0]['id'],'accepted':'8','rejected':'2','rejection_reason':'Damaged'}]}
    post(rp,{**r,'receiver_id':5},service,404);post(rp,{**r,'revision':2},service,409);post(rp,{**r,'unit_cost':'1'},service,422)
    first=post(rp,r,service,201);assert post(rp,r,service,201)==first
    post(rp,{**r,'parcel_reference':'changed'},service,409)
    post(rp,{**r,'idempotency_key':'different','revision':2},service,409)
    assert post(path,{'receiver_id':4},service,200)[0]['lines'][0]['remaining_quantity']=='2.0000'
    with SessionLocal() as db:
        b=db.scalar(select(StockBalance).where(StockBalance.item_id==item,StockBalance.location_id==loc));assert b.quantity==Decimal(8) and b.average_cost==Decimal(25)
        assert db.scalar(select(StockBalance).where(StockBalance.item_id==item,StockBalance.location_id==other)) is None
        events=db.scalars(select(IntegrationEvent).where(IntegrationEvent.event_type=='procurement.expected_delivery.prepaid_received')).all();assert len(events)==1
        envelope=accounting_envelope(events[0]);assert envelope['financial_effect']=='reference_only' and envelope['amount']==0 and Decimal(envelope['proposed_links']['accepted_value'])==200
        assert len(db.scalars(select(ExpectedDeliveryReceipt)).all())==1
        print('PASS: accepted 8 x 25 = 200 value; no duplicate; prepaid reference-only, no payable/payment; correct location; staff allowlist')
    active[4]['grant_revision']=2
    assert post(path,{'receiver_id':4},service,200)==[];post(rp,r,service,404)
    print('PASS grant revision revokes assignment and replay')
    active[4]['grant_revision']=1
    cod={**p,'order_reference':'COD-ORDER','payment_mode':'cod','payment_reference':None,'payment_evidence':None,'cod_amount_due':'250'}
    cd=post('/expected-deliveries',cod,a,201)
    cl=next(x for x in post(path,{'receiver_id':4},service,200) if x['id']==cd['id']);assert cl['cod_amount_due']=='250.0000' and 'payment_reference' not in cl and 'unit_cost' not in str(cl)
    cr=f'/integrations/expected-deliveries/{cd["id"]}/cod-payment';cpr={'receiver_id':4,'revision':1,'idempotency_key':'cod-report-1','actual_amount':'250','evidence':'COD private receipt evidence','payment_reference':'SYNTHETIC-COD-PAY-REF'}
    post(cr,{**cpr,'actual_amount':'251'},service,422);post(cr,{**cpr,'actual_amount':'200'},service,422);post(cr,{**cpr,'receiver_id':5},service,404)
    cp=post(cr,cpr,service,201);assert post(cr,cpr,service,201)==cp;post(cr,{**cpr,'evidence':'changed'},service,409)
    post(f'/integrations/expected-deliveries/{d["id"]}/cod-payment',{**cpr,'revision':2,'idempotency_key':'wrong-mode'},service,409)
    with SessionLocal() as db:
        ev=db.scalars(select(IntegrationEvent).where(IntegrationEvent.event_type=='procurement.expected_delivery.cod_payment_reported')).all();assert len(ev)==1 and accounting_envelope(ev[0])['financial_effect']=='reference_only' and accounting_envelope(ev[0])['amount']==0
    print('PASS COD authorized amount only; checks unauthorized/overpayment/discrepancy; exactly one private review report; no automatic payment')
    # COD receipt after independently recorded actual payment: revision increments, stock accepted only.
    current=next(x for x in post(path,{'receiver_id':4},service,200) if x['id']==cd['id']);cod_receipt={'receiver_id':4,'revision':current['revision'],'parcel_reference':'cod-parcel-1','idempotency_key':'cod-receipt-1','lines':[{'line_id':current['lines'][0]['id'],'accepted':'8','rejected':'2','rejection_reason':'Damaged'}]};post(f'/integrations/expected-deliveries/{cd["id"]}/receipt',cod_receipt,service,201)
    preview=c.get(base+'/integrations/accounting/workspace',headers=a);assert preview.status_code==200,preview.text
    rows=[x for x in preview.json()['events'] if x['event_type'].startswith('procurement.expected_delivery.')]
    assert len(rows)==3
    assert all(x['financial_evidence_valid'] and x['mapped'] and x['financial_effect']=='reference_only' and x['amount']==0 and not x['ledger_posting_confirmed'] and x['journal_lines']==[] for x in rows),rows
    assert c.get(base+'/integrations/accounting/workspace',headers=n).status_code==403

    # A re-grant to the same person must not revive old receipt or COD keys.
    active[4]['grant_revision']=3
    renewed=post('/expected-deliveries',{**cod,'order_reference':'COD-RENEWED'},a,201)
    delivery=next(x for x in post(path,{'receiver_id':4},service,200) if x['id']==renewed['id'])
    endpoint=f"/integrations/expected-deliveries/{renewed['id']}"
    report={**cpr,'idempotency_key':'renew-report','payment_reference':'renew-ref'}
    report_result=post(endpoint+'/cod-payment',report,service,201)
    partial={**r,'revision':2,'parcel_reference':'renew-partial','idempotency_key':'renew-receipt',
             'lines':[{'line_id':delivery['lines'][0]['id'],'accepted':'1','rejected':'0'}]}
    receipt_result=post(endpoint+'/receipt',partial,service,201)
    assert post(endpoint+'/receipt',partial,service,201)==receipt_result
    assert post(endpoint+'/cod-payment',report,service,201)==report_result
    active[4]['grant_revision']=4
    post(f"/expected-deliveries/{renewed['id']}/assign",{'receiver_id':4,'revision':3},a,200)
    post(endpoint+'/receipt',partial,service,409)
    post(endpoint+'/cod-payment',report,service,409)
    updated=next(x for x in post(path,{'receiver_id':4},service,200) if x['id']==renewed['id'])
    assert Decimal(updated['lines'][0]['remaining_quantity'])==9
    assert updated['cod_payment_reported'] is True
