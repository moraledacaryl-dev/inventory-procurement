from password_helpers import complete_temporary_login
from app.db.session import SessionLocal
from app.models.inventory import CountException, StockDocument, StockMovement
from test_r14_count_readiness import context


def pack_for(client, counter, count_id):
    response = client.get(f'/api/v1/counts/{count_id}/offline-pack', headers=counter)
    assert response.status_code == 200, response.text
    return response.json()


def observation(pack, key='offline-fixture-1'):
    row = pack['catalogue']['rows'][0]
    return {'offline_actor_id': pack['actor']['id'], 'request_key': key,
            'item_name': row['name'], 'category': row['category'], 'brand_pack': 'Actual fixture label',
            'observed_unit': 'kg', 'count_note': 'Shelf/area: actual fixture shelf.',
            'physical_observation': {'quantity': '0', 'stock_form': 'Purchased / raw',
                'captured_at': '2026-12-03T04:00:00Z', 'review_key': row['review_key'],
                'catalogue_sha256': pack['catalogue']['sha256']}}


def test_offline_pack_exposes_only_count_identity_and_supplied_names(client):
    owner, counter, location, item, count_id = context(client)
    pack = pack_for(client, counter, count_id)
    assert set(pack) == {'schema_version', 'actor', 'count', 'catalogue', 'prepared_at'}
    assert pack['count']['id'] == count_id and pack['count']['location_id'] == location['id']
    assert pack['catalogue']['total'] == 353
    assert set(pack['actor']) == {'id', 'label'}
    assert set(pack['count']) == {'id', 'number', 'location_id', 'location_label'}
    assert all(set(row) == {'name', 'review_key', 'kind', 'category', 'count_default'} for row in pack['catalogue']['rows'])
    client.cookies.clear()
    assert client.get(f'/api/v1/counts/{count_id}/offline-pack').status_code == 401
    client.post(f'/api/v1/counts/{count_id}/cancel-guided', headers=owner)
    assert client.get(f'/api/v1/counts/{count_id}/offline-pack', headers=counter).status_code == 409


def test_offline_observation_retry_acknowledges_one_record_even_after_handoff(client):
    owner, counter, location, item, count_id = context(client)
    pack = pack_for(client, counter, count_id); body = observation(pack)
    url = f'/api/v1/counts/{count_id}/exceptions'
    with SessionLocal() as db:
        stock_before = db.query(StockMovement).count()
    first = client.post(url, headers=counter, json=body)
    assert first.status_code == 201, first.text
    ack = {'request_key': body['request_key'], 'actor_id': pack['actor']['id'], 'count_id': count_id}
    assert first.json()['offline_ack'] == ack
    assert first.json()['exceptions'][0]['physical_observation']['quantity'] == '0'
    assert first.json()['exceptions'][0]['physical_observation']['captured_at'] == '2026-12-03T04:00:00Z'
    assert client.post(url, headers=counter, json=body).json()['offline_ack'] == ack
    assert client.post(url, headers=counter, json={**body, 'count_note': 'A different observation'}).status_code == 409
    assert client.post(f'/api/v1/counts/{count_id}/handoff-observations', headers=counter).status_code == 200
    assert client.post(url, headers=counter, json=body).json()['offline_ack'] == ack
    assert client.post(url, headers=counter, json={**body, 'request_key': 'unsent-after-close'}).status_code == 409
    with SessionLocal() as db:
        assert db.query(CountException).filter_by(count_session_id=count_id).count() == 1
        assert db.query(StockMovement).count() == stock_before
        assert db.query(StockDocument).filter_by(document_type='count_adjustment').count() == 0


def test_offline_sync_cannot_be_attributed_to_a_different_signed_in_user(client):
    owner, counter, location, item, count_id = context(client)
    pack = pack_for(client, counter, count_id)
    # The prior actor's real authenticated logout revokes that exact bearer.
    assert client.post('/api/v1/auth/logout', headers=counter).status_code == 204
    url = f'/api/v1/counts/{count_id}/exceptions'
    assert client.post(url, headers=counter, json=observation(pack)).status_code == 401
    # The independent signed-in owner's cookie/bearer cannot claim the queued observation.
    result = client.post(url, headers=owner, json=observation(pack))
    assert result.status_code == 403
    with SessionLocal() as db:
        assert db.query(CountException).filter_by(count_session_id=count_id).count() == 0


def test_offline_pack_respects_actual_location_scope(client):
    owner, counter, location, item, count_id = context(client)
    other = client.post('/api/v1/locations', headers=owner, json={'code': 'OFFLINE-OTHER', 'name': 'Other actual fixture area'}).json()
    account = {'email': 'offline-scoped@example.com', 'full_name': 'Synthetic scoped counter', 'password': 'synthetic-offline-password', 'role': 'counter', 'location_ids': [other['id']]}
    assert client.post('/api/v1/users', headers=owner, json=account).status_code == 201
    token = complete_temporary_login(client,client.post('/api/v1/auth/login', json={'email': account['email'], 'password': account['password']}),account['password']).json()['access_token']
    assert client.get(f'/api/v1/counts/{count_id}/offline-pack', headers={'Authorization': f'Bearer {token}'}).status_code == 403


def test_missing_quantity_remains_unknown_and_device_time_requires_timezone(client):
    owner, counter, location, item, count_id = context(client)
    pack = pack_for(client, counter, count_id); body = observation(pack)
    body['physical_observation']['quantity'] = None
    body['physical_observation']['captured_at'] = '2026-12-03T04:00:00'
    url = f'/api/v1/counts/{count_id}/exceptions'
    assert client.post(url, headers=counter, json=body).status_code == 422
    body['physical_observation']['captured_at'] = '2026-12-03T04:00:00Z'
    result = client.post(url, headers=counter, json=body)
    assert result.status_code == 201, result.text
    assert result.json()['exceptions'][0]['physical_observation']['quantity'] is None
