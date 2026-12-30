from decimal import Decimal

from sqlalchemy import select
import pytest

from app.core.config import settings
from app.db.session import SessionLocal
from app.models.operations import IntegrationEvent
from app.models.production import Recipe


POS_TOKEN = "test-hidden-oasis-pos-token"


def auth_headers(client):
    response = client.post("/api/v1/auth/login", json={"email": "owner@example.com", "password": "password123"})
    assert response.status_code == 200
    return {"Authorization": f"Bearer {response.json()['access_token']}"}


def pos_headers():
    settings.pos_integration_token = POS_TOKEN
    return {"X-Integration-Token": POS_TOKEN}


def seed_mapping(client, headers):
    category = client.post("/api/v1/categories", headers=headers, json={"name": "POS goods"}).json()
    unit = client.post("/api/v1/units", headers=headers, json={"code": "POSU", "name": "POS unit", "precision": 3}).json()
    location = client.post("/api/v1/locations", headers=headers, json={"code": "POS-KITCH", "name": "POS Kitchen", "location_type": "kitchen"}).json()
    ingredient = client.post("/api/v1/items", headers=headers, json={"sku": "POS-ING", "name": "POS Ingredient", "category_id": category["id"], "base_unit_id": unit["id"], "standard_cost": 5}).json()
    output = client.post("/api/v1/items", headers=headers, json={"sku": "POS-OUT", "name": "POS Output", "category_id": category["id"], "base_unit_id": unit["id"], "standard_cost": 0}).json()
    receipt = client.post("/api/v1/stock/receipts", headers=headers, json={"location_id": location["id"], "idempotency_key": "pos-sync-seed", "lines": [{"item_id": ingredient["id"], "quantity": 100, "unit_cost": 5}]})
    assert receipt.status_code == 201
    recipe = client.post("/api/v1/recipes", headers=headers, json={"code": "POS-RCP", "name": "POS Recipe", "output_item_id": output["id"], "yield_quantity": 1, "lines": [{"ingredient_item_id": ingredient["id"], "quantity": 2, "waste_factor": 0, "optional": False}]}).json()
    with SessionLocal() as db:
        row = db.get(Recipe, recipe["id"])
        row.status = "approved"
        db.commit()
    mapping = client.post("/api/v1/pos-mappings", headers=headers, json={"pos_system": "hidden-oasis-pos", "external_product_id": "CAFE-001", "recipe_id": recipe["id"], "location_id": location["id"]})
    assert mapping.status_code == 201
    return location, ingredient, recipe, mapping.json()


def test_pos_workspace_and_mapping_lifecycle(client):
    headers = auth_headers(client)
    _location, _ingredient, recipe, mapping = seed_mapping(client, headers)
    workspace = client.get("/api/v1/integrations/pos/workspace", headers=headers)
    assert workspace.status_code == 200
    row = next(item for item in workspace.json()["mappings"] if item["id"] == mapping["id"])
    assert row["healthy"] is True
    assert row["recipe_status"] == "approved"

    deactivated = client.post(f"/api/v1/pos-mappings/{mapping['id']}/deactivate", headers=headers)
    assert deactivated.status_code == 200
    assert deactivated.json()["is_active"] is False

    activated = client.post(f"/api/v1/pos-mappings/{mapping['id']}/activate", headers=headers)
    assert activated.status_code == 200
    assert activated.json()["is_active"] is True

    with SessionLocal() as db:
        row = db.get(Recipe, recipe["id"])
        row.status = "retired"
        db.commit()
    client.post(f"/api/v1/pos-mappings/{mapping['id']}/deactivate", headers=headers)
    blocked = client.post(f"/api/v1/pos-mappings/{mapping['id']}/activate", headers=headers)
    assert blocked.status_code == 409


def test_pos_event_requires_machine_credential(client):
    headers = auth_headers(client)
    seed_mapping(client, headers)
    settings.pos_integration_token = POS_TOKEN
    event = {"external_event_id": "evt-auth", "external_sale_id": "sale-auth", "pos_system": "hidden-oasis-pos", "event_type": "sale_completed", "lines": [{"external_product_id": "CAFE-001", "quantity": 1}]}

    missing = client.post("/api/v1/integrations/pos/events", json=event)
    assert missing.status_code == 401
    wrong = client.post("/api/v1/integrations/pos/events", headers={"X-Integration-Token": "wrong-token"}, json=event)
    assert wrong.status_code == 401


def test_pos_event_idempotency_and_reversal(client):
    headers = auth_headers(client)
    location, ingredient, _recipe, _mapping = seed_mapping(client, headers)
    integration_headers = pos_headers()
    event = {"external_event_id": "evt-001", "external_sale_id": "sale-001", "pos_system": "hidden-oasis-pos", "event_type": "sale_completed", "lines": [{"external_product_id": "CAFE-001", "quantity": 2}]}
    first = client.post("/api/v1/integrations/pos/events", headers=integration_headers, json=event)
    assert first.status_code == 201
    duplicate = client.post("/api/v1/integrations/pos/events", headers=integration_headers, json=event)
    assert duplicate.status_code == 201
    assert duplicate.json()["id"] == first.json()["id"]
    numeric_equivalent = client.post(
        "/api/v1/integrations/pos/events", headers=integration_headers,
        json={**event, "lines": [{"external_product_id": "CAFE-001", "quantity": "2.000"}]},
    )
    assert numeric_equivalent.status_code == 201
    assert numeric_equivalent.json()["id"] == first.json()["id"]

    # Conflicting retries must never masquerade as successful idempotent
    # delivery: the original stock effect is authoritative.
    for changed in (
        {**event, "lines": [{"external_product_id": "CAFE-001", "quantity": 3}]},
        {**event, "external_sale_id": "another-sale"},
        {**event, "event_type": "sale_voided"},
    ):
        conflict = client.post("/api/v1/integrations/pos/events", headers=integration_headers, json=changed)
        assert conflict.status_code == 409
        assert "different event" in conflict.json()["detail"]

    replayed_sale = client.post(
        "/api/v1/integrations/pos/events",
        headers=integration_headers,
        json={**event, "external_event_id": "evt-001-replay"},
    )
    assert replayed_sale.status_code == 409
    after_sale = client.get(f"/api/v1/stock/balances?item_id={ingredient['id']}&location_id={location['id']}", headers=headers).json()[0]
    assert Decimal(after_sale["quantity"]) == Decimal("96")

    with SessionLocal() as db:
        sale_event = db.scalar(select(IntegrationEvent).where(IntegrationEvent.event_type == "inventory.pos_sale_consumed"))
        assert sale_event is not None
        assert Decimal(sale_event.payload["total_cost"]) == Decimal("20")
        assert len(sale_event.payload["lines"]) == 1
        original_stock_document_id = sale_event.payload["stock_document_id"]

    reversal = client.post("/api/v1/integrations/pos/events", headers=integration_headers, json={**event, "external_event_id": "evt-002", "event_type": "sale_refunded"})
    assert reversal.status_code == 201
    assert reversal.json()["reversal_of_event_id"] == first.json()["id"]
    same_reversal = client.post(
        "/api/v1/integrations/pos/events", headers=integration_headers,
        json={**event, "external_event_id": "evt-002", "event_type": "sale_refunded"},
    )
    assert same_reversal.status_code == 201
    assert same_reversal.json()["id"] == reversal.json()["id"]
    changed_reversal = client.post(
        "/api/v1/integrations/pos/events", headers=integration_headers,
        json={**event, "external_event_id": "evt-002", "event_type": "sale_voided"},
    )
    assert changed_reversal.status_code == 409

    with SessionLocal() as db:
        reversal_event = db.scalar(select(IntegrationEvent).where(IntegrationEvent.event_type == "inventory.pos_sale_reversed"))
        assert reversal_event is None
        assert reversal.json()["stock_document_id"] is None

    second_reversal = client.post(
        "/api/v1/integrations/pos/events",
        headers=integration_headers,
        json={**event, "external_event_id": "evt-003", "event_type": "sale_voided"},
    )
    assert second_reversal.status_code == 409
    after_reversal = client.get(f"/api/v1/stock/balances?item_id={ingredient['id']}&location_id={location['id']}", headers=headers).json()[0]
    assert Decimal(after_reversal["quantity"]) == Decimal("96")

    workspace = client.get("/api/v1/integrations/pos/workspace", headers=headers)
    assert workspace.status_code == 200
    assert workspace.json()["summary"]["processed_event_count"] >= 2


def test_pos_catalog_feed_requires_machine_credential_and_returns_menu_variants(client):
    headers = auth_headers(client)
    payload = {
        "name": "Catalog Test Drink",
        "category": "Test Drinks",
        "prep_station": "bar",
        "is_active": True,
        "pos_visible": True,
        "variants": [{"name": "Regular", "sku": "CAT-TEST-001", "barcode": "209999999999", "price": "125.00", "with_drink_price": None, "is_active": True}],
    }
    created = client.post("/api/v1/fnb/menu", headers=headers, json=payload)
    assert created.status_code == 201

    settings.pos_integration_token = POS_TOKEN
    missing = client.get("/api/v1/integrations/pos/catalog")
    assert missing.status_code == 401
    response = client.get("/api/v1/integrations/pos/catalog", headers=pos_headers())
    assert response.status_code == 200
    body = response.json()
    assert body["source"] == "inventory-procurement"
    row = next(item for item in body["items"] if item["sku"] == "CAT-TEST-001")
    assert row["menu_item_id"] == created.json()["id"]
    assert row["variant_id"] == created.json()["variants"][0]["id"]
    assert row["price"] == "125.00"
    assert row["prep_station"] == "bar"
    assert row["is_active"] is True
    review = client.get("/api/v1/integrations/pos/workspace", headers=headers).json()
    assert "CAT-TEST-001" in review["unmapped_skus"]


def test_partial_recipe_cost_holds_sale_until_exact_location_is_priced(client):
    from app.models.inventory import Item, StockBalance, StockMovement
    from app.models.production import PosSaleEvent, RecipeLine

    headers = auth_headers(client)
    location, item, recipe, mapping = seed_mapping(client, headers)
    with SessionLocal() as db:
        template = db.get(Item, item["id"])
        extra = Item(sku="TEST-EXTRA", name="Fictional extra", category_id=template.category_id,
                     base_unit_id=template.base_unit_id, standard_cost=99)
        db.add(extra)
        db.flush()
        extra_id = extra.id
        db.add(RecipeLine(recipe_id=recipe["id"], ingredient_item_id=extra_id, quantity=1))
        db.add(StockBalance(item_id=extra_id, location_id=location["id"], quantity=10, average_cost=0))
        db.commit()
    event = {"external_event_id": "test-priced", "external_sale_id": "sale-priced", "event_type": "sale_completed",
             "lines": [{"external_product_id": mapping["external_product_id"], "quantity": 1}]}
    endpoint = "/api/v1/integrations/pos/events"
    response = client.post(endpoint, headers=pos_headers(), json=event)
    assert response.status_code == 409
    assert "cost" in response.json()["detail"].lower()
    with SessionLocal() as db:
        assert db.scalar(select(PosSaleEvent)) is None
        assert db.scalar(select(StockMovement).where(StockMovement.quantity < 0)) is None
        assert db.scalar(select(IntegrationEvent).where(IntegrationEvent.event_type == "inventory.pos_sale_consumed")) is None
    workspace = "/api/v1/integrations/pos/workspace"
    row = client.get(workspace, headers=headers).json()["mappings"][0]
    assert not row["healthy"]
    assert row["review"] == {"reason": "missing_cost", "recipe_id": recipe["id"],
                             "item_id": extra_id, "sku": "TEST-EXTRA"}
    with SessionLocal() as db:
        db.scalar(select(StockBalance).where(StockBalance.item_id == extra_id)).average_cost = 7
        db.commit()
    assert client.get(workspace, headers=headers).json()["mappings"][0]["healthy"]
    first = client.post(endpoint, headers=pos_headers(), json=event)
    assert first.status_code == 201
    assert client.post(endpoint, headers=pos_headers(), json=event).json()["id"] == first.json()["id"]
    with SessionLocal() as db:
        sale = db.scalars(select(IntegrationEvent).where(IntegrationEvent.event_type == "inventory.pos_sale_consumed")).one()
        assert Decimal(sale.payload["total_cost"]) == 17


def test_fractional_yield_cost_matches_stock_document(client):
    from app.models.inventory import StockMovement

    headers = auth_headers(client)
    location, item, recipe, mapping = seed_mapping(client, headers)
    with SessionLocal() as db:
        db.get(Recipe, recipe["id"]).yield_quantity = 3
        db.commit()
    event = {"external_event_id": "test-yield", "external_sale_id": "sale-yield", "event_type": "sale_completed",
             "lines": [{"external_product_id": "CAFE-001", "quantity": 1}]}
    response = client.post("/api/v1/integrations/pos/events", headers=pos_headers(), json=event)
    assert response.status_code == 201
    with SessionLocal() as db:
        movement = db.scalars(select(StockMovement).where(StockMovement.document_id == response.json()["stock_document_id"])).one()
        sale = db.scalars(select(IntegrationEvent).where(IntegrationEvent.event_type == "inventory.pos_sale_consumed")).one()
        line = sale.payload["lines"][0]
        assert Decimal(sale.payload["total_cost"]) == Decimal(line["cost"]) == -movement.book_value_delta == Decimal("3.3335")
        assert line["mapping_id"] == mapping["id"] and line["location_id"] == location["id"]
        assert line["movement_lines"] == [movement.line_number]
        assert Decimal(line["yield_quantity"]) == 3


# Canonical UUID event identity and payload shape produced by the real POS
# build_inventory_event / run_inventory_outbox_sync path.
CANONICAL_SALE = '00000000-0000-4000-8000-000000000017'


def canonical_event(kind='sale_completed', *, qty=3, product='CAFE-001', refund=None, disposition=None):
    line = {'external_product_id': product, 'quantity': qty}
    if disposition is not None:
        line['inventory_disposition'] = disposition
    return {'external_event_id': f'pos:{CANONICAL_SALE}:{kind}' + (f':{refund}' if refund else ''),
            'external_sale_id': CANONICAL_SALE, 'pos_system': 'hidden-oasis-pos',
            'event_type': kind, 'lines': [line]}


def test_canonical_waste_and_void_are_exact_linked_stock_neutral_evidence(client):
    from app.models.inventory import StockDocument, StockMovement
    from app.models.production import PosSaleEvent
    headers = auth_headers(client)
    location, ingredient, recipe, mapping = seed_mapping(client, headers)
    machine = pos_headers()
    path = '/api/v1/integrations/pos/events'
    sale = client.post(path, headers=machine, json=canonical_event())
    assert sale.status_code == 201
    original_id = sale.json()['id']
    with SessionLocal() as db:
        original = db.get(PosSaleEvent, original_id)
        stock_id = original.stock_document_id
        doc_count = db.query(StockDocument).count()
        move_count = db.query(StockMovement).count()
        # Current mapping and recipe status may legitimately change after the
        # sale. Exact immutable movements and original allocation stay valid.
        db.get(Recipe, recipe['id']).status = 'retired'
        db.commit()
    waste = canonical_event('sale_returned', qty=1, refund=31, disposition='waste')
    assert client.post(path, headers=headers, json=waste).status_code == 401
    first = client.post(path, headers=machine, json=waste)
    assert first.status_code == 201 and first.json()['reversal_of_event_id'] == original_id
    replay = client.post(path, headers=machine, json=waste)
    assert replay.status_code == 201 and replay.json()['id'] == first.json()['id']
    for invalid in [
        {**waste, 'external_event_id': f'pos:{CANONICAL_SALE}:sale_returned:031'},
        {**waste, 'external_event_id': 'alias-refund'},
        canonical_event('sale_returned', qty=1, refund=32, disposition='restore_stock'),
        canonical_event('sale_returned', qty=1, refund=32, disposition=None),
        canonical_event('sale_returned', qty=3, refund=32, disposition='waste'),
        canonical_event('sale_returned', qty=1, refund=32, disposition='waste', product='OTHER'),
        canonical_event('sale_voided', qty=1),
    ]:
        assert client.post(path, headers=machine, json=invalid).status_code in (409, 422)
    changed = {**waste, 'lines': [{'external_product_id': 'CAFE-001', 'quantity': 2, 'inventory_disposition': 'waste'}]}
    assert client.post(path, headers=machine, json=changed).status_code == 409
    second = client.post(path, headers=machine, json=canonical_event('sale_returned', qty=1, refund=32, disposition='waste'))
    assert second.status_code == 201
    void_body = canonical_event('sale_voided')
    voided = client.post(path, headers=machine, json=void_body)
    assert voided.status_code == 201 and voided.json()['reversal_of_event_id'] == original_id
    assert client.post(path, headers=machine, json=void_body).json()['id'] == voided.json()['id']
    with SessionLocal() as db:
        for accepted in (first, second, voided):
            event = db.get(PosSaleEvent, accepted.json()['id'])
            assert event.stock_document_id is None
            marker = event.payload['inventory_reversal_evidence']
            assert marker['original_stock_document_id'] == stock_id and marker['original_event_id'] == original_id
            assert len(marker['fingerprint']) == 64
        assert db.query(StockDocument).count() == doc_count
        assert db.query(StockMovement).count() == move_count
        assert db.query(IntegrationEvent).filter_by(event_type='inventory.pos_sale_reversed').count() == 0
    balance = client.get(f"/api/v1/stock/balances?item_id={ingredient['id']}&location_id={location['id']}", headers=headers).json()[0]
    assert Decimal(balance['quantity']) == Decimal('94')


@pytest.mark.parametrize('case', ['missing_original', 'wrong_document', 'changed_reference', 'wrong_kind',
    'reversed_document', 'reversal_child', 'movement_value', 'movement_location', 'missing_recipe_evidence',
    'mixed_recipe_link', 'missing_consumed_outbox', 'wrong_consumed_outbox', 'duplicate_document_link',
    'stored_original_identity', 'stale_replay_proof'])
def test_corrupt_canonical_original_held_without_stock_effect(client, case):
    from copy import deepcopy
    from app.models.inventory import StockDocument, StockMovement
    from app.models.production import PosSaleEvent

    headers = auth_headers(client)
    location, ingredient, recipe, mapping = seed_mapping(client, headers)
    other_location = client.post('/api/v1/locations', headers=headers, json={'code':'FICT-OTHER','name':'Fictional other','location_type':'storage'}).json()['id']
    machine = pos_headers()
    path = '/api/v1/integrations/pos/events'
    waste = canonical_event('sale_returned', qty=1, refund=41, disposition='waste')
    if case == 'missing_original':
        assert client.post(path, headers=machine, json=waste).status_code == 409
        return
    completed = client.post(path, headers=machine, json=canonical_event())
    assert completed.status_code == 201
    original_id = completed.json()['id']
    if case == 'stale_replay_proof':
        accepted = client.post(path, headers=machine, json=waste)
        assert accepted.status_code == 201
    with SessionLocal() as db:
        original = db.get(PosSaleEvent, original_id)
        doc = db.get(StockDocument, original.stock_document_id)
        movements = db.scalars(select(StockMovement).where(StockMovement.document_id == doc.id)).all()
        outbound = db.scalar(select(IntegrationEvent).where(IntegrationEvent.aggregate_id == original.id,
                               IntegrationEvent.event_type == 'inventory.pos_sale_consumed'))
        payload = deepcopy(original.payload)
        if case == 'wrong_document':
            original.stock_document_id = db.scalar(select(StockDocument.id).where(StockDocument.id != doc.id))
        elif case == 'changed_reference': doc.reference = 'another-sale'
        elif case == 'wrong_kind': doc.document_type = 'issue'
        elif case == 'reversed_document': doc.status = 'reversed'
        elif case == 'reversal_child':
            db.add(StockDocument(document_number='FICT-REVERSAL-CHILD', document_type='adjustment',
                posted_by_user_id=doc.posted_by_user_id, reversed_document_id=doc.id))
        elif case == 'movement_value': movements[0].book_value_delta += Decimal('1')
        elif case == 'movement_location': movements[0].location_id = other_location
        elif case == 'missing_recipe_evidence': payload.pop('resolved_recipes')
        elif case == 'mixed_recipe_link': payload['resolved_recipes'][0]['movement_lines'] = [1, 1]
        elif case == 'missing_consumed_outbox': db.delete(outbound)
        elif case == 'wrong_consumed_outbox':
            raw = deepcopy(outbound.payload)
            raw['stock_document_id'] = 'wrong-document'
            outbound.payload = raw
        elif case == 'duplicate_document_link':
            db.add(PosSaleEvent(external_event_id='legacy-alias', event_type='sale_completed',
                external_sale_id='another-sale', pos_system='hidden-oasis-pos', payload={}, stock_document_id=doc.id))
        elif case == 'stored_original_identity': payload['external_sale_id'] = 'changed-sale'
        elif case == 'stale_replay_proof': doc.reference = 'changed-after-accepted-reversal'
        original.payload = payload
        db.commit()
        docs = db.query(StockDocument).count()
        moves = db.query(StockMovement).count()
    result = client.post(path, headers=machine, json=waste)
    assert result.status_code == 409
    with SessionLocal() as db:
        assert db.query(StockDocument).count() == docs
        assert db.query(StockMovement).count() == moves
        assert db.query(IntegrationEvent).filter_by(event_type='inventory.pos_sale_reversed').count() == 0
    balance = client.get(f"/api/v1/stock/balances?item_id={ingredient['id']}&location_id={location['id']}", headers=headers).json()[0]
    assert Decimal(balance['quantity']) == Decimal('94')
