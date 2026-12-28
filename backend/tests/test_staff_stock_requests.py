from decimal import Decimal
from uuid import uuid4
from app.core.security import hash_password
from app.db.session import SessionLocal
from app.models import User, Category, UnitOfMeasure, Location, Item, StockDocument, StockBalance
from app.models.operations import IntegrationEvent
from app.models.pass6 import OperationalAccessScope
from app.models.classification import OperationalDimension
from app.models.procurement import PurchaseRequisition

def test_named_staff_price_free_stock_request(client):
    with SessionLocal() as db:
        hk=Location(code='HK-TEST',name='Housekeeping'); kitchen=Location(code='K-TEST',name='Kitchen')
        cat=Category(name='Synthetic room supplies'); unit=UnitOfMeasure(code='PCX',name='Piece',precision=0)
        cleaner=User(email='cleaner@example.com',full_name='Named Housekeeper',role='counter',password_hash=hash_password('password123'))
        another=User(email='counter@example.com',full_name='Other counter',role='counter',password_hash=hash_password('password123'))
        receiver=User(email='receiver@example.com',full_name='Named Receiver',role='receiver',password_hash=hash_password('password123'))
        viewer=User(email='viewer@example.com',full_name='Viewer',role='viewer',password_hash=hash_password('password123'))
        db.add_all([hk,kitchen,cat,unit,cleaner,another,receiver,viewer]);db.flush()
        hk_dept=OperationalDimension(dimension_type='department',code='housekeeping',name='Housekeeping'); k_dept=OperationalDimension(dimension_type='outlet',code='kitchen',name='Kitchen');db.add_all([hk_dept,k_dept]);db.flush()
        soap=Item(department_id=hk_dept.id,sku='SOAPX',name='Guest soap',category_id=cat.id,base_unit_id=unit.id,default_location_id=hk.id,standard_cost=20)
        food=Item(department_id=k_dept.id,sku='FOODX',name='Flour',category_id=cat.id,base_unit_id=unit.id,default_location_id=kitchen.id,standard_cost=10)
        db.add_all([soap,food]);db.flush()
        db.add(StockBalance(item_id=soap.id,location_id=hk.id,quantity=2,average_cost=20))
        scope=OperationalAccessScope(user_id=cleaner.id,location_id=hk.id,department_id=hk_dept.id,approval_limit=0)
        db.add_all([scope,OperationalAccessScope(user_id=receiver.id,location_id=kitchen.id,department_id=k_dept.id,approval_limit=0),OperationalAccessScope(user_id=another.id,location_id=hk.id,approval_limit=0)]);db.commit()
        loc,other,item,foreign,scope_id=hk.id,kitchen.id,soap.id,food.id,scope.id
    def auth(email):
        r=client.post('/api/v1/auth/login',json={'email':email,'password':'password123'});assert r.status_code==200,r.text
        client.cookies.clear();return {'Authorization':'Bearer '+r.json()['access_token']}
    owner=auth('owner@example.com');cleaner=auth('cleaner@example.com');other_user=auth('counter@example.com');receiver=auth('receiver@example.com');viewer=auth('viewer@example.com')
    base='/api/v1/staff-stock-requests'; cat=client.get(base+'/catalog',headers=cleaner).json()
    assert set(cat['locations'][0])=={'id','name'} and cat['location_id']==loc
    assert cat['items']==[{'id':item,'name':'Guest soap','unit':'PCX','precision':0}],cat
    assert client.get(base+'/catalog?location_id='+other,headers=cleaner).status_code==403
    assert client.get(base+'/catalog',headers=other_user).json()['locations']==[]
    assert client.get(base+'/catalog',headers=viewer).status_code==403
    payload={'location_id':loc,'item_id':item,'quantity':'3','note':'Running low','client_reference':str(uuid4())}
    for p,h,code in [({**payload,'location_id':other},cleaner,403),(payload,other_user,403),({**payload,'item_id':foreign},cleaner,422),({**payload,'quantity':'2.5'},cleaner,422),({**payload,'estimated_unit_cost':'0.01'},cleaner,422),(payload,receiver,403)]:
        r=client.post(base,headers=h,json=p);assert r.status_code==code,r.text
    # A stale tab belonging to a different signed-in user must neither submit
    # nor read the new session's scoped catalogue/history.
    stale={**cleaner,'X-Inventory-Request-Actor':'other-actor'}
    assert client.get(base+'/catalog',headers=stale).status_code==409
    assert client.get(base,headers=stale).status_code==409
    assert client.post(base,headers=stale,json=payload).status_code==409
    with SessionLocal() as db:
        assert db.query(PurchaseRequisition).count()==0
    with SessionLocal() as db:
        actor_id=db.query(User).filter(User.email=='cleaner@example.com').one().id
    bound={**cleaner,'X-Inventory-Request-Actor':str(actor_id)}
    assert client.get(base+'/catalog',headers=bound).json()==cat
    assert client.get(base,headers=bound).json()==[]
    first=client.post(base,headers=bound,json=payload);assert first.status_code==201,first.text
    row=first.json();assert row['status']=='submitted' and row['location_name']=='Housekeeping';assert 'cost' not in str(row).lower()
    retry=client.post(base,headers=bound,json=payload);assert retry.status_code==201 and retry.json()==row,retry.text
    assert client.post(base,headers=cleaner,json={**payload,'quantity':'4'}).status_code==409
    assert client.get(base,headers=cleaner).json()==[row]
    assert client.get(base,headers=receiver).json()==[]
    assert client.get('/api/v1/requisitions',headers=cleaner).status_code==403
    assert client.post('/api/v1/requisitions/'+row['id']+'/approve',headers=cleaner).status_code==403
    reviews=client.get('/api/v1/procurement/requisitions/workspace',headers=owner);assert reviews.status_code==200,reviews.text
    assert any(r['id']==row['id'] for r in reviews.json()),reviews.text
    with SessionLocal() as db:
        assert db.query(PurchaseRequisition).count()==1
        assert db.query(PurchaseRequisition).one().lines[0].estimated_unit_cost==Decimal('20')
        assert db.query(StockDocument).count()==0
        assert db.query(IntegrationEvent).count()==0
        assert db.query(StockBalance).one().quantity==Decimal('2')
    approved=client.post('/api/v1/requisitions/'+row['id']+'/approve',headers=owner);assert approved.status_code==200,approved.text
    assert client.get(base,headers=cleaner).json()[0]['status']=='approved'
    with SessionLocal() as db:
        assert db.query(StockBalance).one().quantity==Decimal('2')
        db.get(OperationalAccessScope,scope_id).is_active=False;db.commit()
    assert client.get(base,headers=cleaner).json()==[]
    assert client.post(base,headers=cleaner,json=payload).status_code==403
