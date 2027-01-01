from decimal import Decimal

from app.db.session import SessionLocal
from app.models.procurement import PurchaseOrder


def auth_headers(client):
    response = client.post("/api/v1/auth/login", json={"email": "owner@example.com", "password": "password123"})
    assert response.status_code == 200
    return {"Authorization": f"Bearer {response.json()['access_token']}"}


def seed_receiving(client, headers):
    category = client.post("/api/v1/categories", headers=headers, json={"name": "Receiving goods"}).json()
    unit = client.post("/api/v1/units", headers=headers, json={"code": "RCV", "name": "Receiving unit", "precision": 2}).json()
    location = client.post("/api/v1/locations", headers=headers, json={"code": "RECV-A", "name": "Receiving Area", "location_type": "storeroom"}).json()
    item = client.post("/api/v1/items", headers=headers, json={"sku": "RECV-001", "name": "Receiving item", "category_id": category["id"], "base_unit_id": unit["id"], "standard_cost": 20}).json()
    supplier = client.post("/api/v1/suppliers", headers=headers, json={"code": "RECV-SUP", "name": "Receiving Supplier"}).json()
    po = client.post("/api/v1/purchase-orders", headers=headers, json={"supplier_id": supplier["id"], "delivery_location_id": location["id"], "lines": [{"item_id": item["id"], "ordered_quantity": 5, "unit_price": 20}]}).json()
    with SessionLocal() as db:
        row = db.get(PurchaseOrder, po["id"])
        row.status = "approved"
        db.commit()
    return location, item, supplier, po


def test_receiving_workspace_and_controlled_receipt(client):
    headers = auth_headers(client)
    location, item, _supplier, po = seed_receiving(client, headers)
    line_id = po["lines"][0]["id"]
    response = client.post(
        f"/api/v1/receiving/purchase-orders/{po['id']}",
        headers=headers,
        json={
            "delivery_reference": "DR-1001",
            "idempotency_key": "receipt-workspace-1",
            "lines": [{
                "purchase_order_line_id": line_id,
                "received_quantity": 5,
                "accepted_quantity": 4,
                "rejected_quantity": 1,
                "discrepancy_reason": "damaged packaging",
                "lot_number": "LOT-RCV-1",
                "manufactured_date": "2026-07-01",
                "expiry_date": "2027-07-01",
            }],
        },
    )
    assert response.status_code == 201
    payload = response.json()
    assert payload["has_discrepancy"] is True
    assert Decimal(payload["accepted_value"]) == Decimal("80")
    assert Decimal(payload["rejected_value"]) == Decimal("20")
    assert payload["delivery_location_id"] == location["id"]

    workspace = client.get("/api/v1/receiving/workspace", headers=headers)
    assert workspace.status_code == 200
    body = workspace.json()
    assert body["summary"]["receipts"] == 1
    assert body["summary"]["discrepant_receipts"] == 1
    assert body["purchase_orders"][0]["status"] == "partially_received"

    lots = client.get("/api/v1/lots", headers=headers)
    assert lots.status_code == 200
    assert any(row["lot_number"] == "LOT-RCV-1" and row["item_id"] == item["id"] for row in lots.json())


def test_receipt_rejection_requires_reason(client):
    headers = auth_headers(client)
    _location, _item, _supplier, po = seed_receiving(client, headers)
    response = client.post(
        f"/api/v1/receiving/purchase-orders/{po['id']}",
        headers=headers,
        json={
            "delivery_reference": "DR-1002",
            "lines": [{"purchase_order_line_id": po["lines"][0]["id"], "received_quantity": 2, "accepted_quantity": 1, "rejected_quantity": 1}],
        },
    )
    assert response.status_code == 422


def test_controlled_supplier_return(client):
    headers = auth_headers(client)
    _location, _item, _supplier, po = seed_receiving(client, headers)
    line_id = po["lines"][0]["id"]
    receipt = client.post(
        f"/api/v1/receiving/purchase-orders/{po['id']}",
        headers=headers,
        json={"delivery_reference": "DR-RETURN", "lines": [{"purchase_order_line_id": line_id, "received_quantity": 5, "accepted_quantity": 5, "rejected_quantity": 0}]},
    )
    assert receipt.status_code == 201

    returned = client.post(
        f"/api/v1/receiving/purchase-orders/{po['id']}/returns",
        headers=headers,
        json={"reason": "quality failure", "supplier_reference": "RMA-001", "idempotency_key": "return-workspace-1", "lines": [{"purchase_order_line_id": line_id, "quantity": 2}]},
    )
    assert returned.status_code == 201
    assert returned.json()["purchase_order_id"] == po["id"]
    assert returned.json()["stock_document_id"]

    workspace = client.get("/api/v1/receiving/workspace", headers=headers).json()
    assert workspace["summary"]["returns"] == 1
    line = workspace["purchase_orders"][0]["lines"][0]
    assert Decimal(line["returned_quantity"]) == Decimal("2")
    assert Decimal(line["returnable_quantity"]) == Decimal("3")


def test_missing_receiving_purchase_order(client):
    response = client.post("/api/v1/receiving/purchase-orders/not-real", headers=auth_headers(client), json={"delivery_reference": "DR-X", "lines": [{"purchase_order_line_id": "missing", "received_quantity": 1, "accepted_quantity": 1, "rejected_quantity": 0}]})
    assert response.status_code == 404


def test_controlled_receipt_rejects_duplicate_delivery_reference(client):
    headers = auth_headers(client)
    _location, _item, _supplier, po = seed_receiving(client, headers)
    line_id = po["lines"][0]["id"]
    first = client.post(
        f"/api/v1/receiving/purchase-orders/{po['id']}",
        headers=headers,
        json={"delivery_reference": "DR-CONTROL-DUP", "idempotency_key": "controlled-a", "lines": [{"purchase_order_line_id": line_id, "received_quantity": 2, "accepted_quantity": 2, "rejected_quantity": 0}]},
    )
    assert first.status_code == 201
    duplicate = client.post(
        f"/api/v1/receiving/purchase-orders/{po['id']}",
        headers=headers,
        json={"delivery_reference": "DR-CONTROL-DUP", "idempotency_key": "controlled-b", "lines": [{"purchase_order_line_id": line_id, "received_quantity": 2, "accepted_quantity": 2, "rejected_quantity": 0}]},
    )
    assert duplicate.status_code == 409


def test_controlled_return_is_limited_to_accepted_quantity(client):
    headers = auth_headers(client)
    _location, _item, _supplier, po = seed_receiving(client, headers)
    line_id = po["lines"][0]["id"]
    receipt = client.post(
        f"/api/v1/receiving/purchase-orders/{po['id']}",
        headers=headers,
        json={"delivery_reference": "DR-CONTROL-MIXED", "lines": [{"purchase_order_line_id": line_id, "received_quantity": 3, "accepted_quantity": 1, "rejected_quantity": 2, "discrepancy_reason": "two rejected"}]},
    )
    assert receipt.status_code == 201
    too_much = client.post(
        f"/api/v1/receiving/purchase-orders/{po['id']}/returns",
        headers=headers,
        json={"reason": "attempt rejected return", "lines": [{"purchase_order_line_id": line_id, "quantity": 2}]},
    )
    assert too_much.status_code == 409
    workspace = client.get("/api/v1/receiving/workspace", headers=headers).json()
    assert Decimal(workspace["purchase_orders"][0]["lines"][0]["returnable_quantity"]) == Decimal("1")
    valid = client.post(
        f"/api/v1/receiving/purchase-orders/{po['id']}/returns",
        headers=headers,
        json={"reason": "return accepted unit", "lines": [{"purchase_order_line_id": line_id, "quantity": 1}]},
    )
    assert valid.status_code == 201


def test_receiving_idempotency_rejects_changed_quantities_and_lot_details(client):
    headers = auth_headers(client)
    location, item, _supplier, po = seed_receiving(client, headers)
    endpoint = f"/api/v1/receiving/purchase-orders/{po['id']}"
    line_id = po['lines'][0]['id']
    original = {
        "delivery_reference": "DR-REPLAY",
        "idempotency_key": "receipt-payload-guard",
        "notes": "first receipt",
        "lines": [{
            "purchase_order_line_id": line_id, "received_quantity": 5,
            "accepted_quantity": 4, "rejected_quantity": 1,
            "discrepancy_reason": "damaged",
            "lot_number": "LOT-ORIGINAL", "expiry_date": "2027-10-01",
        }],
    }
    first = client.post(endpoint, headers=headers, json=original)
    assert first.status_code == 201
    repeat = client.post(endpoint, headers=headers, json={
        **original,
        "lines": [{**original['lines'][0], "received_quantity": "5.000",
                   "accepted_quantity": "4.0", "rejected_quantity": "1.000"}],
    })
    assert repeat.status_code == 201
    assert repeat.json()['id'] == first.json()['id']
    for altered in (
        {**original, 'lines': [{**original['lines'][0], 'accepted_quantity': 3, 'rejected_quantity': 2}]},
        {**original, 'lines': [{**original['lines'][0], 'lot_number': 'LOT-TAMPERED'}]},
        {**original, 'delivery_reference': 'DR-REPLAY-ALTERED'},
    ):
        response = client.post(endpoint, headers=headers, json=altered)
        assert response.status_code == 409
        assert 'Idempotency key' in response.json()['detail']
    workspace = client.get('/api/v1/receiving/workspace', headers=headers).json()
    assert workspace['summary']['receipts'] == 1
    balances = client.get(
        f"/api/v1/stock/balances?item_id={item['id']}&location_id={location['id']}",
        headers=headers
    ).json()
    assert Decimal(balances[0]['quantity']) == Decimal('4')


def test_supplier_return_idempotency_rejects_changed_reason_or_quantity(client):
    headers = auth_headers(client)
    _location, _item, _supplier, po = seed_receiving(client, headers)
    line_id = po['lines'][0]['id']
    receipt = client.post(f"/api/v1/receiving/purchase-orders/{po['id']}", headers=headers, json={
        "delivery_reference": "DR-RETURN-REPLAY",
        "lines": [{"purchase_order_line_id": line_id, "received_quantity": 5,
                   "accepted_quantity": 5, "rejected_quantity": 0}],
    })
    assert receipt.status_code == 201
    endpoint = f"/api/v1/receiving/purchase-orders/{po['id']}/returns"
    original = {
        "reason": "expired product", "supplier_reference": "RMA-ORIGINAL",
        "idempotency_key": "return-payload-guard",
        "lines": [{"purchase_order_line_id": line_id, "quantity": 2}],
    }
    first = client.post(endpoint, headers=headers, json=original)
    assert first.status_code == 201
    same = client.post(endpoint, headers=headers, json={
        **original, "lines": [{"purchase_order_line_id": line_id, "quantity": "2.000"}],
    })
    assert same.status_code == 201
    assert same.json()['id'] == first.json()['id']
    for altered in (
        {**original, "reason": "damaged product"},
        {**original, "lines": [{"purchase_order_line_id": line_id, "quantity": 3}]},
    ):
        response = client.post(endpoint, headers=headers, json=altered)
        assert response.status_code == 409
        assert 'Idempotency key' in response.json()['detail']
    workspace = client.get('/api/v1/receiving/workspace', headers=headers).json()
    assert workspace['summary']['returns'] == 1
    assert Decimal(workspace['purchase_orders'][0]['lines'][0]['returned_quantity']) == Decimal('2')


def test_paginated_receiving_history_keeps_full_totals_and_returnability(client):
    """Pagination is read-only: all-time accounting totals and old PO returns remain intact."""
    headers = auth_headers(client)
    location, item, supplier, po = seed_receiving(client, headers)
    line_id = po["lines"][0]["id"]
    endpoint = f"/api/v1/receiving/purchase-orders/{po['id']}"

    receipts = []
    for index, (arrived, accepted, rejected) in enumerate(((2, 1, 1), (2, 2, 0), (1, 1, 0)), start=1):
        payload = {
            "delivery_reference": f"DR-PAGED-{index}",
            "idempotency_key": f"receipt-paged-{index}",
            "lines": [{
                "purchase_order_line_id": line_id,
                "received_quantity": arrived,
                "accepted_quantity": accepted,
                "rejected_quantity": rejected,
                "discrepancy_reason": "Damaged pack" if rejected else None,
            }],
        }
        response = client.post(endpoint, headers=headers, json=payload)
        assert response.status_code == 201, response.text
        receipts.append(response.json()["id"])

    returns = []
    for index in (1, 2):
        response = client.post(
            f"{endpoint}/returns", headers=headers,
            json={
                "reason": f"Quality issue {index}",
                "supplier_reference": f"RMA-PAGED-{index}",
                "idempotency_key": f"return-paged-{index}",
                "lines": [{"purchase_order_line_id": line_id, "quantity": 1}],
            }
        )
        assert response.status_code == 201, response.text
        returns.append(response.json()["id"])

    pages = []
    for page in (1, 2, 3, 4):
        response = client.get(
            f"/api/v1/receiving/workspace?receipts_page={page}&returns_page=1&page_size=1",
            headers=headers,
        )
        assert response.status_code == 200, response.text
        data = response.json()
        pages.append(data)
        assert data["summary"]["receipts"] == 3
        assert data["summary"]["returns"] == 2
        assert data["summary"]["discrepant_receipts"] == 1
        assert Decimal(data["summary"]["accepted_value"]) == Decimal("80")
        assert Decimal(data["summary"]["rejected_value"]) == Decimal("20")
        assert data["pagination"]["receipts"]["total"] == 3
        assert data["pagination"]["returns"]["total"] == 2
        assert Decimal(data["purchase_orders"][0]["lines"][0]["returnable_quantity"]) == Decimal("2")
        assert data["purchase_orders"][0]["supplier_id"] == supplier["id"]
        assert data["purchase_orders"][0]["delivery_location_id"] == location["id"]

    assert [page["receipts"][0]["id"] for page in pages[:3]] == list(reversed(receipts))
    assert pages[3]["receipts"] == []
    assert pages[0]["pagination"]["receipts"]["has_next"] is True
    assert pages[2]["pagination"]["receipts"]["has_next"] is False
    assert pages[1]["pagination"]["receipts"]["has_previous"] is True
    assert pages[0]["pagination"]["returns"]["page"] == 1

    second_returns_page = client.get(
        "/api/v1/receiving/workspace?receipts_page=1&returns_page=2&page_size=1",
        headers=headers,
    ).json()
    assert second_returns_page["receipts"] == pages[0]["receipts"]
    assert {pages[0]["returns"][0]["id"], second_returns_page["returns"][0]["id"]} == set(returns)
    assert second_returns_page["pagination"]["returns"]["has_next"] is False

    for query in ("page_size=0", "page_size=101", "receipts_page=0", "returns_page=-1"):
        rejected_page = client.get(f"/api/v1/receiving/workspace?{query}", headers=headers)
        assert rejected_page.status_code == 422, rejected_page.text

    stock = client.get(f"/api/v1/stock/balances?location_id={location['id']}&item_id={item['id']}", headers=headers)
    assert stock.status_code == 200
    assert Decimal(stock.json()[0]["quantity"]) == Decimal("2")


def test_received_stock_outbox_keeps_exact_accounting_source_identity(client):
    """Post real receiving events only inside the isolated test database."""
    from sqlalchemy import select

    from app.models.operations import IntegrationEvent
    from app.services.integration_worker import _accounting_payload, accounting_envelope

    headers = auth_headers(client)
    _location, _item, supplier, po = seed_receiving(client, headers)
    receipt = client.post(
        f"/api/v1/receiving/purchase-orders/{po['id']}",
        headers=headers,
        json={
            "delivery_reference": "DR-INTEGRATION-VERIFY",
            "idempotency_key": "accounting-receiving-verification",
            "lines": [{
                "purchase_order_line_id": po["lines"][0]["id"],
                "received_quantity": 3,
                "accepted_quantity": 2,
                "rejected_quantity": 1,
                "discrepancy_reason": "Broken seal",
            }],
        },
    )
    assert receipt.status_code == 201, receipt.text
    grn = receipt.json()
    with SessionLocal() as db:
        events = db.scalars(select(IntegrationEvent).where(
            IntegrationEvent.destination_system == "accounting",
            IntegrationEvent.event_type == "procurement.goods_received",
            IntegrationEvent.aggregate_id == grn["id"],
        )).all()
        assert len(events) == 1
        event = events[0]
        assert event.idempotency_key == f"goods-received:{grn['id']}"
        enriched = _accounting_payload(db, event)
        assert enriched["supplier_id"] == supplier["id"]
        assert enriched["supplier_name"] == supplier["name"]
        envelope = accounting_envelope(event, enriched)
        assert envelope["source_event_id"] == event.id
        assert envelope["idempotency_key"] == event.idempotency_key
        assert Decimal(str(envelope["amount"])) == Decimal("40")
        assert envelope["financial_effect"] == "payable"
        assert envelope["proposed_links"]["purchase_order_id"] == po["id"]


def test_owner_accounting_procurement_review_matches_actual_wire_and_holds_changed_source(client):
    from sqlalchemy import select
    from app.models.operations import IntegrationEvent
    from app.services.integration_worker import _accounting_payload, accounting_envelope

    headers = auth_headers(client)
    location, item, _supplier, po = seed_receiving(client, headers)
    line_id = po["lines"][0]["id"]
    receipt = client.post(f"/api/v1/receiving/purchase-orders/{po['id']}", headers=headers, json={
        "delivery_reference": "DR-OWNER-PREVIEW", "idempotency_key": "owner-preview-receipt",
        "lines": [{"purchase_order_line_id": line_id, "received_quantity": 5,
                   "accepted_quantity": 4, "rejected_quantity": 1,
                   "discrepancy_reason": "Damaged"}],
    })
    assert receipt.status_code == 201, receipt.text
    returned = client.post(f"/api/v1/receiving/purchase-orders/{po['id']}/returns", headers=headers, json={
        "reason": "Damaged after inspection", "idempotency_key": "owner-preview-return",
        "lines": [{"purchase_order_line_id": line_id, "quantity": 2}],
    })
    assert returned.status_code == 201, returned.text
    by_type = {"procurement.goods_received": "payable",
               "procurement.purchase_return.posted": "payable_adjustment"}

    def workspace():
        result = client.get("/api/v1/integrations/accounting/workspace", headers=headers)
        assert result.status_code == 200, result.text
        body = result.json()
        return {row["event_type"]: row for row in body["events"] if row["event_type"] in by_type}, body["summary"]

    with SessionLocal() as db:
        events = db.scalars(select(IntegrationEvent).where(IntegrationEvent.event_type.in_(by_type))).all()
        assert len(events) == 2
        snapshots = {event.id: (event.status, event.payload.copy()) for event in events}
        wire = {event.event_type: accounting_envelope(event, _accounting_payload(db, event)) for event in events}
        ids = {event.event_type: event.id for event in events}
    rows, summary = workspace()
    for kind, effect in by_type.items():
        row = rows[kind]
        assert row["mapped"] and row["financial_evidence_valid"], row
        assert row["financial_effect"] == effect == wire[kind]["financial_effect"]
        assert Decimal(str(row["amount"])) == Decimal(str(wire[kind]["amount"]))
        assert row["journal_lines"] == [] and row["ledger_posting_confirmed"] is False
    assert Decimal(str(summary["queued_procurement_payable"])) == Decimal("80")
    assert Decimal(str(summary["queued_procurement_adjustment"])) == Decimal("40")

    with SessionLocal() as db:
        assert {e.id: (e.status, e.payload.copy()) for e in
                db.scalars(select(IntegrationEvent).where(IntegrationEvent.event_type.in_(by_type))).all()} == snapshots
        event = db.get(IntegrationEvent, ids["procurement.goods_received"])
        line = dict(event.payload["lines"][0], accepted_quantity="5")
        event.payload = {**event.payload, "lines": [line]}
        event = db.get(IntegrationEvent, ids["procurement.purchase_return.posted"])
        event.payload = {**event.payload, "stock_document_id": "wrong-source"}
        db.commit()
    rows, summary = workspace()
    for row in rows.values():
        assert row["mapped"] and not row["financial_evidence_valid"]
        assert row["amount"] is None and row["financial_effect"] is None
        assert row["journal_lines"] == [] and not row["ledger_posting_confirmed"]
    assert Decimal(str(summary["queued_procurement_payable"])) == 0
    assert Decimal(str(summary["queued_procurement_adjustment"])) == 0
    balance = client.get(f"/api/v1/stock/balances?location_id={location['id']}&item_id={item['id']}", headers=headers)
    assert balance.status_code == 200
    assert Decimal(str(balance.json()[0]["quantity"])) == Decimal("2")


def test_receiving_cookie_form_is_bound_to_rendered_session_and_actor(client):
    from app.core.security import hash_password
    from app.models.user import User
    from app.models.inventory import StockMovement

    owner = auth_headers(client)
    location, item, _supplier, po = seed_receiving(client, owner)
    csrf = {"X-Requested-With": "HiddenOasisInventory"}
    context_a = client.get("/api/v1/receiving/workspace").json()["form_context"]
    assert set(context_a) == {"session", "actor"} and all(len(x) == 64 for x in context_a.values())
    assert owner["Authorization"].split()[1] not in str(context_a)

    # Both fictional actors have the exact same existing permission. The
    # stale-form denial therefore cannot be explained by role authorization.
    with SessionLocal() as db:
        other = User(email="form-receiver@example.com", full_name="Synthetic second owner",
                     role="owner", password_hash=hash_password("synthetic-password"))
        db.add(other)
        db.commit()
        other_id = other.id
        before = db.query(StockMovement).count()

    second = client.post("/api/v1/auth/login", json={
        "email": "form-receiver@example.com", "password": "synthetic-password"},
        headers=csrf)
    assert second.status_code == 200
    context_b = client.get("/api/v1/receiving/workspace").json()["form_context"]
    assert context_b["actor"] != context_a["actor"] and context_b["session"] != context_a["session"]
    stale = {**csrf, "X-Inventory-Form-Session": context_a["session"]}
    current = {**csrf, "X-Inventory-Form-Session": context_b["session"]}
    receipt = {"delivery_reference": "FORM-COOKIE-RECEIPT", "idempotency_key": "form-cookie-receipt",
               "lines": [{"purchase_order_line_id": po["lines"][0]["id"],
                          "received_quantity": 2, "accepted_quantity": 2, "rejected_quantity": 0}]}
    returning = {"reason": "Quality issue", "idempotency_key": "form-cookie-return",
                 "lines": [{"purchase_order_line_id": po["lines"][0]["id"], "quantity": 1}]}
    base = f"/api/v1/receiving/purchase-orders/{po['id']}"
    legacy = f"/api/v1/purchase-orders/{po['id']}"
    for path, payload in [(base, receipt), (base + "/returns", returning),
                          (legacy + "/receipts", receipt), (legacy + "/returns", returning)]:
        for headers in (stale, csrf):
            response = client.post(path, headers=headers, json=payload)
            assert response.status_code == 409, response.text
            assert response.json()["detail"]["code"] == "FORM_SESSION_CHANGED"
    assert client.post(base, headers={"X-Inventory-Form-Session": context_b["session"]}, json=receipt).status_code == 403
    assert client.post(base, headers={**owner, "X-Inventory-Form-Session": context_b["session"]}, json=receipt).status_code == 409
    with SessionLocal() as db:
        assert db.query(StockMovement).count() == before
        assert db.query(PurchaseOrder).filter_by(id=po["id"]).one().status == "approved"

    # A same-person new login does not silently make a rendered old form valid.
    assert client.post("/api/v1/auth/login", json={
        "email": "form-receiver@example.com", "password": "synthetic-password"}, headers=csrf).status_code == 200
    fresh = client.get("/api/v1/receiving/workspace").json()["form_context"]
    assert fresh["actor"] == context_b["actor"] and fresh["session"] != context_b["session"]
    assert client.post(base, headers=current, json=receipt).status_code == 409
    current = {**csrf, "X-Inventory-Form-Session": fresh["session"]}
    created = client.post(base, headers=current, json=receipt)
    assert created.status_code == 201, created.text
    # Both legacy cookie aliases and the other controlled endpoint respect the
    # new exact-session binding while retaining existing business semantics.
    legacy_receipt = dict(receipt, delivery_reference="LEGACY-BOUND", idempotency_key="legacy-bound-receipt")
    assert client.post(legacy + "/receipts", headers=current, json=legacy_receipt).status_code == 201
    assert client.post(base + "/returns", headers=current, json=returning).status_code == 201
    legacy_return = dict(returning, idempotency_key="legacy-bound-return")
    assert client.post(legacy + "/returns", headers=current, json=legacy_return).status_code == 201
    # Existing explicit bearer clients are not forced into browser form state.
    with SessionLocal() as db:
        from app.models.procurement import GoodsReceipt, PurchaseReturn
        assert db.query(GoodsReceipt).filter_by(purchase_order_id=po["id"], received_by_user_id=other_id).count() == 2
        assert db.query(PurchaseReturn).filter_by(purchase_order_id=po["id"], created_by_user_id=other_id).count() == 2
    balance = client.get(f"/api/v1/stock/balances?location_id={location['id']}&item_id={item['id']}", headers=owner)
    assert balance.status_code == 200
    assert Decimal(str(balance.json()[0]["quantity"])) == Decimal("2")
