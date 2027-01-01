"""Supplier credit follows original PO terms; book valuation remains separate."""
from decimal import Decimal

import httpx
import pytest
from sqlalchemy import select

from app.db.session import SessionLocal
from app.models.inventory import StockDocument
from app.models.operations import IntegrationEvent
from app.services.integration_worker import _accounting_payload, accounting_envelope, process_event
from test_procurement import auth, approved_po, masters


@pytest.mark.parametrize("controlled", [False, True])
def test_return_credit_uses_original_po_not_weighted_average(client, controlled):
    headers = auth(client)
    item, location, supplier = masters(client, headers)
    po, _, _ = approved_po(client, headers, item, location, supplier, price="48")
    line_id = po["lines"][0]["id"]
    received = client.post(f"/api/v1/purchase-orders/{po['id']}/receipts", headers=headers,
        json={"lines": [{"purchase_order_line_id": line_id, "received_quantity": 10,
                         "accepted_quantity": 10, "rejected_quantity": 0}]})
    assert received.status_code == 201
    # Another receipt changes inventory's average to 54, not the PO's price.
    other = client.post("/api/v1/stock/receipts", headers=headers, json={
        "location_id": location["id"], "idempotency_key": "fictional-second-lot",
        "lines": [{"item_id": item["id"], "quantity": 10, "unit_cost": 60}]})
    assert other.status_code == 201
    path = f"/api/v1/{'receiving/' if controlled else ''}purchase-orders/{po['id']}/returns"
    request = {"reason": "Fictional return", "idempotency_key": "fictional-return",
               "lines": [{"purchase_order_line_id": line_id, "quantity": 2}]}
    assert client.post(path, json=request).status_code in (401, 403)
    response = client.post(path, headers=headers, json=request)
    assert response.status_code == 201, response.text
    replay = client.post(path, headers=headers, json=request)
    assert replay.status_code == 201 and replay.json()["id"] == response.json()["id"]
    assert client.post(path, headers=headers, json={**request, "reason": "Changed"}).status_code == 409
    with SessionLocal() as db:
        event = db.scalar(select(IntegrationEvent).where(
            IntegrationEvent.event_type == "procurement.purchase_return.posted"))
        doc = db.get(StockDocument, event.payload["stock_document_id"])
        assert doc.movements[0].quantity == Decimal("-2")
        assert doc.movements[0].unit_cost == Decimal("54")
        assert doc.movements[0].book_value_delta == Decimal("-108")
        data = _accounting_payload(db, event)
        assert data["lines"][0]["unit_cost"] == "48.0000"
        envelope = accounting_envelope(event, data)
        assert envelope["amount"] == 96
        assert envelope["proposed_links"]["purchase_order_id"] == po["id"]
        # The actual worker must retry an unchanged wire body and never claim
        # a ledger posting from an intake acknowledgement.
        event_id = event.id
        bodies = []
        def receiver(req):
            bodies.append(req.content)
            return httpx.Response(200, request=req, json={"id": 1, "status": "ready_for_review"})
        with httpx.Client(transport=httpx.MockTransport(receiver)) as http:
            for _ in range(2):
                event.status = "processing"
                event.locked_by = "fictional-worker"
                db.commit()
                event = process_event(db, event_id, "fictional-worker",
                    endpoints={"accounting": "https://accounting.example"}, client=http)
                assert event.status == "completed"
            assert len(bodies) == 2 and bodies[0] == bodies[1]
            # Mutated or incomplete source must never leave the sender.
            original = dict(event.payload)
            for bad in (
                {**original, "purchase_order_id": "wrong-po"},
                {**original, "supplier_id": "wrong-supplier"},
                {**original, "stock_document_id": "wrong-document"},
                {**original, "total": "108.0000"},
                {k: v for k, v in original.items()
                 if k not in {"return_credit_basis", "total", "lines"}},
            ):
                event.payload = bad
                event.status = "processing"
                event.locked_by = "fictional-worker"
                event.attempts = 0
                db.commit()
                event = process_event(db, event_id, "fictional-worker",
                    endpoints={"accounting": "https://accounting.example"}, client=http)
                assert event.status == "failed"
                assert len(bodies) == 2
            event.payload = original
            event.status = "processing"
            event.locked_by = "fictional-worker"
            doc.movements[0].quantity = Decimal("2")
            db.commit()
            event = process_event(db, event_id, "fictional-worker",
                endpoints={"accounting": "https://accounting.example"}, client=http)
            assert event.status == "failed" and len(bodies) == 2
