from decimal import Decimal

from app.core.config import settings
from app.db.session import SessionLocal
from app.models.inventory import Category, Item, Location, StockBalance, StockDocument, StockMovement, UnitOfMeasure
from app.models.production import Recipe, RecipeLine, PosProductMapping, PosSaleEvent, ProductionBatch
from app.models.operations import IntegrationEvent
from app.models.user import User
from app.services.ingredient_identity_import import MARKER


def test_identity_cost_guard_actual_receipt_and_pos(client, monkeypatch):
    monkeypatch.setattr(settings, 'pos_integration_token', 'synthetic-pos-token')
    with SessionLocal() as db:
        owner=db.query(User).filter_by(role='owner').one()
        cat=Category(name='Synthetic materials');unit=UnitOfMeasure(code='G',name='Gram');loc=Location(code='SYNTH',name='Synthetic location')
        db.add_all([cat,unit,loc]);db.flush()
        identity=Item(sku='IDENTITY-SYNTH',name='Synthetic marker ingredient',description=MARKER+'\nSource: Synthetic count',category_id=cat.id,base_unit_id=unit.id,material_kind='purchased',standard_cost=0)
        ordinary=Item(sku='ORDINARY-SYNTH',name='Ordinary zero ingredient',category_id=cat.id,base_unit_id=unit.id,standard_cost=0)
        output=Item(sku='OUTPUT-SYNTH',name='Synthetic output',category_id=cat.id,base_unit_id=unit.id)
        db.add_all([identity,ordinary,output]);db.flush()
        rec=Recipe(code='SYNTH-MARKER',name='Synthetic recipe',output_item_id=output.id,yield_quantity=1,status='approved',created_by_user_id=owner.id)
        rec.lines=[RecipeLine(ingredient_item_id=identity.id,quantity=2)]
        legacy=Recipe(code='SYNTH-LEGACY',name='Synthetic ordinary recipe',output_item_id=output.id,yield_quantity=1,status='approved',created_by_user_id=owner.id)
        legacy.lines=[RecipeLine(ingredient_item_id=ordinary.id,quantity=1)]
        db.add_all([rec,legacy]);db.flush()
        db.add_all([PosProductMapping(external_product_id='SYNTH-MARKER',recipe_id=rec.id,location_id=loc.id),
                    PosProductMapping(external_product_id='SYNTH-LEGACY',recipe_id=legacy.id,location_id=loc.id),
                    StockBalance(item_id=identity.id,location_id=loc.id,quantity=10,average_cost=0),
                    StockBalance(item_id=ordinary.id,location_id=loc.id,quantity=10,average_cost=0)])
        ids=(identity.id,ordinary.id,loc.id,rec.id,legacy.id)
        db.commit()
    ingredient,ordinary,location,recipe,legacy=ids
    token=client.post('/api/v1/auth/login',json={'email':'owner@example.com','password':'password123'}).json()['access_token'];client.cookies.clear()
    headers={'Authorization':'Bearer '+token};pos_headers={'X-Integration-Token':'synthetic-pos-token'}
    def get(path,status=200):
        response=client.get('/api/v1'+path,headers=headers);assert response.status_code==status,response.text;return response.json()
    def post(path,data,status=201,head=headers):
        response=client.post('/api/v1'+path,json=data,headers=head);assert response.status_code==status,response.text;return response.json()
    cost=get(f'/recipes/{recipe}/cost?location_id={location}',409)
    assert 'cost not verified' in cost['detail'].lower()
    assert Decimal(get(f'/recipes/{legacy}/cost?location_id={location}')['total_cost'])==0
    detail=get(f'/recipes/{recipe}/costing-detail?location_id={location}')
    assert detail['summary']['unverified_identity_cost_lines']==1 and detail['lines'][0]['identity_cost_unverified']
    assert get('/recipes')[0]['id'] in {recipe,legacy}
    post(f'/recipes/{recipe}/margin-scenario',{'location_id':location,'selling_price':100},422)
    batch=post('/production-batches',{'recipe_id':recipe,'location_id':location,'planned_quantity':1})
    assert get(f"/production-batches/{batch['id']}/execution-detail")['unverified_identity_cost_lines']==1
    post(f"/production-batches/{batch['id']}/complete",{'actual_quantity':1},409)
    issue={'location_id':location,'lines':[{'item_id':ingredient,'quantity':1,'unit_cost':99}]}
    post('/stock/issues',issue,409)
    sale={'external_event_id':'synthetic-pos-marker','external_sale_id':'synthetic-marker-sale','event_type':'sale_completed','lines':[{'external_product_id':'SYNTH-MARKER','quantity':1}]}
    post('/integrations/pos/events',sale,409,pos_headers)
    meal={'meal_name':'Synthetic staff meal','servings':1,'location_id':location,'lines':[{'item_id':ingredient,'quantity':1}]}
    post('/staff-meals/preview',meal,409)
    post('/staff-meals',meal,409)
    actual=post('/production-batches',{'recipe_id':recipe,'location_id':location,'planned_quantity':1})
    post(f"/production-batches/{actual['id']}/start",{},200)
    post(f"/production-batches/{actual['id']}/execute",{'actual_output_quantity':1,'materials':[{'item_id':ingredient,'actual_quantity':2,'zero_cost_evidence':'synthetic claimed zero'}]},409)
    with SessionLocal() as db:
        assert db.query(StockDocument).count()==db.query(StockMovement).count()==db.query(PosSaleEvent).count()==db.query(IntegrationEvent).count()==0
        assert db.query(StockBalance).filter_by(item_id=ingredient).one().quantity==10
        assert db.query(ProductionBatch).filter_by(id=batch['id']).one().status=='planned'
        assert db.query(ProductionBatch).filter_by(id=actual['id']).one().status=='in_progress'
    # A standard estimate does not fix the book value of actual physical stock.
    response=client.patch('/api/v1/items/'+ingredient,json={'standard_cost':3},headers=headers);assert response.status_code==200
    assert Decimal(get(f'/recipes/{recipe}/cost?location_id={location}')['total_cost'])==6
    post('/stock/issues',issue,409)
    post('/integrations/pos/events',sale,409,pos_headers)
    # A genuine positive receipt establishes positive weighted-average valuation.
    post('/stock/receipts',{'location_id':location,'reference':'Synthetic receipt','lines':[{'item_id':ingredient,'quantity':10,'unit_cost':4}]})
    assert Decimal(get(f'/recipes/{recipe}/cost?location_id={location}')['total_cost'])==4
    assert get(f'/recipes/{recipe}/costing-detail?location_id={location}')['summary']['unverified_identity_cost_lines']==0
    successful=post('/integrations/pos/events',sale,201,pos_headers)
    assert successful['stock_document_id']
    post('/stock/issues',issue)
    legacy_sale={**sale,'external_event_id':'synthetic-pos-legacy','external_sale_id':'synthetic-legacy-sale','lines':[{'external_product_id':'SYNTH-LEGACY','quantity':1}]}
    # Ordinary items also need location cost for POS. The blocked event remains retryable.
    post('/integrations/pos/events',legacy_sale,409,pos_headers)
    with SessionLocal() as db:
        assert db.query(StockBalance).filter_by(item_id=ordinary).one().quantity==10
        assert db.query(PosSaleEvent).count()==1
    post('/stock/receipts',{'location_id':location,'reference':'Synthetic ordinary receipt',
                            'lines':[{'item_id':ordinary,'quantity':10,'unit_cost':4}]})
    post('/integrations/pos/events',legacy_sale,201,pos_headers)
    with SessionLocal() as db:
        assert db.query(StockBalance).filter_by(item_id=ingredient).one().quantity==17
        assert db.query(StockBalance).filter_by(item_id=ingredient).one().average_cost==2
        assert db.query(StockBalance).filter_by(item_id=ordinary).one().quantity==19
        assert db.query(PosSaleEvent).count()==2
        assert db.query(StockMovement).count()==5
