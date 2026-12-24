from decimal import Decimal
from uuid import uuid4, uuid5, NAMESPACE_URL

from app.core.security import hash_password
from app.db.session import SessionLocal
from app.models import Category, Item, Location, StockBalance, StockDocument, StockMovement, UnitOfMeasure, User
from app.models.classification import OperationalDimension
from app.models.ops_stock_request import OperationsStockRequestGrant
from app.models.pass6 import OperationalAccessScope
from app.models.procurement import PurchaseRequisition, PurchaseRequisitionLine
from app.models.operations import IntegrationEvent
from app.api.routes import ops_stock_requests as bridge


def test_shared_store_department_privacy(client, monkeypatch):
    old_reference = str(uuid4())
    old_id = str(uuid5(NAMESPACE_URL,f'hidden-oasis/operations-stock-request/101/{old_reference}'))
    key = 'request-command-test-' + 'x'*32
    monkeypatch.setenv('OPERATIONS_STOCK_REQUEST_COMMAND_KEY', key)
    roster={101:{'operations_user_id':101,'display_name':'Reception 1','departments':['Front Desk']},102:{'operations_user_id':102,'display_name':'Reception 2','departments':['Front Desk','Housekeeping']},103:{'operations_user_id':103,'display_name':'Housekeeper','departments':['Housekeeping']}}
    monkeypatch.setattr(bridge,'ops_call',lambda path:list(roster.values()) if path=='roster' else roster[int(path.split('/')[0])])
    with SessionLocal() as db:
        store=Location(code='SHARED',name='Shared synthetic store');elsewhere=Location(code='OTHER',name='Separate');cat=Category(name='Mixed supplies');u=UnitOfMeasure(code='REQ-PC',name='Piece',precision=0)
        d={x:OperationalDimension(dimension_type='department',code=x,name=x.title()) for x in ['housekeeping','kitchen','cafe','bar','front-desk']}
        people={x:User(email=f'{x}@example.com',full_name=x,role='counter',password_hash=hash_password('password123')) for x in ['kitchen','cafe','bar','housekeeping','unscoped']}
        db.add_all([store,elsewhere,cat,u,*d.values(),*people.values()]);db.flush()
        items={name:Item(sku=name,name=name+' supply',category_id=cat.id,base_unit_id=u.id,default_location_id=store.id if name!='other' else elsewhere.id,department_id=d['housekeeping'].id if name=='soap' else None,standard_cost=15) for name in ['soap','shared','bar','unclassified','other']};db.add_all(items.values());db.flush()
        for name,user in people.items(): db.add(OperationalAccessScope(user_id=user.id,location_id=store.id,department_id=d[name].id if name in d else None))
        db.add(StockBalance(item_id=items['soap'].id,location_id=store.id,quantity=8,average_cost=15))
        # Existing two reception grants must remain unchanged through policy deployment.
        owner=db.query(User).filter_by(email='owner@example.com').one()
        for oid in (101,102): db.add(OperationsStockRequestGrant(operations_user_id=oid,location_id=store.id,department_name='Front Desk',display_name=roster[oid]['display_name'],enabled=True,revision=1,updated_by_user_id=owner.id))
        old=PurchaseRequisition(id=old_id,requisition_number=f'PR-OP-{old_id}',department='Front Desk',location_id=store.id,status='submitted',justification='old request',operations_requester_id=101,operations_requester_name='Reception 1',operations_grant_revision=1)
        old.lines=[PurchaseRequisitionLine(item_id=items['unclassified'].id,quantity=1,estimated_unit_cost=15)];db.add(old)
        legacy_id=str(uuid4());legacy=PurchaseRequisition(id=legacy_id,requisition_number='PR-SR-'+legacy_id,department='Shared synthetic store',location_id=store.id,status='submitted',justification='legacy personal',requested_by_user_id=people['unscoped'].id);legacy.lines=[PurchaseRequisitionLine(item_id=items['unclassified'].id,quantity=1,estimated_unit_cost=15)];db.add(legacy)
        legacy_user_id=people['unscoped'].id
        locations=(store.id,elsewhere.id);ids={name:item.id for name,item in items.items()};db.commit()
    def login(email):
        r=client.post('/api/v1/auth/login',json={'email':email,'password':'password123'});assert r.status_code==200,r.text;client.cookies.clear();return {'Authorization':'Bearer '+r.json()['access_token']}
    root='/api/v1';owner=login('owner@example.com');staff={name:login(f'{name}@example.com') for name in people};integ={'X-Integration-Token':key};native=root+'/staff-stock-requests';bridgepath=root+'/integrations/stock-requests';classify=root+'/stock-request-item-departments';grants=root+'/operations-stock-request-grants';store,other=locations
    def assign(name,values,expected=(),status=200,headers=None):
        r=client.put(classify+'/'+ids[name],json={'departments':values,'expected_departments':list(expected)},headers=headers or owner);assert r.status_code==status,r.text;return r.json()
    assert client.get(classify+'?search=soap',headers=owner).json()[0]['inherited_department']=='Housekeeping'
    assert client.get(classify+'?search=soap',headers=staff['kitchen']).status_code==403
    assign('shared',['Housekeeping','Kitchen','Cafe'],status=403,headers=staff['kitchen'])
    assign('shared',['Housekeeping','Kitchen','Cafe']);assign('bar',['Bar']);assign('other',['Kitchen']);assign('shared',['Bar'],status=409)
    r=client.put(grants,json={'operations_user_id':103,'location_id':store,'department_name':'Housekeeping','enabled':True,'expected_revision':0},headers=owner);assert r.status_code==200,r.text
    def catalog(oid):
        r=client.post(bridgepath+'/catalog',json={'operations_user_id':oid},headers=integ);assert r.status_code==200,r.text;return {x['id'] for x in r.json()['items']}
    assert catalog(101)==catalog(102)=={ids[x] for x in ['soap','shared','bar','unclassified']}
    assert catalog(103)=={ids['soap'],ids['shared']}
    for name,expected in {'kitchen':['shared'],'cafe':['shared'],'bar':['bar'],'housekeeping':['soap','shared'],'unscoped':[]}.items():
        r=client.get(native+'/catalog',headers=staff[name]);assert r.status_code==200,r.text;assert {x['id'] for x in r.json()['items']}=={ids[x] for x in expected}
    payload={'location_id':store,'item_id':ids['shared'],'quantity':'3','note':'Low','client_reference':str(uuid4())}
    def submit(path,body,head,status):
        r=client.post(path,json=body,headers=head);assert r.status_code==status,r.text;return r.json()
    hp={**payload,'operations_user_id':103,'grant_revision':1}
    old_receipt=submit(bridgepath+'/submit',{**hp,'operations_user_id':101,'client_reference':old_reference,'note':'old request','item_id':ids['unclassified'],'quantity':'1'},integ,201);assert old_receipt['id']==old_id
    for name in ('bar','unclassified','other'): submit(bridgepath+'/submit',{**hp,'item_id':ids[name]},integ,422)
    submit(native,{**payload,'item_id':ids['soap']},staff['kitchen'],422)
    submit(native,{**payload,'item_id':ids['bar']},staff['cafe'],422)
    submit(native,{**payload,'location_id':other},staff['kitchen'],403)
    submit(native,payload,staff['unscoped'],403)
    legacy_history=client.get(native,headers=staff['unscoped']).json();assert len(legacy_history)==1 and legacy_history[0]['id']==legacy_id and legacy_history[0]['lines'][0]['item_name']=='unclassified supply' and 'cost' not in str(legacy_history).lower()
    assert client.get(native,headers=staff['housekeeping']).json()==[]
    with SessionLocal() as db:
        scope=db.query(OperationalAccessScope).filter_by(user_id=legacy_user_id).one();scope.is_active=False;db.commit()
    assert client.get(native,headers=staff['unscoped']).json()==[]
    first=submit(native,payload,staff['kitchen'],201);assert submit(native,payload,staff['kitchen'],201)==first
    second=submit(bridgepath+'/submit',hp,integ,201);assert submit(bridgepath+'/submit',hp,integ,201)==second
    assert 'cost' not in str(first).lower() and 'cost' not in str(second).lower()
    assign('shared',['Cafe'],expected=['Cafe','Housekeeping','Kitchen'])
    assert catalog(103)=={ids['soap']}
    submit(bridgepath+'/submit',{**hp,'client_reference':str(uuid4())},integ,422)
    submit(native,{**payload,'client_reference':str(uuid4())},staff['kitchen'],422)
    with SessionLocal() as db:
        original=db.query(OperationsStockRequestGrant).filter(OperationsStockRequestGrant.operations_user_id.in_([101,102])).all();assert len(original)==2 and all(x.enabled and x.revision==1 and x.department_name=='Front Desk' for x in original)
        assert db.query(StockDocument).count()==db.query(StockMovement).count()==db.query(IntegrationEvent).count()==0
        assert db.query(StockBalance).one().quantity==Decimal(8)
        assert db.query(PurchaseRequisition).count()==4
    r=client.put(grants,json={'operations_user_id':103,'location_id':store,'department_name':'Housekeeping','enabled':False,'expected_revision':1},headers=owner);assert r.status_code==200,r.text
    submit(bridgepath+'/submit',hp,integ,403)
