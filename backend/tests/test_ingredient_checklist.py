from password_helpers import complete_temporary_login
"""Empty-catalogue staff stocktake, with no invented Items, units or stock."""
from collections import Counter
from hashlib import sha256
import json
from pathlib import Path
from sqlalchemy import select
from app.db.session import SessionLocal
from app.models.inventory import CountException, Item, StockDocument, StockMovement
from app.models.production import Recipe, PosProductMapping
from app.models.pass6 import OperationalAccessScope
from test_guided_counts import auth_headers


def context(client):
    owner = auth_headers(client)
    location = client.post('/api/v1/locations', headers=owner, json={'code': 'CHECKLIST', 'name': 'Synthetic actual stock area'}).json()
    body = {'email': 'checklist-counter@example.com', 'full_name': 'Synthetic checklist counter', 'password': 'synthetic-checklist-password', 'role': 'counter', 'location_ids': [location['id']]}
    created = client.post('/api/v1/users', headers=owner, json=body)
    assert created.status_code == 201, created.text
    token = complete_temporary_login(client,client.post('/api/v1/auth/login', json={'email': body['email'], 'password': body['password']}),body['password']).json()['access_token']
    counter = {'Authorization': 'Bearer ' + token}
    count = client.post('/api/v1/counts', headers=counter, json={'location_id': location['id']}).json()
    return owner, counter, location, count['id'], created.json()['id']


def observation(catalogue, key, quantity='0'):
    row = next(r for r in catalogue['rows'] if r['review_key'] == key)
    return {'request_key': 'synthetic-' + key, 'item_name': row['name'], 'category': row['category'],
            'brand_pack': 'Synthetic label observed on site', 'observed_unit': 'kg',
            'count_note': 'Shelf/area: synthetic shelf. No real quantities.',
            'physical_observation': {'review_key': key, 'catalogue_sha256': catalogue['sha256'],
                'quantity': quantity, 'stock_form': 'Purchased / raw', 'batch_label': None, 'lot_number': None, 'expiry_date': None}}


def test_counter_sees_complete_count_only_names_before_any_items_or_recipes_exist(client):
    owner, counter, location, cid, user_id = context(client)
    response = client.get('/api/v1/counts/ingredient-checklist', headers=counter)
    assert response.status_code == 200, response.text
    catalogue = response.json()
    assert catalogue['total'] == 353
    assert catalogue['counts'] == {'RAW_PURCHASED': 222, 'STOCKED_SEMI': 125, 'PACKAGING': 6}
    assert len({r['review_key'] for r in catalogue['rows']}) == 353
    assert any(r['name'] == 'Fresh garlic' for r in catalogue['rows'])
    assert any(r['name'] == 'Roasted garlic paste' for r in catalogue['rows'])
    assert all(set(r) == {'review_key', 'name', 'kind', 'category', 'count_default'} for r in catalogue['rows'])
    defaults = {r['review_key']: r['count_default'] for r in catalogue['rows']}
    assert Counter(defaults.values()) == {'weight': 172, 'pieces': 24, 'pack_ml': 30, 'pack_g': 125, 'label': 2}
    assert [defaults[k] for k in ('RM-036', 'RM-037', 'RM-041', 'RM-066', 'RM-078', 'RM-080', 'OBS-D06-04')] == ['weight', 'weight', 'weight', 'pack_ml', 'pieces', 'pack_g', 'pieces']
    # No canonical units, expected quantities, costs or formula details leak.
    for field in ['yield_quantity', 'unit_cost', 'formula_id', 'source_quantity', 'base_unit']:
        assert field not in response.text
    assert client.get('/api/v1/items', headers=counter).status_code == 403
    with SessionLocal() as db:
        assert db.query(Item).count() == db.query(Recipe).count() == db.query(StockDocument).count() == 0
        for row in db.scalars(select(OperationalAccessScope).where(OperationalAccessScope.user_id == user_id)):
            row.is_active = False
        db.commit()
    assert client.get('/api/v1/counts/ingredient-checklist', headers=counter).status_code == 403


def test_checklist_zero_unknown_retry_and_invalid_reference_remain_observations(client):
    owner, counter, location, cid, user_id = context(client)
    catalogue = client.get('/api/v1/counts/ingredient-checklist', headers=counter).json()
    body = observation(catalogue, 'RM-036')
    url = f'/api/v1/counts/{cid}/exceptions'
    first = client.post(url, headers=counter, json=body)
    assert first.status_code == 201, first.text
    assert client.post(url, headers=counter, json=body).status_code == 201
    unknown = observation(catalogue, 'M-GAR-01', None)
    unknown['physical_observation']['stock_form'] = 'Prepared: sauce or mixture'
    assert client.post(url, headers=counter, json=unknown).status_code == 201
    bad = {**body, 'request_key': 'bad-source', 'physical_observation': {**body['physical_observation'], 'catalogue_sha256': '0' * 64}}
    assert client.post(url, headers=counter, json=bad).status_code == 422
    bad['physical_observation']['catalogue_sha256'] = catalogue['sha256']
    bad['physical_observation']['review_key'] = 'A01'  # Menu reference is not a physical-stock candidate.
    assert client.post(url, headers=counter, json=bad).status_code == 422
    detail = client.get(f'/api/v1/counts/{cid}/detail', headers=counter).json()
    assert len(detail['exceptions']) == 2
    values = {r['physical_observation']['review_key']: r['physical_observation']['quantity'] for r in detail['exceptions']}
    assert values == {'RM-036': '0', 'M-GAR-01': None}
    assert not detail['lines']
    with SessionLocal() as db:
        assert db.query(CountException).count() == 2
        assert db.query(Item).count() == db.query(StockMovement).count() == db.query(Recipe).count() == db.query(PosProductMapping).count() == 0


def test_handoff_is_retry_safe_locks_entries_and_owner_mapping_requires_recount(client):
    owner, counter, location, cid, user_id = context(client)
    base = f'/api/v1/counts/{cid}'
    assert client.post(base + '/handoff-observations', headers=counter).status_code == 422
    catalogue = client.get('/api/v1/counts/ingredient-checklist', headers=counter).json()
    body = observation(catalogue, 'RM-036', '1.25')
    first = client.post(base + '/exceptions', headers=counter, json=body)
    eid = first.json()['exceptions'][0]['id']
    handed = client.post(base + '/handoff-observations', headers=counter)
    assert handed.status_code == 200 and handed.json()['status'] == 'survey_review'
    assert handed.json()['posted_document_id'] is None
    assert client.post(base + '/handoff-observations', headers=counter).json()['status'] == 'survey_review'
    assert client.post(base + '/exceptions', headers=counter, json=body).status_code == 201  # Matching network retry.
    assert client.post(base + '/exceptions', headers=counter, json={**body, 'request_key': 'new-after-handoff'}).status_code == 409
    assert client.post(base + '/submit', headers=counter).status_code == 409
    assert client.post(base + '/post', headers=counter, json={'lines': []}).status_code in {409, 422}
    assert client.post(base + '/approve-guided', headers=owner).status_code == 409
    assert client.post(base + '/return-survey', headers=counter, json={'reason': 'Not allowed'}).status_code == 403
    category = client.post('/api/v1/categories', headers=owner, json={'name': 'Synthetic verified product'}).json()
    unit = client.post('/api/v1/units', headers=owner, json={'code': 'G', 'name': 'Gram'}).json()
    item = client.post('/api/v1/items', headers=owner, json={'sku': 'SYNTHETIC-VERIFIED-GARLIC', 'name': 'Synthetic verified garlic', 'category_id': category['id'], 'base_unit_id': unit['id'], 'standard_cost': '1'}).json()
    mapped = client.post(base + f'/exceptions/{eid}/resolve', headers=owner, json={'item_id': item['id'], 'reason': 'Synthetic physical label verified; weigh again in grams'})
    assert mapped.status_code == 200, mapped.text
    assert mapped.json()['lines'][0]['counted_quantity'] is None  # 1.25 kg is never copied as grams.
    returned = client.post(base + '/return-survey', headers=owner, json={'reason': 'Synthetic verified item: recount in grams'})
    assert returned.status_code == 200 and returned.json()['status'] == 'open'
    assert 'Synthetic verified item: recount in grams' in returned.json()['notes']
    assert client.post(base + '/submit', headers=counter).status_code == 422
    with SessionLocal() as db:
        assert db.query(StockDocument).count() == db.query(StockMovement).count() == 0


def test_checklist_handoff_is_location_scoped(client):
    owner, counter, location, cid, user_id = context(client)
    other = client.post('/api/v1/locations', headers=owner, json={'code': 'OTHER-CHECKLIST', 'name': 'Synthetic other area'}).json()
    foreign = client.post('/api/v1/counts', headers=owner, json={'location_id': other['id']}).json()['id']
    assert client.post(f'/api/v1/counts/{foreign}/handoff-observations', headers=counter).status_code == 403


def test_owner_who_entered_observation_cannot_approve_its_later_stock_count(client):
    owner, counter, location, cid, user_id = context(client)
    catalogue = client.get('/api/v1/counts/ingredient-checklist', headers=counter).json()
    body = observation(catalogue, 'RM-036', '1')
    posted = client.post(f'/api/v1/counts/{cid}/exceptions', headers=owner, json=body)
    eid = posted.json()['exceptions'][0]['id']
    category = client.post('/api/v1/categories', headers=owner, json={'name': 'Synthetic goods'}).json()
    unit = client.post('/api/v1/units', headers=owner, json={'code': 'G', 'name': 'Gram'}).json()
    item = client.post('/api/v1/items', headers=owner, json={'sku': 'SYNTHETIC-OPERATOR', 'name': 'Synthetic verified product', 'category_id': category['id'], 'base_unit_id': unit['id'], 'standard_cost': '1'}).json()
    assert client.post(f'/api/v1/counts/{cid}/exceptions/{eid}/resolve', headers=owner, json={'item_id': item['id'], 'reason': 'Synthetic identity verified before explicit recount'}).status_code == 200
    assert client.put(f'/api/v1/counts/{cid}/entries', headers=counter, json={'lines': [{'item_id': item['id'], 'counted_quantity': '1'}]}).status_code == 200
    assert client.post(f'/api/v1/counts/{cid}/submit', headers=counter).json()['status'] == 'pending_approval'
    rejected = client.post(f'/api/v1/counts/{cid}/approve-guided', headers=owner)
    assert rejected.status_code == 409 and 'entry operator' in rejected.text
    with SessionLocal() as db:
        assert db.query(StockDocument).count() == 0


def test_trial_names_only_accept_updated_reference_and_old_r15_remains_valid(client):
    _, counter, _, cid, _ = context(client)
    catalogue = client.get('/api/v1/counts/ingredient-checklist', headers=counter).json()
    original = Path(__file__).resolve().parents[2] / 'docs/r15/source/inventory_graph.json'
    old_digest = sha256(original.read_bytes()).hexdigest()
    assert catalogue['version'] == 'R15+DEC06+COUNT-MODES' and catalogue['sha256'] != old_digest
    new_rows = [row for row in catalogue['rows'] if row['review_key'].startswith('OBS-D06-')]
    assert [row['review_key'] for row in new_rows] == [f'OBS-D06-{i:02}' for i in range(1, 10)]
    assert Counter(row['category'] for row in new_rows) == {
        'Flour & grains': 1, 'Produce': 3, 'Dairy & eggs': 3, 'Sauces & oils': 2
    }
    assert [row['name'] for row in new_rows] == [
        'Dry pancit canton noodles', 'Cabbage', 'Cauliflower', 'Lakatan bananas',
        'Chocolate ice cream', 'Strawberry ice cream', 'Chocolate syrup',
        'Strawberry dessert sauce', 'Whipped cream / topping (verify actual product)',
    ]
    path = f'/api/v1/counts/{cid}/exceptions'
    old_observation = observation(catalogue, 'RM-036')
    old_observation['physical_observation']['catalogue_sha256'] = old_digest
    assert client.post(path, headers=counter, json=old_observation).status_code == 201
    new_observation = observation(catalogue, 'OBS-D06-01')
    fresh_digest = new_observation['physical_observation']['catalogue_sha256']
    new_observation['physical_observation']['catalogue_sha256'] = old_digest
    assert client.post(path, headers=counter, json=new_observation).status_code == 422
    new_observation['physical_observation']['catalogue_sha256'] = fresh_digest
    assert client.post(path, headers=counter, json=new_observation).status_code == 201
    with SessionLocal() as db:
        assert db.query(CountException).count() == 2
        assert db.query(Item).count() == db.query(Recipe).count() == db.query(StockMovement).count() == 0

def test_prior_kitchen_reference_accepts_existing_observations_without_guessing_units():
    from app.services.count_checklist import _checklist_data, verify_checklist_reference
    catalogue, original_digest, _, prior_digest = _checklist_data()
    assert len({original_digest, prior_digest, catalogue["sha256"]}) == 3
    verify_checklist_reference("RM-066", prior_digest)
    verify_checklist_reference("OBS-D06-09", prior_digest)


def test_each_observation_keeps_its_original_save_time_on_retry(client):
    from datetime import datetime, timezone

    owner, counter, location, cid, user_id = context(client)
    catalogue = client.get('/api/v1/counts/ingredient-checklist', headers=counter).json()
    url = f'/api/v1/counts/{cid}/exceptions'
    before = datetime.now(timezone.utc)
    body = observation(catalogue, 'RM-036')
    first = client.post(url, headers=counter, json=body)
    assert first.status_code == 201, first.text
    online = first.json()['exceptions'][0]
    assert before <= datetime.fromisoformat(online['saved_at']) <= datetime.now(timezone.utc)
    assert 'captured_at' not in online['physical_observation']
    retried = client.post(url, headers=counter, json=body).json()['exceptions'][0]
    assert retried['saved_at'] == online['saved_at']
    offline = observation(catalogue, 'M-GAR-01', '1.25')
    offline['offline_actor_id'] = user_id
    offline['physical_observation']['captured_at'] = '2026-12-16T10:34:00+08:00'
    response = client.post(url, headers=counter, json=offline)
    assert response.status_code == 201, response.text
    entry = next(row for row in response.json()['exceptions'] if row['id'] != online['id'])
    assert datetime.fromisoformat(entry['physical_observation']['captured_at']) == datetime.fromisoformat('2026-12-16T02:34:00+00:00')
    assert datetime.fromisoformat(entry['saved_at']) >= before
