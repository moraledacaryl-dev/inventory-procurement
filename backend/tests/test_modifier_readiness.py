from sqlalchemy import func, select
from app.core.security import hash_password
from app.db.session import SessionLocal
from app.models.user import User
from app.models.production import PosProductMapping, PosSaleEvent
from app.models.inventory import StockMovement
from app.models.operations import IntegrationEvent
from test_pos_sync import auth_headers,seed_mapping,pos_headers


def test_owner_modifier_review_is_read_only_and_does_not_infer_keys(client):
    h=auth_headers(client)
    _,_,recipe,mapping=seed_mapping(client,h)
    base={"name":"Review drink","category":"Fixture drinks","prep_station":"bar","is_active":True,"pos_visible":True,
          "variants":[{"name":"Regular","sku":"CAFE-001","price":"125.00","is_active":True}]}
    group={"id":"size-add-on","label":"Extras","mode":"multi","options":[{"id":"pearls","label":"Pearls","price_delta":15},{"label":"Milk","price_delta":0}]}
    assert client.post('/api/v1/fnb/menu',headers=h,json={**base,'modifier_groups':[group]}).status_code==201
    assert client.post('/api/v1/fnb/menu',headers=h,json={**base,'name':'Plain drink','variants':[{'name':'Regular','sku':'PLAIN','price':100}]}).status_code==201
    # Explicit owner mapping exists, but the sender does not retain an
    # authoritative selection/key. Even a mapped option stays review-only.
    with SessionLocal() as d:
        row=d.get(PosProductMapping,mapping['id']);row.modifier_recipe_ids={'approved-route':recipe['id']};d.add(User(email='readiness-staff@example.com',full_name='Review staff',password_hash=hash_password('password123'),role='viewer'));d.commit()
    def counts():
        with SessionLocal() as d:
            return tuple(d.scalar(select(func.count()).select_from(t)) for t in (PosProductMapping,PosSaleEvent,StockMovement,IntegrationEvent))
    before=counts()
    body=client.get('/api/v1/integrations/pos/workspace',headers=h).json()['modifier_review'];assert body['affected_sku_count']==1
    review=body['rows'][0];assert review['sku']=='CAFE-001';assert review['groups'][0]['options']==[{'id':'pearls','label':'Pearls'},{'id':None,'label':'Milk'}]
    assert review['configured_route_count']==1 and review['mapping_present'] and not review['ready_for_modifier_posting']
    base_event={'external_event_id':'missing-key','external_sale_id':'missing-key','pos_system':'hidden-oasis-pos','event_type':'sale_completed','lines':[{'external_product_id':'CAFE-001','quantity':1}]}
    denied=client.post('/api/v1/integrations/pos/events',headers=pos_headers(),json=base_event);assert denied.status_code==422 and 'explicit' in denied.json()['detail']
    for key in ('pearls','Milk'):
        denied=client.post('/api/v1/integrations/pos/events',headers=pos_headers(),json={**base_event,'lines':[{'external_product_id':'CAFE-001','quantity':1,'inventory_modifier_keys':[key]}]});assert denied.status_code==422
    assert counts()==before
    login=client.post('/api/v1/auth/login',json={'email':'readiness-staff@example.com','password':'password123'});assert login.status_code==200
    other=client.get('/api/v1/integrations/pos/workspace',headers={'Authorization':f"Bearer {login.json()['access_token']}"});assert other.status_code==403 or other.json().get('modifier_review') is None
