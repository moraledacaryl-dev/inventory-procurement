from password_helpers import complete_temporary_login
import json
from test_guided_counts import auth_headers, counter_headers, seed_count_context
from app.db.session import SessionLocal
from app.models.audit_log import AuditLog


def test_owner_creates_scoped_personal_counter_and_can_revoke_login(client):
    owner=auth_headers(client);location,item=seed_count_context(client,owner)
    other=client.post('/api/v1/locations',headers=owner,json={'code':'OTHER','name':'Other actual area'}).json()
    body={'email':'new-counter@example.com','full_name':'Synthetic Counter','password':'unique-fixture-password','role':'counter','location_ids':[location['id']]}
    created=client.post('/api/v1/users',headers=owner,json=body)
    assert created.status_code==201,created.text
    assert body['password'] not in created.text
    assert created.json()['password_change_required']
    assert created.json()['location_ids']==[location['id']]
    login=client.post('/api/v1/auth/login',json={'email':body['email'],'password':body['password']})
    assert login.status_code==200
    assert login.json()['user']['password_change_required']
    restricted={'Authorization':f"Bearer {login.json()['access_token']}"}
    assert client.get('/api/v1/counts/locations',headers=restricted).json()['detail']['code']=='PASSWORD_CHANGE_REQUIRED'
    login=complete_temporary_login(client,login,body['password'])
    counter={'Authorization':f"Bearer {login.json()['access_token']}"}
    assert client.get('/api/v1/users',headers=counter).status_code==403
    assert client.post('/api/v1/users',headers=counter,json=body).status_code==403
    assert client.get('/api/v1/items',headers=counter).status_code==403
    assert client.post('/api/v1/counts',headers=counter,json={'location_id':other['id']}).status_code==403
    assert client.post('/api/v1/users',headers=owner,json={**body,'email':body['email'].upper()}).status_code==409
    assert client.patch(f"/api/v1/users/{created.json()['id']}/access",headers=owner,json={'is_active':False}).status_code==200
    assert client.get('/api/v1/counts/locations',headers=counter).status_code==401
    assert client.post('/api/v1/auth/login',json={'email':body['email'],'password':body['password']}).status_code==401
    with SessionLocal() as db:
        assert body['password'] not in json.dumps([row.details for row in db.query(AuditLog).all()])


def test_staff_setup_rejects_unscoped_accounts_privileged_roles_and_short_passwords(client):
    owner=auth_headers(client);location,item=seed_count_context(client,owner)
    body={'email':'fixture@example.com','full_name':'Synthetic Counter','password':'unique-fixture-password','role':'counter','location_ids':[location['id']]}
    for change in [{'role':'owner'},{'location_ids':[]},{'location_ids':['missing']},{'password':'short'},{'full_name':'   '}]:
        assert client.post('/api/v1/users',headers=owner,json={**body,**change}).status_code==422
