from uuid import uuid4

from sqlalchemy import func, select

from app.core.security import hash_password
from app.db.session import SessionLocal
from app.models.inventory import Location, StockMovement
from app.models.production import PosProductMapping, ProductionBatch
from app.models.user import User
from test_kitchen_playbook import fixture, LIBRARY, SESSION, login

PATH = "/api/v1/prep-planning/X01"
INGREDIENTS = [{"name": "Cream", "quantity": 600, "unit": "mL"}]


def enter(client, email):
    login(client, email)
    return {**SESSION, "X-Prep-Actor": client.get("/api/v1/auth/me").json()["id"]}


def test_baseline_and_observations_do_not_post_stock_or_pos(client):
    assert client.get(PATH).status_code == 401
    owner = enter(client, "owner@example.com")
    data = fixture()
    assert client.put(LIBRARY + "/playbook", json=data, headers=owner).status_code == 200
    with SessionLocal() as db:
        area = Location(code="PREP-TEST", name="Synthetic Kitchen")
        db.add(area)
        for email, role in [("prep@example.com", "counter"), ("other@example.com", "counter"), ("view@example.com", "viewer")]:
            db.add(User(email=email, full_name=email, role=role, password_hash=hash_password("password123")))
        db.commit()
        loc = area.id
    edition = {"edition": data["edition"]}
    baseline = {"name": "Cream sauce", "ingredients": INGREDIENTS, "servings": 6}
    assert client.put(PATH + "/baseline", json=baseline, params=edition, headers=owner).status_code == 200
    record = {"id": str(uuid4()), "location_id": loc, "name": "Cream sauce",
              "actual_servings": 9, "expected_servings": 10, "ingredients": [{"name": "Cream", "quantity": 1000, "unit": "mL"}]}
    staff = enter(client, "prep@example.com")
    assert client.get(PATH).json()["baseline"] == baseline
    assert client.put(PATH + "/baseline", json=baseline, params=edition, headers=staff).status_code == 403
    assert client.post(PATH + "/observations", json=record, params=edition, headers=owner).status_code == 409
    assert client.post(PATH + "/observations", json=dict(record, location_id="unknown"), params=edition, headers=staff).status_code == 422
    saved = client.post(PATH + "/observations", json=record, params=edition, headers=staff)
    assert saved.status_code == 201, saved.text
    assert saved.json()["recorded_at"] and saved.json()["actual_servings"] == 9
    retry = client.post(PATH + "/observations", json=record, params=edition, headers=staff)
    assert retry.json() == saved.json()
    assert client.post(PATH + "/observations", json=dict(record, actual_servings=8), params=edition, headers=staff).status_code == 409
    assert len(client.get(PATH).json()["entries"]) == 1
    enter(client, "other@example.com")
    assert client.get(PATH).json()["entries"] == []
    viewer = enter(client, "view@example.com")
    assert client.post(PATH + "/observations", json=record, params=edition, headers=viewer).status_code == 403
    enter(client, "owner@example.com")
    assert client.get(PATH).json()["entries"][0]["expected_servings"] == 10
    assert client.put(LIBRARY + "/playbook", json=dict(data, edition="New"), headers=owner).status_code == 200
    assert client.get(PATH).json()["baseline"] is None
    assert client.get(PATH).json()["entries"][0]["edition"] == data["edition"]
    assert client.put(PATH + "/baseline", json=baseline, params=edition, headers=owner).status_code == 409
    with SessionLocal() as db:
        for model in (PosProductMapping, StockMovement, ProductionBatch):
            assert db.scalar(select(func.count()).select_from(model)) == 0
