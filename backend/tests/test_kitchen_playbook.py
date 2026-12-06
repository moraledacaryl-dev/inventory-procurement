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
