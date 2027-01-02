"""Regression for immutable POS sale modifier quantities in reversals."""
from decimal import Decimal
from uuid import uuid4

from app.core.config import settings
from app.db.session import SessionLocal
from app.models.inventory import Category, Item, Location, StockMovement, UnitOfMeasure
from app.models.operations import IntegrationEvent
from app.models.production import PosProductMapping, PosSaleEvent, Recipe, RecipeLine
from app.models.user import User
from app.services.inventory import post_document


def test_return_and_refund_quantities_are_bound_to_original_variant(client, monkeypatch):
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
        db.add(PosProductMapping(external_product_id="sku", recipe_id="base",
                                 location_id="loc", modifier_recipe_ids={"a|b": "combo"}))
        db.flush()
        post_document(db, kind="receipt", actor_id=actor.id, entries=[{
            "item_id": "raw", "location_id": "loc", "quantity": Decimal(20),
            "unit_cost": Decimal(5), "reason": "fixture",
        }])

    def line(qty, keys=None, waste=False):
        row = {"external_product_id": "sku", "quantity": qty}
        if keys is not None:
            row["inventory_modifier_keys"] = keys
        if waste:
            row["inventory_disposition"] = "waste"
        return row

    def send(sale, event, lines, sequence=None):
        identity = f"pos:{sale}:{event}"
        if sequence is not None:
            identity += f":{sequence}"
        return client.post("/api/v1/integrations/pos/events", headers={"X-Integration-Token": token},
                           json={"external_sale_id": sale, "external_event_id": identity,
                                 "event_type": event, "pos_system": "hidden-oasis-pos", "lines": lines})

    sale = str(uuid4())
    original = send(sale, "sale_completed", [line(2, []), line(1, ["a", "b"])])
    assert original.status_code == 201
    # Product-only totals allow wrong variants or too many of a particular
    # variant. Neither today's route nor an omitted modifier proves a return.
    assert send(sale, "sale_refunded", [line(1, ["a"])]).status_code == 409
    assert send(sale, "sale_refunded", [line(2, ["a", "b"])]).status_code == 409
    assert send(sale, "sale_returned", [line(1, ["a"], waste=True)], 1).status_code == 409
    combo = [line(1, ["b", "a"], waste=True)]
    returned = send(sale, "sale_returned", combo, 1)
    assert returned.status_code == 201
    assert returned.json()["reversal_of_event_id"] == original.json()["id"]
    assert send(sale, "sale_returned", combo, 1).json() == returned.json()
    # Base recipe still has two units left, but the combo has no units left.
    assert send(sale, "sale_returned", combo, 2).status_code == 409
    base = [line(2, [], waste=True)]
    assert send(sale, "sale_returned", base, 2).status_code == 201
    assert send(sale, "sale_returned", [line(1, waste=True)], 3).status_code == 409
    # Refund evidence stays separate from physical waste and never restores
    # stock. Only an original variant may be acknowledged financially.
    refund = send(sale, "sale_refunded", [line(1, ["b", "a"])])
    assert refund.status_code == 201
    assert refund.json()["stock_document_id"] is None
    assert send(sale, "sale_refunded", [line(1, ["b", "a"])]).json() == refund.json()

    with SessionLocal() as db:
        movements = db.query(StockMovement).all()
        assert len(movements) == 3  # receipt and two immutable original consumption lines
        sale_moves = [m for m in movements if m.document_id == original.json()["stock_document_id"]]
        assert sum(m.quantity for m in sale_moves) == -6
        assert sum(m.book_value_delta for m in sale_moves) == -30
        assert db.query(IntegrationEvent).filter_by(event_type="inventory.pos_sale_consumed").count() == 1
        assert db.query(PosSaleEvent).count() == 4  # sale, two returns and refund

    # Original receipt having only a non-empty modifier selection cannot
    # acknowledge a product-only return/refund with omitted modifier evidence.
    second = str(uuid4())
    assert send(second, "sale_completed", [line(1, ["a", "b"])]).status_code == 201
    assert send(second, "sale_refunded", [line(1)]).status_code == 409
    assert send(second, "sale_returned", [line(1, waste=True)], 1).status_code == 409
