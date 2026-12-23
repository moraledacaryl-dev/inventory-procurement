"""Exercise the exact visual fixture over actual loopback HTTP, no live service."""
from threading import Thread

import httpx
import pytest
from scripts.visual_operations_fixture import make_server, ROSTER_PATH, STAFF_PATH

ROSTER_KEY = 'R' * 32
STAFF_KEY = 'S' * 32


def test_visual_read_sources_are_separate_scoped_and_fail_closed(client, monkeypatch):
    r = client.post('/api/v1/auth/login', json={'email': 'owner@example.com', 'password': 'password123'})
    assert r.status_code == 200
    owner = {'Authorization': 'Bearer ' + r.json()['access_token']}
    roster_api = '/api/v1/expected-deliveries/receiver-options'
    staff_api = '/api/v1/staff-purchase-stock'
    for key in ('OPERATIONS_DELIVERY_URL', 'INVENTORY_DELIVERY_ROSTER_KEY', 'INVENTORY_STAFF_PURCHASE_REVIEW_KEY'):
        monkeypatch.delenv(key, raising=False)
    assert client.get(roster_api, headers=owner).status_code == 503
    assert client.get(staff_api, headers=owner).status_code == 503
    with make_server(0, ROSTER_KEY, STAFF_KEY) as server:
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        url = f'http://127.0.0.1:{server.server_port}'
        try:
            monkeypatch.setenv('OPERATIONS_DELIVERY_URL', url)
            monkeypatch.setenv('INVENTORY_DELIVERY_ROSTER_KEY', ROSTER_KEY)
            monkeypatch.setenv('INVENTORY_STAFF_PURCHASE_REVIEW_KEY', STAFF_KEY)
            roster = client.get(roster_api, headers=owner)
            assert roster.status_code == 200 and roster.json() == [{'operations_user_id': 9001, 'display_name': 'Visual Reception (synthetic)'}]
            staff = client.get(staff_api, headers=owner)
            assert staff.status_code == 200 and staff.json()[0]['stock_status'] == 'awaiting_actual_stock_review'
            assert staff.json()[0]['source_event_id'] == 'staff-supply-purchase:9002:owner-approved'
            # Wrong key (even the other valid scoped key) cannot serve either read.
            monkeypatch.setenv('INVENTORY_DELIVERY_ROSTER_KEY', STAFF_KEY)
            monkeypatch.setenv('INVENTORY_STAFF_PURCHASE_REVIEW_KEY', ROSTER_KEY)
            assert client.get(roster_api, headers=owner).status_code == 503
            assert client.get(staff_api, headers=owner).status_code == 503
            with httpx.Client(trust_env=False) as http:
                assert http.post(url + ROSTER_PATH).status_code == 401
                assert http.post(url + STAFF_PATH, headers={'X-Integration-Api-Key': ROSTER_KEY}).status_code == 401
                assert http.post(url + '/api/integrations/expected-deliveries/9002/receipt', headers={'X-Integration-Api-Key': ROSTER_KEY}).status_code == 404
                assert http.get(url + '/health').json() == {'status': 'synthetic-ready'}
        finally:
            server.shutdown()
            thread.join(timeout=3)


def test_fixture_rejects_shared_or_short_credentials():
    with pytest.raises(ValueError):
        make_server(0, ROSTER_KEY, ROSTER_KEY)
    with pytest.raises(ValueError):
        make_server(0, 'short', STAFF_KEY)
