from decimal import Decimal

from app.core.security import hash_password
from app.db.session import SessionLocal
from app.models.user import User


def auth_headers(client, email="owner@example.com"):
    response = client.post("/api/v1/auth/login", json={"email": email, "password": "password123"})
    assert response.status_code == 200
    return {"Authorization": f"Bearer {response.json()['access_token']}"}


def counter_headers(client):
    with SessionLocal() as db:
        if not db.query(User).filter(User.email == "count-counter@example.com").first():
            db.add(User(email="count-counter@example.com", full_name="Count Counter", password_hash=hash_password("password123"), role="counter"))
            db.commit()
    return auth_headers(client, "count-counter@example.com")


def seed_count_context(client, headers):
    category = client.post("/api/v1/categories", headers=headers, json={"name": "Count goods"}).json()
    unit = client.post("/api/v1/units", headers=headers, json={"code": "EA", "name": "Each", "precision": 2}).json()
    location = client.post("/api/v1/locations", headers=headers, json={"code": "COUNT-A", "name": "Count Area", "location_type": "storeroom"}).json()
    item = client.post(
        "/api/v1/items",
        headers=headers,
        json={"sku": "COUNT-001", "name": "Count item", "category_id": category["id"], "base_unit_id": unit["id"], "standard_cost": 10},
    ).json()
    receipt = client.post(
        "/api/v1/stock/receipts",
        headers=headers,
        json={"location_id": location["id"], "idempotency_key": "count-seed", "lines": [{"item_id": item["id"], "quantity": 5, "unit_cost": 10}]},
    )
    assert receipt.status_code == 201
    return location, item


def test_guided_count_save_and_submit(client):
    headers = auth_headers(client)
    location, item = seed_count_context(client, headers)
    created = client.post(
        "/api/v1/counts",
        headers=headers,
        json={"location_id": location["id"], "blind_count": True, "approval_threshold": 10},
    )
    assert created.status_code == 201
    count_id = created.json()["id"]

    detail = client.get(f"/api/v1/counts/{count_id}/detail", headers=headers)
    assert detail.status_code == 200
    payload = detail.json()
    assert payload["blind_count"] is True
    assert payload["lines"][0]["system_quantity"] is None

    saved = client.put(
        f"/api/v1/counts/{count_id}/entries",
        headers=headers,
        json={"lines": [{"item_id": item["id"], "counted_quantity": 4, "note": "one missing"}]},
    )
    assert saved.status_code == 200
    assert saved.json()["progress"]["counted_lines"] == 1

    submitted = client.post(f"/api/v1/counts/{count_id}/submit", headers=headers)
    assert submitted.status_code == 200
    assert submitted.json()["status"] == "posted"
    assert submitted.json()["posted_document_id"]


def test_guided_count_requires_completion(client):
    headers = auth_headers(client)
    location, _item = seed_count_context(client, headers)
    created = client.post("/api/v1/counts", headers=headers, json={"location_id": location["id"], "blind_count": False, "approval_threshold": 0}).json()
    response = client.post(f"/api/v1/counts/{created['id']}/submit", headers=headers)
    assert response.status_code == 422


def test_guided_count_recount_flow(client):
    headers = auth_headers(client)
    location, item = seed_count_context(client, headers)
    created = client.post("/api/v1/counts", headers=headers, json={"location_id": location["id"], "blind_count": False, "approval_threshold": 1}).json()
    count_id = created["id"]
    client.put(f"/api/v1/counts/{count_id}/entries", headers=headers, json={"lines": [{"item_id": item["id"], "counted_quantity": 1}]})
    submitted = client.post(f"/api/v1/counts/{count_id}/submit", headers=headers)
    assert submitted.status_code == 200
    assert submitted.json()["status"] == "pending_approval"

    recount = client.post(
        f"/api/v1/counts/{count_id}/recount",
        headers=headers,
        json={"item_ids": [item["id"]], "reason": "verify large variance"},
    )
    assert recount.status_code == 200
    payload = recount.json()
    assert payload["status"] == "open"
    assert payload["lines"][0]["counted_quantity"] is None
    assert "Recount requested" in payload["lines"][0]["note"]


def test_blind_pending_approval_stays_hidden_and_counter_cannot_recount_or_cancel(client):
    owner = auth_headers(client)
    location, item = seed_count_context(client, owner)
    counter = counter_headers(client)
    # A blind counter must not recover expected quantities from other
    # stock/item read endpoints outside the count worksheet.
    assert client.get("/api/v1/stock/balances", headers=counter).status_code == 403
    assert client.get("/api/v1/stock/movements", headers=counter).status_code == 403
    assert client.get(f"/api/v1/items/{item['id']}", headers=counter).status_code == 403
    assert client.get("/api/v1/items", headers=counter).status_code == 403
    assert client.get("/api/v1/locations", headers=counter).status_code == 403
    assert client.get(f"/api/v1/locations/{location['id']}", headers=counter).status_code == 403
    safe_locations = client.get("/api/v1/counts/locations", headers=counter)
    assert safe_locations.status_code == 200
    assert {x["id"] for x in safe_locations.json()} == {location["id"]}
    assert all("quantity" not in x and "inventory_value" not in x for x in safe_locations.json())
    created = client.post(
        "/api/v1/counts",
        headers=counter,
        json={"location_id": location["id"], "blind_count": True, "approval_threshold": 1},
    )
    assert created.status_code == 201
    count_id = created.json()["id"]
    saved = client.put(
        f"/api/v1/counts/{count_id}/entries",
        headers=counter,
        json={"lines": [{"item_id": item["id"], "counted_quantity": 1}]},
    )
    assert saved.status_code == 200
    submitted = client.post(f"/api/v1/counts/{count_id}/submit", headers=counter)
    assert submitted.status_code == 200
    assert submitted.json()["status"] == "pending_approval"

    detail = client.get(f"/api/v1/counts/{count_id}/detail", headers=counter)
    assert detail.status_code == 200
    line = detail.json()["lines"][0]
    assert line["system_quantity"] is None
    assert line["snapshot_quantity"] is None
    assert line["live_quantity"] is None
    assert line["variance_quantity"] is None
    assert line["live_drift_quantity"] is None
    assert detail.json()["progress"]["absolute_variance"] is None
    counter_workspace = client.get("/api/v1/counts/workspace", headers=counter).json()
    counter_row = next(row for row in counter_workspace if row["id"] == count_id)
    assert counter_row["progress"]["variance_lines"] is None
    assert counter_row["lines"][0]["live_quantity"] is None

    # The independent owner/approver must see real quantities and variance
    # before deciding whether to approve a stock adjustment.
    approver_detail = client.get(f"/api/v1/counts/{count_id}/detail", headers=owner)
    assert approver_detail.status_code == 200
    reviewed = approver_detail.json()
    assert Decimal(reviewed["lines"][0]["snapshot_quantity"]) == Decimal("5")
    assert Decimal(reviewed["lines"][0]["live_quantity"]) == Decimal("5")
    assert Decimal(reviewed["lines"][0]["counted_quantity"]) == Decimal("1")
    assert Decimal(reviewed["lines"][0]["variance_quantity"]) == Decimal("-4")
    assert reviewed["progress"]["variance_lines"] == 1
    assert Decimal(reviewed["progress"]["absolute_variance"]) == Decimal("4")
    assert Decimal(reviewed["progress"]["estimated_value_variance"]) == Decimal("-40")
    approver_workspace = client.get("/api/v1/counts/workspace", headers=owner).json()
    approver_row = next(row for row in approver_workspace if row["id"] == count_id)
    assert approver_row["progress"]["variance_lines"] == 1

    recount = client.post(
        f"/api/v1/counts/{count_id}/recount",
        headers=counter,
        json={"item_ids": [item["id"]], "reason": "learn expected quantity"},
    )
    assert recount.status_code == 403
    cancelled = client.post(f"/api/v1/counts/{count_id}/cancel-guided", headers=counter)
    assert cancelled.status_code == 403


def test_guided_count_workspace_and_missing(client):
    headers = auth_headers(client)
    workspace = client.get("/api/v1/counts/workspace", headers=headers)
    assert workspace.status_code == 200
    assert isinstance(workspace.json(), list)
    missing = client.get("/api/v1/counts/not-real/detail", headers=headers)
    assert missing.status_code == 404


def test_guided_count_rejects_stock_change_before_submit(client):
    from decimal import Decimal
    headers = auth_headers(client)
    location, item = seed_count_context(client, headers)
    created = client.post('/api/v1/counts', headers=headers, json={
        'location_id': location['id'], 'blind_count': True, 'approval_threshold': 0
    }).json()
    count_id = created['id']
    assert client.put(f'/api/v1/counts/{count_id}/entries', headers=headers, json={
        'lines': [{'item_id': item['id'], 'counted_quantity': 4}]
    }).status_code == 200
    receipt = client.post('/api/v1/stock/receipts', headers=headers, json={
        'location_id': location['id'],
        'lines': [{'item_id': item['id'], 'quantity': 1, 'unit_cost': 10}],
    })
    assert receipt.status_code == 201
    submit = client.post(f'/api/v1/counts/{count_id}/submit', headers=headers)
    assert submit.status_code == 409
    detail = client.get(f'/api/v1/counts/{count_id}/detail', headers=headers).json()
    assert detail['status'] == 'open'
    assert detail['posted_document_id'] is None
    balance = client.get(f"/api/v1/stock/balances?item_id={item['id']}&location_id={location['id']}", headers=headers).json()[0]
    assert Decimal(balance['quantity']) == Decimal('6')


def test_guided_count_rejects_net_zero_stock_movement_after_snapshot(client):
    headers = auth_headers(client)
    location, item = seed_count_context(client, headers)
    created = client.post('/api/v1/counts', headers=headers, json={
        'location_id': location['id'], 'blind_count': False
    }).json()
    count_id = created['id']
    assert client.put(f'/api/v1/counts/{count_id}/entries', headers=headers, json={
        'lines': [{'item_id': item['id'], 'counted_quantity': 4}]
    }).status_code == 200
    assert client.post('/api/v1/stock/receipts', headers=headers, json={
        'location_id': location['id'],
        'lines': [{'item_id': item['id'], 'quantity': 1, 'unit_cost': 10}]
    }).status_code == 201
    assert client.post('/api/v1/stock/issues', headers=headers, json={
        'location_id': location['id'],
        'lines': [{'item_id': item['id'], 'quantity': 1}]
    }).status_code == 201
    result = client.post(f'/api/v1/counts/{count_id}/submit', headers=headers)
    assert result.status_code == 409
    assert 'moved after' in result.json()['detail']
    assert client.get(f'/api/v1/counts/{count_id}/detail', headers=headers).json()['status'] == 'open'


def test_guided_count_rejects_movement_during_approval_window(client):
    from decimal import Decimal
    from app.core.security import hash_password
    from app.db.session import SessionLocal
    from app.models.user import User
    owner = auth_headers(client)
    location, item = seed_count_context(client, owner)
    created = client.post('/api/v1/counts', headers=owner, json={
        'location_id': location['id'], 'blind_count': True, 'approval_threshold': 1
    }).json()
    count_id = created['id']
    assert client.put(f'/api/v1/counts/{count_id}/entries', headers=owner, json={
        'lines': [{'item_id': item['id'], 'counted_quantity': 1}]
    }).status_code == 200
    submitted = client.post(f'/api/v1/counts/{count_id}/submit', headers=owner)
    assert submitted.status_code == 200
    assert submitted.json()['status'] == 'pending_approval'
    with SessionLocal() as db:
        db.add(User(
            email='independent-count-approver@example.com', full_name='Independent Approver',
            password_hash=hash_password('password123'), role='owner'
        ))
        db.commit()
    approver = auth_headers(client, 'independent-count-approver@example.com')
    assert client.post('/api/v1/stock/issues', headers=owner, json={
        'location_id': location['id'], 'lines': [{'item_id': item['id'], 'quantity': 1}]
    }).status_code == 201
    result = client.post(f'/api/v1/counts/{count_id}/approve-guided', headers=approver)
    assert result.status_code == 409
    detail = client.get(f'/api/v1/counts/{count_id}/detail', headers=owner).json()
    assert detail['status'] == 'pending_approval'
    assert detail['posted_document_id'] is None
    balances = client.get(f"/api/v1/stock/balances?item_id={item['id']}&location_id={location['id']}", headers=owner).json()
    assert Decimal(balances[0]['quantity']) == Decimal('4')


def test_checked_time_for_zero_corrections_and_clear(client, monkeypatch):
    from datetime import datetime as real_datetime, timedelta, timezone
    from app.api.routes import guided_counts

    headers = auth_headers(client)
    location, item = seed_count_context(client, headers)
    count = client.post("/api/v1/counts", headers=headers, json={"location_id": location["id"]}).json()
    assert count["status"] == "open"
    url = f'/api/v1/counts/{count["id"]}'
    assert client.get(url + "/detail", headers=headers).json()["lines"][0]["checked_at"] is None
    start = real_datetime(2026, 12, 17, 9, 20, tzinfo=timezone.utc)

    class Clock:
        value = start

        @classmethod
        def now(cls, zone):
            return cls.value.astimezone(zone)

    monkeypatch.setattr(guided_counts, "datetime", Clock)

    def save(quantity, note=None):
        response = client.put(url + "/entries", headers=headers, json={
            "lines": [{"item_id": item["id"], "counted_quantity": quantity, "note": note}]
        })
        assert response.status_code == 200, response.text
        return response.json()["lines"][0]

    initial = save(0)
    assert Decimal(initial["counted_quantity"]) == 0
    assert initial["checked_at"] == start.isoformat()
    Clock.value = start + timedelta(minutes=2)
    assert save(0, "Shelf note")["checked_at"] == start.isoformat()
    assert save(1)["checked_at"] == Clock.value.isoformat()
    assert client.get(url + "/detail", headers=headers).json()["lines"][0]["checked_at"] == Clock.value.isoformat()
    cleared = save(None)
    assert cleared["counted_quantity"] is None and cleared["checked_at"] is None
