import copy

from sqlalchemy import func, select

from app.core.security import hash_password
from app.db.session import SessionLocal
from app.models.audit_log import AuditLog
from app.models.production import Recipe
from app.models.user import User

LIBRARY = "/api/v1/recipe-library"
AUTH = "/api/v1/auth/login"
SESSION = {"X-Requested-With": "HiddenOasisInventory"}


def login(client, email):
    assert client.post(AUTH, json={"email": email, "password": "password123"}).status_code == 200


def fixture():
    common = dict(station="Test station", label="HOLD · SYNTHETIC", intro="Synthetic batch.",
                  ingredients=[["Portion", [["Synthetic ingredient", "2 g"]]]], setup=[],
                  method=[["Cook", ["Synthetic instruction."]]], note="Do not serve.",
                  flow=["Check"], related=None, visual=None, pages=[])
    return dict(schema_version=1, edition="Synthetic only", references=[], cards=[
        dict(common, code="X01", name="Test cook card", related="X02"),
        dict(common, code="X02", name="Test prep", visual="proof"),
    ])


def test_owner_publication_staff_reads_and_no_production_changes(client):
    payload = fixture()
    assert client.get(LIBRARY + "/playbook").status_code == 401
    assert client.get(LIBRARY + "/playbook:X01").status_code == 401
    login(client, "owner@example.com")
    assert client.put(LIBRARY + "/playbook", json=payload).status_code == 403
    assert client.put(LIBRARY + "/playbook", json=payload, headers=SESSION).json()["count"] == 2
    assert client.put(LIBRARY + "/playbook", json=payload, headers=SESSION).status_code == 200
    with SessionLocal() as db:
        assert db.scalar(select(func.count()).select_from(Recipe)) == 0
        audit = db.scalars(select(AuditLog).where(AuditLog.entity_type == "kitchen_playbook")).all()
        assert len(audit) == 1 and "Synthetic ingredient" not in str(audit[0].details)
        db.add(User(email="counter@example.com", full_name="Counter",
                    password_hash=hash_password("password123"), role="counter"))
        db.commit()
    login(client, "counter@example.com")
    assert client.put(LIBRARY + "/playbook", json=payload, headers=SESSION).status_code == 403
    catalogue = client.get(LIBRARY).json()
    assert not catalogue["playbook_manage_allowed"]
    assert not any(row["kind"] == "source" for row in catalogue["rows"])
    assert {r["key"] for r in catalogue["rows"]} == {"playbook:X01", "playbook:X02"}
    pack = client.get(LIBRARY + "/playbook:X01")
    assert pack.status_code == 200 and pack.headers["cache-control"] == "no-store"
    recipe = pack.json()["recipe"]
    assert recipe["status"] != "approved" and recipe["source_status"] == "HOLD · SYNTHETIC"
    assert recipe["cook_view"]["related"] == "X02"
    bundle = client.get(LIBRARY + "/playbook").json()
    assert len(bundle["copies"]) == 2 and bundle["actor"] == catalogue["actor"]
    assert all(p["actor"] == catalogue["actor"] for p in bundle["copies"])
    assert client.get(LIBRARY + "/source:M-GAR-01-V1").status_code == 403


def test_invalid_edition_does_not_replace_current_edition(client):
    login(client, "owner@example.com")
    payload = fixture()
    assert client.put(LIBRARY + "/playbook", json=payload, headers=SESSION).status_code == 200
    cases = [dict(payload, cards=payload["cards"] * 2),
             dict(payload, references=[{"page": 1, "jpeg": "bm90IGpwZWc="}])]
    broken = copy.deepcopy(payload)
    broken["cards"][0]["related"] = "X99"
    cases.append(broken)
    for candidate in cases:
        response = client.put(LIBRARY + "/playbook", json=candidate, headers=SESSION)
        assert response.status_code == 422
        assert "Synthetic ingredient" not in response.text
    assert len(client.get(LIBRARY + "/playbook").json()["copies"]) == 2
    payload["cards"] = [payload["cards"][1]]
    assert client.put(LIBRARY + "/playbook", json=payload, headers=SESSION).status_code == 200
    assert client.get(LIBRARY + "/playbook:X01").status_code == 404


def test_portion_bases_match_ingredients():
    import pytest
    from pydantic import ValidationError
    from app.services.kitchen_playbook import PlaybookEdition, playbook_card

    data = fixture()
    data["cards"][0]["portion_bases"] = [2]
    record = PlaybookEdition.model_validate(data).model_dump(mode="json")
    assert playbook_card(record["cards"][0], "Test", {})["cook_view"]["portion_bases"] == [2]
    assert "portion_bases" not in playbook_card(record["cards"][1], "Test", {})["cook_view"]
    data["cards"][0]["portion_bases"] = [2, 1]
    with pytest.raises(ValidationError):
        PlaybookEdition.model_validate(data)
    data["cards"][0]["portion_bases"] = [0]
    with pytest.raises(ValidationError):
        PlaybookEdition.model_validate(data)


def test_pos_reads_only_the_exact_owner_link_and_current_edition(client, monkeypatch):
    from app.core.config import settings
    from app.models.menu import MenuItem, MenuVariant
    from app.models.inventory import StockMovement
    synthetic_token = "synthetic-integration-test-config"
    monkeypatch.setattr(settings, "pos_integration_token", synthetic_token)
    with SessionLocal() as db:
        item = MenuItem(name="Demo dish", display_name="Demo dish", category="Demo")
        regular = MenuVariant(name="Regular", sku="FIX-ONE", barcode="FIX-BAR-ONE", price="100")
        large = MenuVariant(name="Large", sku="FIX-TWO", barcode="FIX-BAR-TWO", price="200")
        item.variants = [regular, large]
        db.add(item)
        db.flush()
        a, b = regular.id, large.id
        before = db.query(StockMovement).count()
        db.commit()

    auth = {"X-Integration-Token": synthetic_token}
    path = "/api/v1/integrations/pos/kitchen-recipes/"
    login(client, "owner@example.com")
    data = fixture()
    data["cards"][0]["portion_bases"] = [1]
    data["cards"][1]["ingredients"] = [["Batch", [["Prep cream", "600 mL"]]]]
    data["ticket_links"] = [dict(variant_id=a, sku="FIX-ONE", service_code="X01",
                                 service_ingredient_groups=[0], service_method_sections=[0],
                                 prep_code="X02", prep_yield="8 portions")]
    assert client.put(LIBRARY + "/playbook", json=data, headers=SESSION).status_code == 200
    response = client.get(path + a, params={"sku": "FIX-ONE"}, headers=auth)
    assert response.status_code == 200
    assert response.json() == dict(availability="available", recipe_version="Synthetic only",
                                   service_ingredients="Synthetic ingredient | 2 g",
                                   service_steps="Cook: Synthetic instruction.",
                                   prep_ingredients="Prep cream | 600 mL",
                                   prep_steps="Cook: Synthetic instruction.", prep_yield="8 portions")
    # The published staff card stays the source; reading never changes stock.
    with SessionLocal() as db:
        assert db.query(StockMovement).count() == before
    assert client.get(path + b, params={"sku": "FIX-TWO"}, headers=auth).json() == {"availability": "unlinked"}
    data["edition"] = "Next edition"
    data["cards"][0]["ingredients"][0][1][0][1] = "3 g"
    assert client.put(LIBRARY + "/playbook", json=data, headers=SESSION).status_code == 200
    updated = client.get(path + a, params={"sku": "FIX-ONE"}, headers=auth).json()
    assert updated["recipe_version"] == "Next edition"
    assert updated["service_ingredients"] == "Synthetic ingredient | 3 g"
    data["cards"][0]["portion_bases"] = [2]
    assert client.put(LIBRARY + "/playbook", json=data, headers=SESSION).status_code == 422
    base = client.get(LIBRARY + "/changes/baseline/X01").json()
    # An approved edit changes only the ticket's serving instructions, not its
    # exact SKU binding, prep link, or stock. Re-basing a linked group is blocked.
    change = dict(code="X01", base_digest=base["digest"], ingredients=[["Portion", [["Synthetic ingredient", "4 g"]]]],
                  setup=base["setup"], method=base["method"], portion_bases=[2], reason="Synthetic correction")
    assert client.post(LIBRARY + "/changes", json=change, headers=SESSION).status_code == 422
    change["portion_bases"] = [1]
    proposed = client.post(LIBRARY + "/changes", json=change, headers=SESSION).json()
    assert client.post(LIBRARY + "/changes/" + proposed["id"] + "/review",
                       json={"decision": "approve", "reason": "Verified."}, headers=SESSION).status_code == 200
    updated = client.get(path + a, params={"sku": "FIX-ONE"}, headers=auth).json()
    assert updated["service_ingredients"] == "Synthetic ingredient | 4 g"
    assert updated["prep_ingredients"] == "Prep cream | 600 mL"
    assert updated["prep_yield"] == "8 portions"
    with SessionLocal() as db:
        assert db.query(StockMovement).count() == before
    admin = client.get(LIBRARY + "/ticket-links").json()
    headers = {**SESSION, "If-Match": admin["revision"]}
    assert client.delete(LIBRARY + "/ticket-links/" + a, headers=headers).status_code == 200
    assert client.get(path + a, params={"sku": "FIX-ONE"}, headers=auth).json() == {"availability": "unlinked"}
    link = client.get(LIBRARY + "/ticket-links").json()
    headers = {**SESSION, "If-Match": link["revision"]}
    assert client.put(LIBRARY + "/ticket-links/" + a, json=data["ticket_links"][0], headers=headers).status_code == 200
    assert client.get(path + a, params={"sku": "FIX-ONE"}, headers=auth).json()["availability"] == "available"


def test_staff_suggestion_only_owner_publishes_and_stale_conflicts(client):
    login(client, "owner@example.com")
    payload = fixture()
    assert client.put(LIBRARY + "/playbook", json=payload, headers=SESSION).status_code == 200
    with SessionLocal() as db:
        db.add(User(email="counter@example.com", full_name="Counter",
                    password_hash=hash_password("password123"), role="counter"))
        db.commit()
    login(client, "counter@example.com")
    base = client.get(LIBRARY + "/changes/baseline/X01").json()
    change = {"code": "X01", "base_digest": base["digest"], "reason": "We now portion by weight.",
              "ingredients": [["Portion", [["Synthetic ingredient", "3 g"]]]],
              "setup": base["setup"], "method": base["method"], "portion_bases": [1]}
    r = client.post(LIBRARY + "/changes", json=change, headers=SESSION)
    assert r.status_code == 200, r.text
    proposal = r.json()
    assert proposal["status"] == "pending"
    assert client.get(LIBRARY + "/playbook:X01").json()["recipe"]["cook_view"]["ingredients"][0][1][0][1] == "2 g"
    review = {"decision": "approve", "reason": "Verified in kitchen."}
    uri = LIBRARY + "/changes/" + proposal["id"] + "/review"
    assert client.post(uri, json=review, headers=SESSION).status_code == 403
    assert client.post(LIBRARY + "/changes", json=change, headers=SESSION).status_code == 409
    login(client, "owner@example.com")
    assert len(client.get(LIBRARY + "/changes").json()) == 1
    r = client.post(uri, json=review, headers=SESSION)
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "approved"
    assert client.post(uri, json=review, headers=SESSION).status_code == 409
    view = client.get(LIBRARY + "/playbook:X01").json()["recipe"]["cook_view"]
    assert view["ingredients"][0][1][0][1] == "3 g"
    assert view["portion_bases"] == [1]
    assert client.post(LIBRARY + "/changes", json=change, headers=SESSION).status_code == 409
    with SessionLocal() as db:
        assert db.scalar(select(func.count()).select_from(Recipe)) == 0
