from decimal import Decimal
import io
import pytest
from app.db.session import SessionLocal
from app.models.inventory import CountLine, StockDocument, StockMovement
from app.models.inventory_operations import LotBalance
from test_guided_counts import auth_headers, counter_headers, seed_count_context


def context(client):
    owner=auth_headers(client)
    location,item=seed_count_context(client,owner)
    counter=counter_headers(client)
    created=client.post('/api/v1/counts',headers=counter,json={
        'location_id':location['id'],'blind_count':False,'approval_threshold':1000})
    assert created.status_code==201,created.text
    return owner,counter,location,item,created.json()['id']


def test_counter_cannot_opt_out_of_blind_count_and_units_are_safe(client):
    owner,counter,location,item,cid=context(client)
    data=client.get(f'/api/v1/counts/{cid}/detail',headers=counter).json()
    assert data['blind_count'] is True
    line=data['lines'][0]
    assert line['base_unit_code']=='EA'
    assert line['system_quantity'] is None and line['live_quantity'] is None
    assert not any('cost' in key for key in line)
    # Even a visible count created by a manager cannot expose expected stock.
    visible=client.post('/api/v1/counts',headers=owner,json={'location_id':location['id'],'blind_count':False}).json()
    assert client.get(f"/api/v1/counts/{visible['id']}/detail",headers=counter).json()['lines'][0]['live_quantity'] is None


def test_zero_clear_resume_and_stale_operator_save(client):
    owner,counter,location,item,cid=context(client)
    url=f'/api/v1/counts/{cid}/entries'
    assert client.put(url,headers=counter,json={'lines':[{'item_id':item['id'],'counted_quantity':'0','previous_quantity':None}]}).status_code==200
    assert client.get(f'/api/v1/counts/{cid}/detail',headers=counter).json()['progress']['counted_lines']==1
    stale=client.put(url,headers=counter,json={'lines':[{'item_id':item['id'],'counted_quantity':'3','previous_quantity':None}]})
    assert stale.status_code==409
    clear=client.put(url,headers=counter,json={'lines':[{'item_id':item['id'],'counted_quantity':None,'previous_quantity':'0'}]})
    assert clear.status_code==200 and clear.json()['progress']['counted_lines']==0
    assert client.post(f'/api/v1/counts/{cid}/submit',headers=counter).status_code==422
    with SessionLocal() as db:
        assert db.query(StockDocument).filter(StockDocument.document_type=='count_adjustment').count()==0


@pytest.mark.parametrize('value',['-1','0.00001','NaN','Infinity','100000000000000'])
def test_invalid_count_quantities_rejected_without_rounding(client,value):
    owner,counter,location,item,cid=context(client)
    result=client.put(f'/api/v1/counts/{cid}/entries',headers=counter,json={'lines':[{'item_id':item['id'],'counted_quantity':value}]})
    assert result.status_code==422,result.text


def test_pack_metric_components_and_unverified_density(client):
    owner=auth_headers(client)
    category=client.post('/api/v1/categories',headers=owner,json={'name':'Measured ingredients'}).json()
    units={code:client.post('/api/v1/units',headers=owner,json={'code':code,'name':code,'precision':4}).json()['id'] for code in ('G','KG','ML','PORTION')}
    location=client.post('/api/v1/locations',headers=owner,json={'code':'MEASURE','name':'Measured freezer'}).json()
    item=client.post('/api/v1/items',headers=owner,json={'sku':'MEASURE-1','name':'Measured ingredient','category_id':category['id'],'base_unit_id':units['G']}).json()
    for code,factor in [('PORTION','250'),('ML','1')]:
        assert client.post(f"/api/v1/items/{item['id']}/conversions",headers=owner,json={'from_unit_id':units[code],'to_unit_id':units['G'],'multiplier':factor}).status_code==201
    cid=client.post('/api/v1/counts',headers=owner,json={'location_id':location['id']}).json()['id']
    detail=client.get(f'/api/v1/counts/{cid}/detail',headers=owner).json()
    assert units['ML'] not in {choice['unit_id'] for choice in detail['lines'][0]['unit_choices']}
    url=f'/api/v1/counts/{cid}/entries'
    result=client.put(url,headers=owner,json={'lines':[{'item_id':item['id'],'components':[{'unit_id':units['KG'],'quantity':'1'},{'unit_id':units['G'],'quantity':'250'}]}]})
    assert result.status_code==200 and Decimal(result.json()['lines'][0]['counted_quantity'])==Decimal('1250')
    result=client.put(url,headers=owner,json={'lines':[{'item_id':item['id'],'components':[{'unit_id':units['PORTION'],'quantity':'6'}]}]})
    assert Decimal(result.json()['lines'][0]['counted_quantity'])==Decimal('1500')
    assert client.put(url,headers=owner,json={'lines':[{'item_id':item['id'],'components':[{'unit_id':units['ML'],'quantity':'10'}]}]}).status_code==422


def test_observation_dedup_blocks_submission_and_resolution_requires_recount(client):
    owner,counter,location,item,cid=context(client)
    body={'request_key':'observation-one','item_name':'Unknown seasoning','category':'Seasonings','brand_pack':'Actual pack label','observed_unit':'sachet','count_note':'2 unopened packs; pack weight needs checking'}
    url=f'/api/v1/counts/{cid}/exceptions'
    result=client.post(url,headers=counter,json=body)
    assert result.status_code==201,result.text
    assert client.post(url,headers=counter,json=body).status_code==201
    assert len(client.get(f'/api/v1/counts/{cid}/detail',headers=counter).json()['exceptions'])==1
    assert client.post(url,headers=counter,json={**body,'count_note':'different'}).status_code==409
    client.put(f'/api/v1/counts/{cid}/entries',headers=counter,json={'lines':[{'item_id':item['id'],'counted_quantity':'5'}]})
    assert client.post(f'/api/v1/counts/{cid}/submit',headers=counter).status_code==409
    eid=result.json()['exceptions'][0]['id']
    resolve=f'{url}/{eid}/resolve'
    assert client.post(resolve,headers=counter,json={'item_id':item['id'],'reason':'checked label'}).status_code==403
    resolved=client.post(resolve,headers=owner,json={'item_id':item['id'],'reason':'checked label and stable SKU; recount total'})
    assert resolved.status_code==200,resolved.text
    assert resolved.json()['lines'][0]['counted_quantity'] is None
    assert client.post(f'/api/v1/counts/{cid}/submit',headers=counter).status_code==422


def test_entry_operator_cannot_approve_and_duplicate_post_creates_one_document(client):
    owner,counter,location,item,cid=context(client)
    url=f'/api/v1/counts/{cid}'
    client.put(url+'/entries',headers=owner,json={'lines':[{'item_id':item['id'],'counted_quantity':'4'}]})
    assert client.post(url+'/submit',headers=counter).json()['status']=='pending_approval'
    assert client.post(url+'/approve-guided',headers=owner).status_code==409
    from test_count_approval_authorization import headers_for
    from app.models.user import User
    from app.core.security import hash_password
    with SessionLocal() as db:
        db.add(User(email='reviewer@example.com',full_name='Fixture reviewer',role='inventory_manager',password_hash=hash_password('password123')))
        db.commit()
    reviewer=headers_for(client,'reviewer@example.com')
    approved=client.post(url+'/approve-guided',headers=reviewer)
    assert approved.status_code==200,approved.text
    document=approved.json()['posted_document_id']
    assert client.post(url+'/approve-guided',headers=reviewer).json()['posted_document_id']==document
    assert client.post(url+'/submit',headers=counter).json()['lines'][0]['system_quantity'] is None
    with SessionLocal() as db:
        assert db.query(StockMovement).filter(StockMovement.document_id==document).count()==1


@pytest.mark.parametrize('workflow',['guided','legacy'])
def test_lot_variance_cannot_desynchronize_lot_and_stock_ledger(client,workflow):
    owner,counter,location,item,cid=context(client)
    lot=client.post('/api/v1/lots',headers=owner,json={'item_id':item['id'],'lot_number':'ACTUAL-FIXTURE','expiry_date':'2027-01-01'}).json()
    with SessionLocal() as db:
        db.add(LotBalance(lot_id=lot['id'],location_id=location['id'],quantity=Decimal('5')))
        db.commit()
    lines=[{'item_id':item['id'],'counted_quantity':'4'}]
    if workflow=='guided':
        client.put(f'/api/v1/counts/{cid}/entries',headers=counter,json={'lines':lines})
        result=client.post(f'/api/v1/counts/{cid}/submit',headers=counter)
    else:
        result=client.post(f'/api/v1/counts/{cid}/post',headers=counter,json={'lines':lines})
    assert result.status_code==409 and 'lot' in result.json()['detail'].lower()


def validate(client,headers,content):
    return client.post('/api/v1/migration/imports/items/validate',headers=headers,files={'file':('catalogue.csv',io.BytesIO(content.encode()),'text/csv')})


def test_catalogue_import_preserves_ids_units_costs_and_rejects_ambiguous_names(client):
    owner,counter,location,item,cid=context(client)
    content=f"sku,name,category,unit\n{item['sku']},{item['name']},Count goods,EA\n"
    first=validate(client,owner,content).json()
    assert first['summary']['preview'][0]['item_id']==item['id']
    for _ in range(2):
        job=validate(client,owner,content).json()
        assert client.post(f"/api/v1/migration/imports/{job['job_id']}/apply",headers=owner).status_code==200
    result=next(row for row in client.get('/api/v1/items',headers=owner).json() if row['id']==item['id'])
    assert result['id']==item['id'] and Decimal(result['standard_cost'])==10
    for bad in (content.replace(',EA',',KG'),content.replace(item['sku'],'NEW-DUPLICATE'),content.replace(item['sku'],'REVIEW-001')):
        assert validate(client,owner,bad).json()['status']=='invalid'


def test_unknown_import_cost_is_distinct_from_explicit_zero(client):
    owner=auth_headers(client)
    unknown=validate(client,owner,'sku,name,category,unit,standard_cost\nNEW-UNKNOWN,Unpriced ingredient,Food,G,\n').json()
    assert unknown['status']=='invalid' and 'unknown' in unknown['errors'][0]['error']
    explicit=validate(client,owner,'sku,name,category,unit,standard_cost\nNEW-ZERO,Verified zero-cost item,Food,G,0\n').json()
    assert explicit['status']=='validated'
    assert explicit['summary']['preview'][0]['standard_cost']=='0'
    assert client.post('/api/v1/imports/items.csv',headers=owner,files={'file':('old.csv',b'sku,name\nX,Item\n','text/csv')}).status_code==422


def test_counter_resaving_does_not_erase_a_supervisors_entry_attribution(client):
    owner,counter,location,item,cid=context(client)
    body={'lines':[{'item_id':item['id'],'counted_quantity':'4'}]}
    assert client.put(f'/api/v1/counts/{cid}/entries',headers=owner,json=body).status_code==200
    assert client.put(f'/api/v1/counts/{cid}/entries',headers=counter,json=body).status_code==200
    assert client.post(f'/api/v1/counts/{cid}/submit',headers=counter).json()['status']=='pending_approval'
    assert client.post(f'/api/v1/counts/{cid}/approve-guided',headers=owner).status_code==409
