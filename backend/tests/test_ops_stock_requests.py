"""Synthetic counterpart contract; real SQLite/PostgreSQL Inventory transactions."""
from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal
from uuid import uuid4
import threading
import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient
from sqlalchemy import event
from app.api.routes import ops_stock_requests as bridge
from app.core.security import hash_password
from app.db.session import SessionLocal,engine
from app.main import app
from app.models import Category,Item,Location,UnitOfMeasure,StockBalance,StockDocument,StockMovement,User
from app.models.procurement import PurchaseRequisition
from app.models.classification import OperationalDimension
from app.models.operations import IntegrationEvent

@pytest.fixture
def scenario(client,monkeypatch):
    monkeypatch.setenv('OPERATIONS_STOCK_REQUEST_COMMAND_KEY','test-stock-request-command-'+'x'*32)
    active={101:{'operations_user_id':101,'display_name':'Named Cleaner','departments':['Housekeeping']},102:{'operations_user_id':102,'display_name':'Named Reception','departments':['Front Desk']}}
    def fetch(path):
        if path=='roster': return list(active.values())
        ident=int(path.split('/')[0]);actor=active.get(ident)
        if not actor:raise HTTPException(403,'Staff account no longer eligible')
        return actor
    monkeypatch.setattr(bridge,'ops_call',fetch)
    with SessionLocal() as db:
        db.add(User(email='buyer@example.com',full_name='Synthetic buyer',role='procurement_officer',password_hash=hash_password('password123')))
        cat=Category(name='Bridge supplies');unit=UnitOfMeasure(code='BR-PC',name='Piece',precision=0);h=Location(code='BR-HK',name='Housekeeping store');f=Location(code='BR-FD',name='Front store');db.add_all([cat,unit,h,f]);db.flush()
        hk_dept=OperationalDimension(dimension_type='department',code='housekeeping',name='Housekeeping');db.add(hk_dept);db.flush()
        soap=Item(department_id=hk_dept.id,sku='BR-SOAP',name='Soap',category_id=cat.id,base_unit_id=unit.id,default_location_id=h.id,standard_cost=25);pen=Item(sku='BR-PEN',name='Pen',category_id=cat.id,base_unit_id=unit.id,default_location_id=f.id,standard_cost=12);db.add_all([soap,pen]);db.flush();db.add_all([StockBalance(item_id=soap.id,location_id=h.id,quantity=4,average_cost=25),StockBalance(item_id=pen.id,location_id=f.id,quantity=8,average_cost=12)]);ids=(h.id,f.id,soap.id,pen.id);db.commit()
    def login(email):
        r=client.post('/api/v1/auth/login',json={'email':email,'password':'password123'});assert r.status_code==200,r.text;return {'Authorization':'Bearer '+r.json()['access_token']}
    owner=login('owner@example.com');buyer=login('buyer@example.com');client.cookies.clear()
    return active,ids,owner,buyer,{'X-Integration-Token':'test-stock-request-command-'+'x'*32}

def test_ops_request_contract(client,scenario):
    active,(hk,front,soap,pen),owner,buyer,key=scenario;root='/api/v1';go=root+'/operations-stock-request-grants';path=root+'/integrations/stock-requests';
    def send(t,b,h,s):
        r=client.post(path+'/'+t,json=b,headers=h);assert r.status_code==s,r.text;return r.json()
    def grant(p,h,s):
        r=client.put(go,json=p,headers=h);assert r.status_code==s,r.text;return r.json()
    assert send('catalog',{'operations_user_id':101},key,200)['locations']==[]
    send('catalog',{'operations_user_id':101},{'X-Integration-Token':'wrong'},401)
    p={'operations_user_id':101,'location_id':hk,'department_name':'Housekeeping','enabled':True,'expected_revision':0};grant(p,buyer,403);grant({**p,'department_name':'Front Desk'},owner,403);g=grant(p,owner,200);assert g['revision']==1
    grant({**p,'operations_user_id':102,'location_id':front,'department_name':'Front Desk'},owner,200)
    cat=send('catalog',{'operations_user_id':101},key,200);assert cat['locations']==[{'id':hk,'name':'Housekeeping store','grant_revision':1}];assert cat['items']==[{'id':soap,'name':'Soap','unit':'BR-PC','precision':0}]
    send('catalog',{'operations_user_id':101,'location_id':front},key,403)
    req={'operations_user_id':101,'location_id':hk,'item_id':soap,'quantity':'3','note':'running low','grant_revision':1,'client_reference':str(uuid4())}
    for b,s in [({**req,'location_id':front},403),({**req,'item_id':pen},422),({**req,'quantity':'2.5'},422),({**req,'cost':'10'},422),({**req,'grant_revision':2},409)]:send('submit',b,key,s)
    first=send('submit',req,key,201);assert 'cost' not in str(first).lower();assert send('submit',req,key,201)==first;send('submit',{**req,'quantity':'4'},key,409)
    second=send('submit',{**req,'operations_user_id':102,'location_id':front,'item_id':pen,'client_reference':req['client_reference']},key,201);assert first['id']!=second['id'];assert send('history',{'operations_user_id':101},key,200)==[first]
    rows=client.get(root+'/procurement/requisitions/workspace',headers=owner);assert rows.status_code==200,rows.text;assert len(rows.json())==2;assert {r['operations_requester_name'] for r in rows.json()}=={'Named Cleaner','Named Reception'};assert all(r['requested_by_user_id'] is None for r in rows.json())
    assert client.post(root+'/requisitions/'+first['id']+'/approve',headers=buyer).status_code==403
    with SessionLocal() as db:
        assert db.query(User).count()==2 and db.query(PurchaseRequisition).count()==2
        assert db.query(StockDocument).count()==db.query(StockMovement).count()==db.query(IntegrationEvent).count()==0
        assert sorted(x.quantity for x in db.query(StockBalance))==[Decimal(4),Decimal(8)]
    assert client.post(root+'/requisitions/'+first['id']+'/approve',headers=owner).status_code==200
    assert send('history',{'operations_user_id':101},key,200)[0]['status']=='approved'
    grant({**p,'enabled':False,'expected_revision':1},owner,200);send('submit',req,key,403);assert send('history',{'operations_user_id':101},key,200)==[]
    active.pop(102);send('history',{'operations_user_id':102},key,403)
    with SessionLocal() as db:assert db.query(StockDocument).count()==0 and sorted(x.quantity for x in db.query(StockBalance))==[Decimal(4),Decimal(8)]

@pytest.mark.skipif(engine.dialect.name!='postgresql',reason='Hosted PostgreSQL verifies row locking and simultaneous retry')
def test_ops_stock_request_concurrent_same_key(client,scenario):
    _,(hk,_,soap,_),owner,_,key=scenario;root='/api/v1';r=client.put(root+'/operations-stock-request-grants',headers=owner,json={'operations_user_id':101,'location_id':hk,'department_name':'Housekeeping','enabled':True,'expected_revision':0});assert r.status_code==200,r.text
    payload={'operations_user_id':101,'location_id':hk,'item_id':soap,'quantity':'3','note':'low','grant_revision':1,'client_reference':str(uuid4())};barrier=threading.Barrier(2)
    def limit(session,transaction,connection):connection.exec_driver_sql("SET LOCAL lock_timeout = '8s'");connection.exec_driver_sql("SET LOCAL statement_timeout = '12s'")
    event.listen(SessionLocal,'after_begin',limit)
    def dispatch():
        with TestClient(app) as c:
            barrier.wait(timeout=10);return c.post(root+'/integrations/stock-requests/submit',json=payload,headers=key)
    pool=ThreadPoolExecutor(max_workers=2)
    try:
        a=pool.submit(dispatch);b=pool.submit(dispatch);x=a.result(timeout=25);y=b.result(timeout=25);assert x.status_code==y.status_code==201,(x.text,y.text);assert x.json()==y.json()
    finally:pool.shutdown(wait=False,cancel_futures=True);event.remove(SessionLocal,'after_begin',limit)
    with SessionLocal() as db:assert db.query(PurchaseRequisition).count()==1 and db.query(StockDocument).count()==db.query(IntegrationEvent).count()==0
