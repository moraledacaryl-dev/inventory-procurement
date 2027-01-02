"""Exercise the POS wire contract at the Inventory HTTP boundary."""
from decimal import Decimal
from uuid import uuid4

from app.core.config import settings
from app.db.session import SessionLocal
from app.models.inventory import Category, Item, Location, StockBalance, StockMovement, UnitOfMeasure
from app.models.operations import IntegrationEvent
from app.models.production import PosProductMapping, PosSaleEvent, Recipe, RecipeLine
from app.models.user import User
from app.services.inventory import post_document


def test_exact_pos_modifier_selection(client, monkeypatch):
    token = str(uuid4())
    monkeypatch.setattr(settings, "pos_integration_token", token)
    with SessionLocal() as db:
        actor = db.query(User).filter_by(role="owner").first()
        db.add_all([
            Category(id="cat", name="Fixture category"),
            UnitOfMeasure(id="unit", code="FIX", name="Fixture unit"),
            Location(id="loc", code="FIX", name="Fixture location"),
        ])
        db.flush()
        for sku in ("raw", "finished"):
            db.add(Item(id=sku, name=sku, sku=sku, category_id="cat", base_unit_id="unit"))
        db.flush()
        for code, amount in (("base", 1), ("combo", 4)):
            recipe = Recipe(id=code, code=code, name=code, status="approved",
                            yield_quantity=1, output_item_id="finished", created_by_user_id=actor.id)
            recipe.lines.append(RecipeLine(ingredient_item_id="raw", quantity=amount))
            db.add(recipe)
        db.flush()
        for product, routes in (("plain", {}), ("custom", {"a|b": "combo"})):
            db.add(PosProductMapping(external_product_id=product, recipe_id="base",
                                     location_id="loc", modifier_recipe_ids=routes))
        db.flush()
        post_document(db, kind="receipt", actor_id=actor.id, entries=[{
            "item_id": "raw", "location_id": "loc", "quantity": Decimal(20),
            "unit_cost": Decimal(5), "reason": "fixture",
        }])

    def send(product, keys=None, sale=None):
        sale = sale or str(uuid4())
        line = {"external_product_id": product, "quantity": 1}
        if keys is not None:
            line["inventory_modifier_keys"] = keys
        return client.post("/api/v1/integrations/pos/events", headers={"X-Integration-Token": token},
                           json={"external_sale_id": sale, "external_event_id": f"pos:{sale}:sale_completed",
                                 "event_type": "sale_completed", "pos_system": "hidden-oasis-pos",
                                 "lines": [line]})

    for keys in (["a|b"], [" "], ["a", "a"], ["a"], None):
        assert send("custom", keys).status_code == 422
    with SessionLocal() as db:
        assert db.query(PosSaleEvent).count() == 0
        assert db.query(StockMovement).count() == 1
        assert db.query(IntegrationEvent).filter_by(event_type="inventory.pos_sale_consumed").count() == 0

    # Current POS sends product and quantity only. A configured SKU needs explicit selection.
    assert send("plain").status_code == 201
    assert send("custom", []).status_code == 201
    sale = str(uuid4())
    result = send("custom", ["b", "a"], sale)
    assert result.status_code == 201
    assert send("custom", ["b", "a"], sale).json() == result.json()
    assert send("custom", ["a|b"], sale).status_code == 409
    with SessionLocal() as db:
        event = db.get(PosSaleEvent, result.json()["id"])
        assert event.payload["resolved_recipes"][0]["recipe_id"] == "combo"
        movement = db.query(StockMovement).filter_by(document_id=event.stock_document_id).one()
        assert (movement.quantity, movement.book_value_delta) == (-4, -20)
        assert db.query(StockBalance).filter_by(item_id="raw", location_id="loc").one().quantity == 14

        # Simulate a pre-fix accepted request. Exact retries must not consume stock again.
        event.payload = {**event.payload, "lines": [
            {**event.payload["lines"][0], "inventory_modifier_keys": ["a|b"]}
        ]}
        db.commit()
    assert send("custom", ["a|b"], sale).json() == result.json()
    with SessionLocal() as db:
        assert db.query(StockMovement).count() == 4
        assert db.query(IntegrationEvent).filter_by(event_type="inventory.pos_sale_consumed").count() == 3
