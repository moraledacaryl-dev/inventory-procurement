from decimal import Decimal
from app.db.session import SessionLocal
from app.models.inventory import StockDocument
from app.models.operations import IntegrationEvent
from test_production import auth, second_owner, pos_auth


def ingredients(client,h):
    cat=client.post('/api/v1/categories',headers=h,json={'name':'Synthetic R14 recipe ingredients'}).json()
    unit=client.post('/api/v1/units',headers=h,json={'code':'PC','name':'Piece'}).json()
    grams=client.post('/api/v1/units',headers=h,json={'code':'G','name':'Gram','precision':4}).json()
    location=client.post('/api/v1/locations',headers=h,json={'code':'FIXTURE-R14','name':'Synthetic kitchen'}).json()
    def item(sku,name,u):
        return client.post('/api/v1/items',headers=h,json={'sku':sku,'name':name,'category_id':cat['id'],'base_unit_id':u['id']}).json()
    return item('RAW-R14','Synthetic raw beef',grams),item('PATTY-R14','Synthetic 75g cooked patty unit',unit),item('MEAL-R14','Synthetic burger set',unit),location


def test_drafts_cannot_post_or_map_and_optional_trials_cannot_be_approved(client):
    h=auth(client);raw,patty,meal,location=ingredients(client,h)
    with SessionLocal() as db:
        before=(db.query(StockDocument).count(),db.query(IntegrationEvent).count())
    draft=client.post('/api/v1/recipes',headers=h,json={'code':'DRAFT-R14','name':'Synthetic trial','output_item_id':patty['id'],'yield_quantity':'1','lines':[{'ingredient_item_id':raw['id'],'quantity':'75','optional':True}]}).json()
    assert draft['status']=='draft'
    assert client.post('/api/v1/production-batches',headers=h,json={'recipe_id':draft['id'],'location_id':location['id'],'planned_quantity':'1'}).status_code==409
    assert client.post('/api/v1/pos-mappings',headers=h,json={'external_product_id':'DRAFT-R14','recipe_id':draft['id'],'location_id':location['id']}).status_code==422
    assert client.post(f"/api/v1/recipes/{draft['id']}/approve",headers=second_owner(client)).status_code==422
    with SessionLocal() as db:
        assert (db.query(StockDocument).count(),db.query(IntegrationEvent).count())==before


def test_junior_duo_consume_prepared_units_once_and_recipe_cycles_are_rejected(client):
    h=auth(client);other=second_owner(client);raw,patty,meal,location=ingredients(client,h)
    receipt=client.post('/api/v1/stock/receipts',headers=h,json={'location_id':location['id'],'lines':[{'item_id':raw['id'],'quantity':'1000','unit_cost':'0.1'}]})
    assert receipt.status_code==201
    def recipe(code,output,ingredient,quantity,yield_quantity='1'):
        created=client.post('/api/v1/recipes',headers=h,json={'code':code,'name':code,'output_item_id':output['id'],'yield_quantity':yield_quantity,'lines':[{'ingredient_item_id':ingredient['id'],'quantity':quantity}]})
        assert created.status_code==201,created.text
        row=created.json()
        assert client.post(f"/api/v1/recipes/{row['id']}/approve",headers=other).status_code==200
        return row
    patties=recipe('FIXTURE-PATTY',patty,raw,'750','10')
    cycle=client.post('/api/v1/recipes',headers=h,json={'code':'CIRCULAR','name':'Invalid rework','output_item_id':raw['id'],'yield_quantity':'1','lines':[{'ingredient_item_id':patty['id'],'quantity':'1'}]})
    assert cycle.status_code==422 and 'circular' in cycle.text
    batch=client.post('/api/v1/production-batches',headers=h,json={'recipe_id':patties['id'],'location_id':location['id'],'planned_quantity':'10'}).json()
    assert client.post(f"/api/v1/production-batches/{batch['id']}/complete",headers=h,json={'actual_quantity':'10'}).status_code==200
    for code,qty in [('FIXTURE-JUNIOR','1'),('FIXTURE-DUO','2')]:
        row=recipe(code,meal,patty,qty)
        assert client.post('/api/v1/pos-mappings',headers=h,json={'external_product_id':code,'recipe_id':row['id'],'location_id':location['id']}).status_code==201
    event={'external_event_id':'FIXTURE-JUNIOR-DUO','external_sale_id':'FIXTURE-SALE','pos_system':'hidden-oasis-pos','event_type':'sale_completed','lines':[{'external_product_id':'FIXTURE-JUNIOR','quantity':'1'},{'external_product_id':'FIXTURE-DUO','quantity':'1'}]}
    posted=client.post('/api/v1/integrations/pos/events',headers=pos_auth(),json=event)
    assert posted.status_code==201,posted.text
    balances={row['item_id']:Decimal(row['quantity']) for row in client.get(f"/api/v1/stock/balances?location_id={location['id']}",headers=h).json()}
    assert balances[raw['id']]==Decimal('250')
    assert balances[patty['id']]==Decimal('7')
