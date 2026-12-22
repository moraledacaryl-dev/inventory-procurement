from password_helpers import complete_temporary_login
import json
from pathlib import Path
from decimal import Decimal
import pytest
from sqlalchemy import select
from app.db.session import SessionLocal
from app.models.inventory import StockDocument, Item
from app.models.production import Recipe
from app.models.inventory_operations import InventoryLot, LotBalance
from test_production import auth, second_owner, pos_auth


def fixture(client):
    h=auth(client)
    category=client.post('/api/v1/categories',headers=h,json={'name':'Synthetic R15 foods'}).json()
    g=client.post('/api/v1/units',headers=h,json={'code':'G','name':'Gram','precision':4}).json()
    kg=client.post('/api/v1/units',headers=h,json={'code':'KG','name':'Kilogram','precision':4}).json()
    ml=client.post('/api/v1/units',headers=h,json={'code':'ML','name':'Millilitre','precision':4}).json()
    location=client.post('/api/v1/locations',headers=h,json={'code':'R15','name':'Synthetic kitchen'}).json()
    def item(code,kind='purchased',track=True):
        r=client.post('/api/v1/items',headers=h,json={'sku':code,'name':code,'material_kind':kind,'track_stock':track,'category_id':category['id'],'base_unit_id':g['id']})
        assert r.status_code==201,r.text
        return r.json()
    def recipe(code,output,lines,yield_qty='100',**extra):
        r=client.post('/api/v1/recipes',headers=h,json={'code':code,'name':code,'output_item_id':output['id'],'yield_quantity':yield_qty,'lines':lines,**extra})
        assert r.status_code==201,r.text
        row=r.json()
        if not extra.get('release_blockers'):
            approved=client.post(f"/api/v1/recipes/{row['id']}/approve",headers=second_owner(client));assert approved.status_code==200,approved.text
        return row
    def receipt(stock,qty='1000',cost='1'):
        r=client.post('/api/v1/stock/receipts',headers=h,json={'location_id':location['id'],'lines':[{'item_id':stock['id'],'quantity':qty,'unit_cost':cost}]})
        assert r.status_code==201,r.text
    def batch(recipe,qty='100'):
        r=client.post('/api/v1/production-batches',headers=h,json={'recipe_id':recipe['id'],'location_id':location['id'],'planned_quantity':qty})
        assert r.status_code==201,r.text
        row=r.json();assert client.post(f"/api/v1/production-batches/{row['id']}/start",headers=h).status_code==200
        return row
    return h,g,kg,ml,location,item,recipe,receipt,batch


def balances(client,h,loc):
    return {r['item_id']:Decimal(r['quantity']) for r in client.get('/api/v1/stock/balances',headers=h,params={'location_id':loc['id']}).json()}


def test_complete_package_reconciliation_and_preview_retry_never_imports_stock(client):
    h=auth(client);graph=json.loads((Path(__file__).resolve().parents[2]/'docs/r15/source/inventory_graph.json').read_text())
    first=client.post('/api/v1/material-graph/preview',headers=h,json={'graph':graph});assert first.status_code==201,first.text
    second=client.post('/api/v1/material-graph/preview',headers=h,json={'graph':graph});assert second.status_code==201
    assert first.json()['job_id']==second.json()['job_id']
    counts=first.json()['summary']
    assert (counts['RAW_PURCHASED'],counts['STOCKED_SEMI'],counts['ON_DEMAND_COMPONENT'],counts['formula_headers'],counts['bom_lines'],counts['menu_variants'])==(213,125,11,200,1541,63)
    assert counts['raw_no_direct_use']==17 and counts['semi_without_formula_inputs']==6
    assert len(first.json()['items'])==413 and all(not f['activation_allowed'] for f in first.json()['formulas'])
    with SessionLocal() as db:
        assert db.query(Item).count()==db.query(Recipe).count()==db.query(StockDocument).count()==0


def test_nonstocked_expansion_and_stocked_components_stop_sale_consumption(client):
    h,g,kg,ml,loc,item,recipe,receipt,batch=fixture(client)
    garlic=item('GARLIC');oil=item('OIL');paste=item('PASTE','semi_finished');sauce=item('SAUCE','semi_finished');pizza=item('PIZZA','menu')
    tomato=item('TOMATO');flour=item('FLOUR');dough=item('DOUGH','semi_finished');cheese=item('CHEESE')
    for stock in [garlic,oil,tomato,flour,cheese]:receipt(stock)
    paste_recipe=recipe('PASTE-CONTROL',paste,[{'ingredient_item_id':garlic['id'],'quantity':'100'},{'ingredient_item_id':oil['id'],'quantity':'20'}],formulation_role='control')
    first=batch(paste_recipe)
    actual={'actual_output_quantity':'90','output_waste_quantity':'10','output_lot_number':'SYNTHETIC-PASTE',
        'manufactured_date':'2026-12-02','expiry_date':'2099-01-01','materials':[{'item_id':garlic['id'],'actual_quantity':'100'},{'item_id':oil['id'],'actual_quantity':'20'}]}
    done=client.post(f"/api/v1/production-batches/{first['id']}/execute",headers=h,json=actual);assert done.status_code==200,done.text
    assert Decimal(done.json()['variance']['good_output_quantity'])==80
    assert Decimal(done.json()['variance']['cost_per_good_output_unit'])==Decimal('1.5')
    assert client.post(f"/api/v1/production-batches/{first['id']}/execute",headers=h,json=actual).json()['execution']['batch']['stock_document_id']==done.json()['execution']['batch']['stock_document_id']
    assert client.post(f"/api/v1/production-batches/{first['id']}/execute",headers=h,json={**actual,'actual_output_quantity':'91'}).status_code==409
    with SessionLocal() as db:lot=db.scalar(select(InventoryLot).where(InventoryLot.lot_number=='SYNTHETIC-PASTE')).id
    sauce_recipe=recipe('SAUCE-CONTROL',sauce,[{'ingredient_item_id':paste['id'],'quantity':'40','component_recipe_id':paste_recipe['id']},
        {'ingredient_item_id':tomato['id'],'quantity':'100'}],formulation_role='control')
    second=batch(sauce_recipe)
    sauce_actual={'actual_output_quantity':'100','output_lot_number':'SYNTHETIC-SAUCE','manufactured_date':'2026-12-02','expiry_date':'2099-01-01',
        'materials':[{'item_id':paste['id'],'actual_quantity':'40','lots':[{'lot_id':lot,'quantity':'40'}]},
                     {'item_id':tomato['id'],'actual_quantity':'100'}]}
    assert client.post(f"/api/v1/production-batches/{second['id']}/execute",headers=h,json=sauce_actual).status_code==200
    dough_recipe=recipe('DOUGH-CONTROL',dough,[{'ingredient_item_id':flour['id'],'quantity':'200'}],yield_qty='200',formulation_role='control')
    dough_batch=batch(dough_recipe,'200')
    assert client.post(f"/api/v1/production-batches/{dough_batch['id']}/execute",headers=h,json={
        'actual_output_quantity':'200','output_lot_number':'SYNTHETIC-DOUGH','manufactured_date':'2026-12-02','expiry_date':'2099-01-01',
        'materials':[{'item_id':flour['id'],'actual_quantity':'200'}]}).status_code==200
    on_demand=item('ON-DEMAND','non_stocked',False)
    on_demand_recipe=recipe('BUILD',on_demand,[{'ingredient_item_id':sauce['id'],'quantity':'10','component_recipe_id':sauce_recipe['id']},
        {'ingredient_item_id':dough['id'],'quantity':'20','component_recipe_id':dough_recipe['id']},
        {'ingredient_item_id':cheese['id'],'quantity':'5'}],yield_qty='1')
    final=recipe('PIZZA-SERVICE',pizza,[{'ingredient_item_id':on_demand['id'],'quantity':'1','component_recipe_id':on_demand_recipe['id']}],yield_qty='1')
    assert client.post('/api/v1/pos-mappings',headers=h,json={'external_product_id':'SYNTHETIC-PIZZA','recipe_id':final['id'],'location_id':loc['id']}).status_code==201
    before=balances(client,h,loc)
    sale=client.post('/api/v1/integrations/pos/events',headers=pos_auth(),json={'external_event_id':'R15-SALE','external_sale_id':'R15-SALE','event_type':'sale_completed','lines':[{'external_product_id':'SYNTHETIC-PIZZA','quantity':'2'}]})
    assert sale.status_code==201,sale.text
    after=balances(client,h,loc)
    assert after[garlic['id']]==before[garlic['id']] and after[oil['id']]==before[oil['id']] and after[paste['id']]==before[paste['id']]
    assert after[tomato['id']]==before[tomato['id']] and after[flour['id']]==before[flour['id']]
    assert after[sauce['id']]==before[sauce['id']]-20
    assert after[dough['id']]==before[dough['id']]-40 and after[cheese['id']]==before[cheese['id']]-10
    with SessionLocal() as db:
        sauce_lot=db.scalar(select(InventoryLot).where(InventoryLot.lot_number=='SYNTHETIC-SAUCE'))
        assert db.scalar(select(LotBalance.quantity).where(LotBalance.lot_id==sauce_lot.id))==80


def test_production_units_atomic_rollback_and_expiry_hold(client):
    h,g,kg,ml,loc,item,recipe,receipt,batch=fixture(client)
    raw=item('RAW');out=item('PREP','semi_finished');receipt(raw,'2000')
    r=recipe('PREP-R',out,[{'ingredient_item_id':raw['id'],'quantity':'1000'}],yield_qty='500');b=batch(r,'500')
    body={'actual_output_quantity':'450','output_lot_number':'SYNTHETIC-PREP','manufactured_date':'2026-12-02','expiry_date':'2099-01-01',
          'materials':[{'item_id':raw['id'],'actual_quantity':'1','unit_id':kg['id']}]}
    invalid={**body,'materials':[{'item_id':raw['id'],'actual_quantity':'1','unit_id':ml['id']}]}
    assert client.post(f"/api/v1/production-batches/{b['id']}/execute",headers=h,json=invalid).status_code==409
    with SessionLocal() as db:assert db.query(InventoryLot).count()==0
    assert balances(client,h,loc)[raw['id']]==2000
    assert client.post(f"/api/v1/production-batches/{b['id']}/execute",headers=h,json={**body,'output_unit_id':ml['id']}).status_code==409
    assert balances(client,h,loc)[raw['id']]==2000
    success=client.post(f"/api/v1/production-batches/{b['id']}/execute",headers=h,json=body);assert success.status_code==200,success.text
    assert balances(client,h,loc)[raw['id']]==1000
    with SessionLocal() as db:
        lot=db.scalar(select(InventoryLot).where(InventoryLot.lot_number=='SYNTHETIC-PREP'));lot.status='quarantine';db.commit();lot_id=lot.id
    next_out=item('NEXT','semi_finished');next_r=recipe('NEXT-R',next_out,[{'ingredient_item_id':out['id'],'quantity':'10'}]);next_b=batch(next_r)
    attempt=client.post(f"/api/v1/production-batches/{next_b['id']}/execute",headers=h,json={'actual_output_quantity':'100','output_lot_number':'SYNTHETIC-NEXT','manufactured_date':'2026-12-02','expiry_date':'2099-01-01','materials':[{'item_id':out['id'],'actual_quantity':'10','lots':[{'lot_id':lot_id,'quantity':'10'}]}]})
    assert attempt.status_code==409 and 'quarantined' in attempt.text
    assert balances(client,h,loc)[out['id']]==450


def test_coproduct_allocation_reversal_and_replay(client):
    h,g,kg,ml,loc,item,recipe,receipt,batch=fixture(client)
    raw=item('BACON-RAW');bacon=item('BACON','semi_finished');fat=item('FAT','semi_finished');receipt(raw,'100','2')
    r=recipe('BACON-BATCH',bacon,[{'ingredient_item_id':raw['id'],'quantity':'100'}],yield_qty='70',
             co_products=[{'item_id':fat['id'],'cost_share':'0.2','allocation_evidence':'Synthetic measured allocation for test only'}])
    b=batch(r,'70');body={'actual_output_quantity':'70','output_lot_number':'SYNTHETIC-BACON','manufactured_date':'2026-12-02','expiry_date':'2099-01-01',
        'materials':[{'item_id':raw['id'],'actual_quantity':'100'}],
        'co_products':[{'item_id':fat['id'],'quantity':'20','lot_number':'SYNTHETIC-FAT','manufactured_date':'2026-12-02','expiry_date':'2099-01-01'}]}
    done=client.post(f"/api/v1/production-batches/{b['id']}/execute",headers=h,json=body);assert done.status_code==200,done.text
    assert sum(Decimal(o['allocated_cost']) for o in done.json()['variance']['outputs'])==200
    reverse={'reason':'Synthetic recording error verified before physical processing','physical_recording_error_verified':True}
    result=client.post(f"/api/v1/production-batches/{b['id']}/reverse",headers=h,json=reverse);assert result.status_code==200,result.text
    assert client.post(f"/api/v1/production-batches/{b['id']}/reverse",headers=h,json=reverse).json()['batch']['reversal_document_id']==result.json()['batch']['reversal_document_id']
    assert balances(client,h,loc)[raw['id']]==100 and balances(client,h,loc)[bacon['id']]==balances(client,h,loc)[fat['id']]==0


def test_hold_inheritance_and_control_trial_output_isolation(client):
    h,g,kg,ml,loc,item,recipe,receipt,batch=fixture(client)
    raw=item('RAW');out=item('CONTROL','semi_finished')
    control=recipe('ACTUAL',out,[{'ingredient_item_id':raw['id'],'quantity':'1'}],formulation_role='control')
    blocked=client.post('/api/v1/recipes',headers=h,json={'code':'TRIAL','name':'Trial','output_item_id':out['id'],'formulation_role':'trial','yield_quantity':'100','lines':[{'ingredient_item_id':raw['id'],'quantity':'2'}]})
    assert blocked.status_code==422 and 'separate physical' in blocked.text
    trial=item('TRIAL-OUTPUT','semi_finished');held=recipe('HELD',trial,[{'ingredient_item_id':raw['id'],'quantity':'1'}],formulation_role='trial',release_blockers=['HOLD_FORMULA'])
    revised=client.post(f"/api/v1/recipes/{held['id']}/revise",headers=h,json={'yield_quantity':'99','lines':[{'ingredient_item_id':raw['id'],'quantity':'1'}]})
    assert revised.status_code==201,revised.text
    revision_id=revised.json()['recipe']['id']
    assert client.post(f'/api/v1/recipes/{revision_id}/approve',headers=second_owner(client)).status_code==422
    assert client.post('/api/v1/production-batches',headers=h,json={'recipe_id':held['id'],'location_id':loc['id'],'planned_quantity':'100'}).status_code==409


def test_plan_nets_shared_stock_once_and_allergen_unknown_stays_visible(client):
    h,g,kg,ml,loc,item,recipe,receipt,batch=fixture(client)
    raw=item('RAW');semi=item('SEMI','semi_finished');menu=item('MENU','menu');receipt(raw,'1000');receipt(semi,'25')
    water=item('UTILITY','utility',False)
    production=recipe('SEMI-R',semi,[{'ingredient_item_id':raw['id'],'quantity':'100'},{'ingredient_item_id':water['id'],'quantity':'20'}],yield_qty='100')
    service=recipe('MENU-R',menu,[{'ingredient_item_id':semi['id'],'quantity':'10','component_recipe_id':production['id']}],yield_qty='1')
    plan=client.post(f"/api/v1/recipes/{service['id']}/material-plan",headers=h,json={'location_id':loc['id'],'target_output_quantity':'5'})
    assert plan.status_code==200,plan.text
    assert {r['item_id']:Decimal(r['quantity']) for r in plan.json()['existing_stock_used']}=={raw['id']:Decimal(25),semi['id']:Decimal(25)}
    assert plan.json()['net_requirements']==[]
    detail=client.get(f"/api/v1/recipes/{service['id']}/dependencies",headers=h,params={'location_id':loc['id']})
    assert detail.status_code==200 and not detail.json()['allergens']['verified_complete']
    assert balances(client,h,loc)[raw['id']]==1000 and balances(client,h,loc)[semi['id']]==25


def small_graph():
    return {'items':[{'item_id':'REVIEW-RAW','name':'Synthetic raw','kind':'RAW_PURCHASED','base_unit':'g'},
                     {'item_id':'REVIEW-PREP','name':'Synthetic prep','kind':'STOCKED_SEMI','base_unit':'g'}],
        'formulas':[{'formula_id':'SOURCE-V1','output_item_id':'REVIEW-PREP','source':'Synthetic test source',
                     'status':'DRAFT_TRIAL','import_allowed':'NO','yield_status':'MEASURE_OR_VERIFY'}],
        'inputs':[{'formula_id':'SOURCE-V1','input_item_id':'REVIEW-RAW','source_quantity':'100','quantity':'100',
                   'unit':'g','line_status':'DRAFT_EXACT_INPUT','input_kind':'RAW_PURCHASED'}], 'menu_variants':[]}


def test_verified_uuid_mapping_draft_traceability_and_atomic_retry(client):
    h,g,kg,ml,loc,item,recipe,receipt,batch=fixture(client)
    raw=item('RAW');prep=item('PREP','semi_finished')
    preview=client.post('/api/v1/material-graph/preview',headers=h,json={'graph':small_graph()});assert preview.status_code==201
    job=preview.json()['job_id']
    wrong=client.post(f'/api/v1/material-graph/{job}/mappings',headers=h,json={'review_key':'REVIEW-RAW','item_id':'REVIEW-RAW','verified_physical_product':True,'evidence':'Synthetic verified label'})
    assert wrong.status_code==422
    for key,actual in [('REVIEW-RAW',raw),('REVIEW-PREP',prep)]:
        r=client.post(f'/api/v1/material-graph/{job}/mappings',headers=h,json={'review_key':key,'item_id':actual['id'],'verified_physical_product':True,'evidence':'Synthetic verified product, base unit and form'})
        assert r.status_code==200,r.text
    body={'code':'SOURCE-DRAFT','measured_yield_quantity':'80','yield_evidence':'Synthetic measured output only','source_verified':True,
          'lines':[{'source_line_index':0,'include':True,'quantity_in_item_base_unit':'100','evidence':'Synthetic source and gram measurement'}]}
    created=client.post(f'/api/v1/material-graph/{job}/formulas/SOURCE-V1/draft',headers=h,json=body);assert created.status_code==201,created.text
    retry=client.post(f'/api/v1/material-graph/{job}/formulas/SOURCE-V1/draft',headers=h,json=body)
    assert retry.status_code==201 and retry.json()['recipe_id']==created.json()['recipe_id']
    with SessionLocal() as db:
        row=db.get(Recipe,created.json()['recipe_id']);assert row.status=='draft' and row.formulation_role=='trial'
        assert 'SOURCE-V1' in row.source_reference and 'SOURCE-DRAFT'==row.code
        assert db.query(StockDocument).count()==0
    assert client.post(f'/api/v1/material-graph/{job}/formulas/SOURCE-V1/draft',headers=h,json={**body,'measured_yield_quantity':'90'}).status_code==409


def test_stale_mapping_must_be_reverified_and_counter_cannot_review_graph(client):
    h,g,kg,ml,loc,item,recipe,receipt,batch=fixture(client);raw=item('RAW')
    job=client.post('/api/v1/material-graph/preview',headers=h,json={'graph':small_graph()}).json()['job_id']
    assert client.post(f'/api/v1/material-graph/{job}/mappings',headers=h,json={'review_key':'REVIEW-RAW','item_id':raw['id'],'verified_physical_product':True,'evidence':'Synthetic verified label'}).status_code==200
    assert client.patch(f"/api/v1/items/{raw['id']}",headers=h,json={'base_unit_id':ml['id']}).status_code==200
    review=client.get(f'/api/v1/material-graph/{job}',headers=h)
    assert next(r for r in review.json()['items'] if r['item_id']=='REVIEW-RAW')['mapping_status']=='STALE_MAPPING'
    password='synthetic-count-password'
    assert client.post('/api/v1/users',headers=h,json={'email':'count-r15@example.com','full_name':'Synthetic counter','password':password,'role':'counter','location_ids':[loc['id']]}).status_code==201
    login=client.post('/api/v1/auth/login',json={'email':'count-r15@example.com','password':password});login=complete_temporary_login(client,login,password);counter={'Authorization':f"Bearer {login.json()['access_token']}"}
    assert client.get(f'/api/v1/material-graph/{job}',headers=counter).status_code==403
    assert client.post('/api/v1/material-graph/preview',headers=counter,json={'graph':small_graph()}).status_code==403
    assert client.post('/api/v1/counts',headers=counter,json={'location_id':loc['id']}).status_code==201


@pytest.mark.parametrize('change',[{'quantity_in_item_base_unit':None},{'source_line_index':1}])
def test_source_draft_requires_every_measured_source_line(client,change):
    h,g,kg,ml,loc,item,recipe,receipt,batch=fixture(client);raw=item('RAW');prep=item('PREP','semi_finished')
    job=client.post('/api/v1/material-graph/preview',headers=h,json={'graph':small_graph()}).json()['job_id']
    for key,actual in [('REVIEW-RAW',raw),('REVIEW-PREP',prep)]:client.post(f'/api/v1/material-graph/{job}/mappings',headers=h,json={'review_key':key,'item_id':actual['id'],'verified_physical_product':True,'evidence':'Synthetic physical verification'})
    body={'code':'NO-UNITS','measured_yield_quantity':'80','yield_evidence':'Synthetic measured output','source_verified':True,
        'lines':[{'source_line_index':0,'include':True,'quantity_in_item_base_unit':'100','evidence':'Synthetic measurement',**change}]}
    r=client.post(f'/api/v1/material-graph/{job}/formulas/SOURCE-V1/draft',headers=h,json=body);assert r.status_code==422,r.text
    with SessionLocal() as db:assert db.query(Recipe).count()==0


def test_pos_size_duo_multiplier_and_modifier_replacement_issue_once(client):
    h,g,kg,ml,loc,item,recipe,receipt,batch=fixture(client)
    dough=item('DOUGH','semi_finished');default=item('DEFAULT-SAUCE','semi_finished');replacement=item('REPLACEMENT','semi_finished');meal=item('MEAL','menu')
    for stock in [dough,default,replacement]:receipt(stock,'1000')
    small=recipe('PIZZA-9',meal,[{'ingredient_item_id':dough['id'],'quantity':'150'},{'ingredient_item_id':default['id'],'quantity':'50'}],yield_qty='1')
    large=recipe('PIZZA-12',meal,[{'ingredient_item_id':dough['id'],'quantity':'260'},{'ingredient_item_id':default['id'],'quantity':'80'}],yield_qty='1')
    swapped=recipe('PIZZA-9-REPLACE',meal,[{'ingredient_item_id':dough['id'],'quantity':'150'},{'ingredient_item_id':replacement['id'],'quantity':'50'}],yield_qty='1')
    for sku,row,multiplier,modifiers in [('9',small,'1',{'sauce-swap':swapped['id']}),('12',large,'1',{}),('DUO',small,'2',{})]:
        mapping=client.post('/api/v1/pos-mappings',headers=h,json={'external_product_id':sku,'recipe_id':row['id'],'location_id':loc['id'],'quantity_multiplier':multiplier,'modifier_recipe_ids':modifiers})
        assert mapping.status_code==201,mapping.text
    body={'external_event_id':'R15-MOD','external_sale_id':'R15-MOD','event_type':'sale_completed','lines':[
        {'external_product_id':'9','quantity':'1','inventory_modifier_keys':['sauce-swap']},
        {'external_product_id':'12','quantity':'1'},{'external_product_id':'DUO','quantity':'1'}]}
    result=client.post('/api/v1/integrations/pos/events',headers=pos_auth(),json=body);assert result.status_code==201,result.text
    after=balances(client,h,loc)
    assert after[dough['id']]==290 and after[default['id']]==820 and after[replacement['id']]==950
    assert client.post('/api/v1/integrations/pos/events',headers=pos_auth(),json=body).json()['id']==result.json()['id']
    unknown={**body,'external_event_id':'BAD-MOD','external_sale_id':'BAD-MOD','lines':[{'external_product_id':'9','quantity':'1','inventory_modifier_keys':['unknown']}]}
    assert client.post('/api/v1/integrations/pos/events',headers=pos_auth(),json=unknown).status_code==422
    assert balances(client,h,loc)==after
    omitted={**unknown,'external_event_id':'MISSING-MOD','external_sale_id':'MISSING-MOD','lines':[{'external_product_id':'9','quantity':'1'}]}
    assert client.post('/api/v1/integrations/pos/events',headers=pos_auth(),json=omitted).status_code==422
    assert balances(client,h,loc)==after
    # Replacing a future route must preserve the already posted event and ledger.
    rows=client.get('/api/v1/pos-mappings',headers=h).json()
    mapping=next(r for r in rows if r['external_product_id']=='DUO')
    revision={'expected_recipe_id':small['id'],'recipe_id':large['id'],'quantity_multiplier':'1','reason':'Synthetic tested replacement for future orders'}
    changed=client.patch(f"/api/v1/pos-mappings/{mapping['id']}/recipe",headers=h,json=revision)
    assert changed.status_code==200,changed.text
    assert not changed.json()['historical_sales_reprocessed']
    assert client.patch(f"/api/v1/pos-mappings/{mapping['id']}/recipe",headers=h,json=revision).status_code==409
    assert balances(client,h,loc)==after
    assert client.post('/api/v1/integrations/pos/events',headers=pos_auth(),json=body).json()['id']==result.json()['id']
    assert balances(client,h,loc)==after


def test_lot_transfer_and_receipt_retry_preserve_both_ledgers(client):
    h,g,kg,ml,loc,item,recipe,receipt,batch=fixture(client);stock=item('LOT-RAW')
    other=client.post('/api/v1/locations',headers=h,json={'code':'STORAGE','name':'Synthetic second actual storage'}).json()
    lot=client.post('/api/v1/lots',headers=h,json={'item_id':stock['id'],'lot_number':'SYNTHETIC-RAW'}).json()
    body={'lot_id':lot['id'],'location_id':loc['id'],'quantity':'100','unit_cost':'2','transaction_type':'receipt','idempotency_key':'r15-lot-receipt'}
    first=client.post('/api/v1/lot-transactions',headers=h,json=body);assert first.status_code==201,first.text
    assert client.post('/api/v1/lot-transactions',headers=h,json=body).json()['lot_quantity']=='100.0000'
    transfer={'lot_id':lot['id'],'source_location_id':loc['id'],'destination_location_id':other['id'],'quantity':'40','idempotency_key':'r15-lot-transfer'}
    moved=client.post('/api/v1/lot-transfers',headers=h,json=transfer);assert moved.status_code==201,moved.text
    assert client.post('/api/v1/lot-transfers',headers=h,json=transfer).json()['document_id']==moved.json()['document_id']
    assert balances(client,h,loc)[stock['id']]==60 and balances(client,h,other)[stock['id']]==40
    assert client.post('/api/v1/stock/issues',headers=h,json={'location_id':loc['id'],'lines':[{'item_id':stock['id'],'quantity':'10'}]}).status_code==409
    with SessionLocal() as db:
        assert sum(db.scalars(select(LotBalance.quantity).where(LotBalance.lot_id==lot['id'])).all())==100


def test_actual_usage_partial_batch_and_frozen_record_survive_cost_changes(client):
    h,g,kg,ml,loc,item,recipe,receipt,batch=fixture(client);raw=item('RAW');prep=item('PREP','semi_finished');receipt(raw,'1000','2')
    r=recipe('HALF-BATCH',prep,[{'ingredient_item_id':raw['id'],'quantity':'100'}],yield_qty='100');b=batch(r,'50')
    done=client.post(f"/api/v1/production-batches/{b['id']}/execute",headers=h,json={'actual_output_quantity':'45','output_lot_number':'SYNTHETIC-HALF','manufactured_date':'2026-12-02','expiry_date':'2099-01-01','materials':[{'item_id':raw['id'],'actual_quantity':'55'}]})
    assert done.status_code==200,done.text
    assert Decimal(done.json()['variance']['materials'][0]['planned_quantity'])==50
    assert Decimal(done.json()['variance']['total_actual_cost'])==110
    receipt(raw,'1000','10')
    history=client.get(f"/api/v1/production-batches/{b['id']}/execution-detail",headers=h)
    assert history.status_code==200 and Decimal(history.json()['batch']['execution_details']['total_actual_cost'])==110
    assert Decimal(history.json()['materials'][0]['unit_cost'])==2


def test_postgres_matching_concurrent_execution_posts_one_document(client):
    from app.db.session import engine
    if engine.dialect.name!='postgresql':pytest.skip('PostgreSQL row-lock regression')
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier
    h,g,kg,ml,loc,item,recipe,receipt,batch=fixture(client);raw=item('RAW');out=item('OUT');receipt(raw)
    r=recipe('CONCURRENT',out,[{'ingredient_item_id':raw['id'],'quantity':'100'}]);b=batch(r)
    body={'actual_output_quantity':'95','materials':[{'item_id':raw['id'],'actual_quantity':'100'}]};barrier=Barrier(2)
    def execute():
        barrier.wait(timeout=10)
        return client.post(f"/api/v1/production-batches/{b['id']}/execute",headers=h,json=body)
    with ThreadPoolExecutor(max_workers=2) as pool:results=list(pool.map(lambda _:execute(),range(2)))
    assert [r.status_code for r in results]==[200,200]
    assert len({r.json()['execution']['batch']['stock_document_id'] for r in results})==1
    assert balances(client,h,loc)[raw['id']]==900


def test_physical_observations_preserve_zero_unknown_and_prepared_form_without_posting(client):
    h,g,kg,ml,loc,item,recipe,receipt,batch=fixture(client)
    user=client.post('/api/v1/users',headers=h,json={'email':'observe@example.com','full_name':'Synthetic physical counter',
        'password':'synthetic-observation-password','role':'counter','location_ids':[loc['id']]});assert user.status_code==201
    login=client.post('/api/v1/auth/login',json={'email':'observe@example.com','password':'synthetic-observation-password'})
    login=complete_temporary_login(client,login,'synthetic-observation-password')
    counter={'Authorization':f"Bearer {login.json()['access_token']}"}
    count=client.post('/api/v1/counts',headers=counter,json={'location_id':loc['id']}).json()
    base={'item_name':'Synthetic prepared stock','category':'Kitchen preparation','brand_pack':'Actual test label','observed_unit':'g','count_note':'Synthetic physical shelf observation'}
    for key,quantity,form in [('zero','0','Prepared: cooked'),('unknown',None,'Purchased / raw')]:
        body={**base,'request_key':key,'physical_observation':{'quantity':quantity,'stock_form':form,'batch_label':'CONTROL-SYNTHETIC','lot_number':'TEST-LOT','expiry_date':None}}
        posted=client.post(f"/api/v1/counts/{count['id']}/exceptions",headers=counter,json=body);assert posted.status_code==201,posted.text
        replay=client.post(f"/api/v1/counts/{count['id']}/exceptions",headers=counter,json=body);assert replay.status_code==201
    detail=client.get(f"/api/v1/counts/{count['id']}/detail",headers=counter).json()
    observed=[row['physical_observation'] for row in detail['exceptions']]
    assert any(row['quantity']=='0' and row['stock_form']=='Prepared: cooked' for row in observed)
    assert any(row['quantity'] is None and row['stock_form']=='Purchased / raw' for row in observed)
    assert 'average_cost' not in json.dumps(detail) and len(observed)==2
    with SessionLocal() as db:assert db.query(StockDocument).count()==db.query(Item).count()==0


def test_new_formulas_require_independent_owner_release_even_for_legacy_api_clients(client):
    h,g,kg,ml,loc,item,recipe,receipt,batch=fixture(client);raw=item('RAW');out=item('OUT')
    created=client.post('/api/v1/recipes',headers=h,json={'code':'OWNER-RELEASE','name':'Synthetic release test',
        'output_item_id':out['id'],'yield_quantity':'100','requires_owner_approval':False,
        'lines':[{'ingredient_item_id':raw['id'],'quantity':'100'}]})
    assert created.status_code==201 and created.json()['requires_owner_approval'] is True
    manager=client.post('/api/v1/users',headers=h,json={'email':'release-manager@example.com','full_name':'Synthetic manager',
        'password':'synthetic-manager-password','role':'inventory_manager','location_ids':[loc['id']]});assert manager.status_code==201
    login=client.post('/api/v1/auth/login',json={'email':'release-manager@example.com','password':'synthetic-manager-password'})
    login=complete_temporary_login(client,login,'synthetic-manager-password')
    manager_headers={'Authorization':f"Bearer {login.json()['access_token']}"}
    url=f"/api/v1/recipes/{created.json()['id']}/approve"
    assert client.post(url,headers=manager_headers).status_code==403
    assert client.post(url,headers=h).status_code==409
    assert client.post(url,headers=second_owner(client)).status_code==200


def test_reference_only_candidate_does_not_force_duplicate_physical_stock(client):
    h=auth(client)
    created=client.post('/api/v1/material-graph/preview',headers=h,json={'graph':small_graph()})
    job=created.json()['job_id']
    result=client.post(f'/api/v1/material-graph/{job}/dispositions',headers=h,json={'review_key':'REVIEW-PREP',
        'disposition':'reference_only','reason':'Synthetic reference shares the actual preparation; no second stock SKU','confirmed':True})
    assert result.status_code==200,result.text
    assert result.json()['summary']['excluded_or_reference_candidates']==1
    row=next(r for r in result.json()['items'] if r['item_id']=='REVIEW-PREP')
    assert row['review_disposition']=='reference_only' and row['mapped_item_id'] is None
    with SessionLocal() as db:assert db.query(Item).count()==db.query(StockDocument).count()==0


@pytest.mark.parametrize('missing',['quantity','average_cost'])
def test_opening_csv_cannot_invent_unknown_quantity_or_cost(client,missing):
    h=auth(client)
    row={'sku':'SYNTHETIC','location':'SYNTHETIC','quantity':'1','average_cost':'2'};row[missing]=''
    body='sku,location,quantity,average_cost\n'+','.join(row.values())+'\n'
    response=client.post('/api/v1/migration/imports/opening_balances/validate',headers=h,files={'file':('synthetic.csv',body,'text/csv')})
    assert response.status_code==201,response.text
    assert response.json()['status']=='invalid' and 'blank means unknown' in response.json()['errors'][0]['error']
    with SessionLocal() as db:assert db.query(StockDocument).count()==0
