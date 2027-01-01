"""Separate local logins and one authoritative Operations-origin Inventory request."""
import json
from uuid import uuid4
from sqlalchemy import select
from app.api.routes import ops_stock_requests as bridge
from app.api.routes.stock_request_resume import SCOPE_ENV, reviewed_links
from app.core.security import hash_password
from app.db.session import SessionLocal
from app.models import User, StockDocument, StockMovement, StockBalance
from app.models.classification import OperationalDimension
from app.models.operations import IntegrationEvent
from app.models.pass6 import OperationalAccessScope
from app.models.procurement import PurchaseRequisition
from app.models.staff_identity import StaffIdentity
from tests.test_ops_stock_requests import scenario


def test_resume_exact_reference_without_new_request(client, scenario, monkeypatch):
    actors, (_, front, _, pen), owner, _, key = scenario
    root='/api/v1'
    with SessionLocal() as db:
        dept=db.scalar(select(OperationalDimension).where(OperationalDimension.code=='front-desk'))
        if not dept:
            dept=OperationalDimension(dimension_type='department',code='front-desk',name='Front Desk')
            db.add(dept);db.flush()
        a=User(email='resume@example.com',full_name='Fictional Reception',role='counter',password_hash=hash_password('password123'))
        b=User(email='other-resume@example.com',full_name='Other Reception',role='counter',password_hash=hash_password('password123'))
        db.add_all([a,b]);db.flush()
        db.add_all([OperationalAccessScope(user_id=x.id,location_id=front,department_id=dept.id,approval_limit=0) for x in [a,b]])
        db.add_all([StaffIdentity(source_staff_id=701,employee_code='FICTIONAL-701',display_name='Fictional Reception'),
                    StaffIdentity(source_staff_id=702,employee_code='FICTIONAL-702',display_name='Other Reception')])
        ids=(a.id,b.id);db.commit()
    saved=bridge.ops_call
    def proof(path):
        actor=saved(path)
        if path.endswith('canonical-verify'):
            return {**actor,'source_staff_id':701}
        return actor
    monkeypatch.setattr(bridge,'ops_call',proof)
    mapping={ids[0]:{'operations_user_id':102,'source_staff_id':701}}
    def login(email,actor):
        r=client.post(root+'/auth/login',json={'email':email,'password':'password123'})
        assert r.status_code==200,r.text
        client.cookies.clear()
        return {'Authorization':'Bearer '+r.json()['access_token'],'X-Inventory-Request-Actor':actor}
    a=login('resume@example.com',ids[0]);b=login('other-resume@example.com',ids[1])
    grant={'operations_user_id':102,'location_id':front,'department_name':'Front Desk','enabled':True,'expected_revision':0}
    g=client.put(root+'/operations-stock-request-grants',headers=owner,json=grant)
    assert g.status_code==200,g.text
    original={'operations_user_id':102,'location_id':front,'item_id':pen,'quantity':'2','note':'Fictional low stock','grant_revision':1,'client_reference':str(uuid4())}
    send=lambda body:client.post(root+'/integrations/stock-requests/submit',headers=key,json=body)
    # An older request without submission-time identity evidence is deliberately not recoverable.
    monkeypatch.delenv(SCOPE_ENV,raising=False)
    old_ref=str(uuid4())
    old=send({**original,'client_reference':old_ref});assert old.status_code==201
    monkeypatch.setenv(SCOPE_ENV,json.dumps(mapping))
    first=send(original);assert first.status_code==201,first.text
    # Simulated lost submit response; keep only the exact original reference.
    endpoint=root+'/staff-stock-requests/resume-operations'
    body={'client_reference':original['client_reference']}
    monkeypatch.delenv(SCOPE_ENV,raising=False)
    assert client.post(endpoint,headers=a,json=body).status_code==403
    monkeypatch.setenv(SCOPE_ENV,json.dumps(mapping))
    assert client.post(endpoint,json=body).status_code==401
    assert client.post(endpoint,headers={**b,'X-Inventory-Request-Actor':ids[0]},json=body).status_code==409
    assert client.post(endpoint,headers=b,json=body).status_code==403
    assert client.post(endpoint,headers=a,json={'client_reference':old_ref}).status_code==403
    assert client.post(endpoint,headers=a,json={'client_reference':str(uuid4())}).status_code==404
    receipt=client.post(endpoint,headers=a,json=body)
    assert receipt.status_code==200,receipt.text
    assert receipt.json()==first.json() and 'cost' not in receipt.text.lower()
    assert send(original).json()==receipt.json()
    with SessionLocal() as db:
        assert db.query(IntegrationEvent).count()==0
    assert client.post(root+'/requisitions/'+receipt.json()['id']+'/approve',headers=owner).status_code==200
    assert client.post(endpoint,headers=a,json=body).json()['status']=='approved'
    with SessionLocal() as db:
        assert db.query(PurchaseRequisition).count()==2
        assert db.query(StockDocument).count()==db.query(StockMovement).count()==0
        event=db.query(IntegrationEvent).one()
        assert event.event_type=='procurement.requisition.approved' and event.destination_system=='command-center'
        assert sorted(x.quantity for x in db.query(StockBalance))==[4,8]
    # A genuinely new request of identical contents is distinct.
    separate={**original,'client_reference':str(uuid4())}
    assert send(separate).json()['id']!=receipt.json()['id']
    # Identity drift, ambiguous map and revoked destination all fail closed.
    monkeypatch.setenv(SCOPE_ENV,json.dumps({ids[0]:{'operations_user_id':102,'source_staff_id':702}}))
    assert client.post(endpoint,headers=a,json=body).status_code==403
    def remapped(path):
        actor=saved(path)
        return {**actor,'source_staff_id':702} if path.endswith('canonical-verify') else actor
    monkeypatch.setattr(bridge,'ops_call',remapped)
    # Both current apps now agree on 702, but the original was submitted as 701.
    assert client.post(endpoint,headers=a,json=body).status_code==403
    monkeypatch.setattr(bridge,'ops_call',proof)
    monkeypatch.setenv(SCOPE_ENV,json.dumps({**mapping,ids[1]:mapping[ids[0]]}))
    assert client.post(endpoint,headers=a,json=body).status_code==403
    monkeypatch.setenv(SCOPE_ENV,json.dumps(mapping))
    assert client.put(root+'/operations-stock-request-grants',headers=owner,json={**grant,'enabled':False,'expected_revision':1}).status_code==200
    assert client.post(endpoint,headers=a,json=body).status_code==403
    with SessionLocal() as db:
        assert db.query(PurchaseRequisition).count()==3
        assert db.query(StockDocument).count()==0


def test_reviewed_links_rejects_ambiguous_or_untyped_maps():
    key=str(uuid4()); other=str(uuid4())
    item={'operations_user_id':102,'source_staff_id':701}
    assert reviewed_links(json.dumps({key:item}))=={key:item}
    assert reviewed_links(json.dumps({key:item,other:item}))=={}
    assert reviewed_links(json.dumps({key:{**item,'source_staff_id':True}}))=={}
    assert reviewed_links('{"'+key+'":'+json.dumps(item)+',"'+key+'":'+json.dumps(item)+'}')=={}


def test_native_receipt_requires_original_link_and_current_scopes(client, scenario, monkeypatch):
    from app.models.audit_log import AuditLog
    from app.services.stock_request_continuation import NATIVE_ENABLED
    actors, (_, front, _, pen), owner, _, key = scenario
    root = '/api/v1'
    with SessionLocal() as db:
        dept = db.scalar(select(OperationalDimension).where(OperationalDimension.code=='front-desk'))
        if not dept:
            dept=OperationalDimension(dimension_type='department',code='front-desk',name='Front Desk')
            db.add(dept);db.flush()
        user=User(email='native-resume@example.com',full_name='Fictional Reception',role='counter',password_hash=hash_password('password123'))
        db.add(user);db.flush()
        db.add(OperationalAccessScope(user_id=user.id,location_id=front,department_id=dept.id,approval_limit=0))
        staff=StaffIdentity(source_staff_id=701,employee_code='FICTIONAL-701',display_name='Fictional Reception')
        db.add(staff);db.flush();local_id=user.id;staff_id=staff.id;db.commit()
    saved=bridge.ops_call
    def proof(path):
        actor=saved(path)
        return {**actor,'source_staff_id':701} if path.endswith('canonical-verify') else actor
    monkeypatch.setattr(bridge,'ops_call',proof)
    mapping={local_id:{'operations_user_id':102,'source_staff_id':701}}
    monkeypatch.setenv(SCOPE_ENV,json.dumps(mapping))
    r=client.post(root+'/auth/login',json={'email':'native-resume@example.com','password':'password123'})
    assert r.status_code==200,r.text
    client.cookies.clear()
    bearer={'Authorization':'Bearer '+r.json()['access_token'],'X-Inventory-Request-Actor':local_id}
    grant={'operations_user_id':102,'location_id':front,'department_name':'Front Desk','enabled':True,'expected_revision':0}
    assert client.put(root+'/operations-stock-request-grants',headers=owner,json=grant).status_code==200
    submit=root+'/staff-stock-requests'
    link=root+'/staff-stock-requests/native-resume-link'
    resume=root+'/integrations/stock-requests/resume-native'
    body={'location_id':front,'item_id':pen,'quantity':'2','note':'Fictional','client_reference':str(uuid4())}
    monkeypatch.delenv(NATIVE_ENABLED,raising=False)
    old=client.post(submit,json=body,headers=bearer)
    assert old.status_code==201,old.text
    assert client.post(link,json={'request_id':old.json()['id']},headers=bearer).status_code==404
    monkeypatch.setenv(NATIVE_ENABLED,'true')
    assert client.post(submit,json=body,headers=bearer).json()==old.json()
    assert client.post(link,json={'request_id':old.json()['id']},headers=bearer).status_code==403
    body['client_reference']=str(uuid4())
    new=client.post(submit,json=body,headers=bearer);assert new.status_code==201,new.text
    identifier=new.json()['id'];wire={'operations_user_id':102,'request_id':identifier}
    assert client.post(link,json={'request_id':identifier},headers=bearer).status_code==200
    assert client.post(resume,json=wire,headers=key).json()['id']==identifier
    assert client.post(resume,json=wire).status_code==401
    assert client.post(resume,json={**wire,'operations_user_id':103},headers=key).status_code==403
    # Check original proof integrity and current permission independently.
    with SessionLocal() as db:
        audit=db.scalar(select(AuditLog).where(AuditLog.entity_id==identifier,AuditLog.action=='requisition.submitted'))
        original=dict(audit.details)
        audit.details={**original,'native_continuation':{**original['native_continuation'],'source_staff_id':702}};db.commit()
    assert client.post(resume,json=wire,headers=key).status_code==403
    with SessionLocal() as db:
        audit=db.scalar(select(AuditLog).where(AuditLog.entity_id==identifier,AuditLog.action=='requisition.submitted'))
        audit.details=original
        staff=db.get(StaffIdentity,staff_id);staff.is_active=False;db.commit()
    assert client.post(resume,json=wire,headers=key).status_code==403
    with SessionLocal() as db:
        db.get(StaffIdentity,staff_id).is_active=True;db.get(User,local_id).role='viewer';db.commit()
    assert client.post(resume,json=wire,headers=key).status_code==403
    with SessionLocal() as db:
        assert db.query(PurchaseRequisition).count()==2
        assert db.query(StockDocument).count()==db.query(StockMovement).count()==0
        assert db.query(IntegrationEvent).count()==0
