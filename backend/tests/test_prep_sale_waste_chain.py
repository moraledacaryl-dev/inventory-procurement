"""The governed stock lane; deliberately not a POS checkout or prep-log release."""
from decimal import Decimal

from sqlalchemy import select

from app.db.session import SessionLocal
from app.models.inventory_operations import InventoryLot, LotBalance
from test_production import pos_auth
from test_r15_material_graph import balances, fixture


def test_sale_refund_and_retried_waste_leave_eight_prepared_units(client):
    h, *_units, location, item, recipe, receipt, batch = fixture(client)
    raw = item("CHAIN-RAW")
    prepared = item("CHAIN-PACK", "semi_finished")
    menu = item("CHAIN-MENU", "menu")
    receipt(raw, "100")
    cook = recipe("CHAIN-PREP", prepared, [{"ingredient_item_id": raw["id"], "quantity": "50"}],
                  yield_qty="10", formulation_role="control")
    plan = batch(cook, "10")
    execute_url = f"/api/v1/production-batches/{plan['id']}/execute"
    execute = {"actual_output_quantity": "10", "output_lot_number": "TEST-CHAIN-01",
               "manufactured_date": "2026-12-01", "expiry_date": "2099-01-01",
               "materials": [{"item_id": raw["id"], "actual_quantity": "50"}]}
    done = client.post(execute_url, headers=h, json=execute)
    assert done.status_code == 200, done.text
    assert client.post(execute_url, headers=h, json=execute).json()["execution"]["batch"]["stock_document_id"] == done.json()["execution"]["batch"]["stock_document_id"]
    assert balances(client, h, location)[prepared["id"]] == 10
    service = recipe("CHAIN-SERVICE", menu, [{"ingredient_item_id": prepared["id"], "quantity": "1",
                                             "component_recipe_id": cook["id"]}], yield_qty="1")
    mapping = client.post("/api/v1/pos-mappings", headers=h, json={"external_product_id": "SYNTHETIC-CHAIN",
                          "recipe_id": service["id"], "location_id": location["id"]})
    assert mapping.status_code == 201, mapping.text
    pos_url = "/api/v1/integrations/pos/events"
    sale = {"external_event_id": "chain-sale-1", "external_sale_id": "chain-sale-1", "event_type": "sale_completed",
            "lines": [{"external_product_id": "SYNTHETIC-CHAIN", "quantity": "1"}]}
    paid = client.post(pos_url, headers=pos_auth(), json=sale)
    assert paid.status_code == 201, paid.text
    assert client.post(pos_url, headers=pos_auth(), json=sale).json()["id"] == paid.json()["id"]
    refund = client.post(pos_url, headers=pos_auth(), json={**sale, "external_event_id": "chain-refund-1",
                         "event_type": "sale_refunded"})
    assert refund.status_code == 201, refund.text
    assert refund.json()["stock_document_id"] is None
    assert balances(client, h, location)[prepared["id"]] == 9
    with SessionLocal() as db:
        lot_id = db.scalar(select(InventoryLot.id).where(InventoryLot.lot_number == "TEST-CHAIN-01"))
    waste_url = "/api/v1/inventory-controls/waste"
    waste = {"location_id": location["id"], "item_id": prepared["id"], "lot_id": lot_id,
             "quantity": "1", "reason_code": "spoilage", "idempotency_key": "chain-waste-1"}
    discarded = client.post(waste_url, headers=h, json=waste)
    assert discarded.status_code == 201, discarded.text
    assert client.post(waste_url, headers=h, json=waste).json()["document_id"] == discarded.json()["document_id"]
    actual = balances(client, h, location)
    assert actual[raw["id"]] == 50  # not debited again by sale, refund or waste
    assert actual[prepared["id"]] == 8
    with SessionLocal() as db:
        assert db.scalar(select(LotBalance.quantity).where(LotBalance.lot_id == lot_id,
                         LotBalance.location_id == location["id"])) == Decimal("8")
