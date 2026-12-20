from datetime import datetime, timezone
from uuid import uuid4

from sqlalchemy import func, select

from app.core.security import hash_password
from app.db.session import SessionLocal
from app.models.inventory import Location, StockMovement
from app.models.pass6 import OperationalAccessScope
from app.models.prep_planning import PrepReviewReceipt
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
        for email, role in [("prep@example.com", "counter"), ("other@example.com", "counter"), ("view@example.com", "viewer"), ("prepared-review@example.com", "inventory_manager")]:
            db.add(User(email=email, full_name=email, role=role, password_hash=hash_password("password123")))
        second = Location(code="PREP-OTHER", name="Different location")
        db.add(second)
        db.flush()
        cook = db.scalar(select(User).where(User.email == "prep@example.com"))
        manager = db.scalar(select(User).where(User.email == "prepared-review@example.com"))
        db.add(OperationalAccessScope(user_id=cook.id, location_id=area.id))
        db.add(OperationalAccessScope(user_id=manager.id, location_id=area.id))
        db.commit()
        loc = area.id
        other_loc = second.id
    edition = {"edition": data["edition"]}
    baseline = {"name": "Cream sauce", "ingredients": INGREDIENTS, "servings": 6}
    assert client.put(PATH + "/baseline", json=baseline, params=edition, headers=owner).status_code == 200
    record = {"id": str(uuid4()), "location_id": loc, "name": "Cream sauce",
              "batch_label": "CARB-TEST-01", "prepared_at": datetime.now(timezone.utc).isoformat(),
              "actual_servings": 9, "expected_servings": 10, "lot_evidence": "Cream LOT-A", "ingredients": [{"name": "Cream", "quantity": 1000, "unit": "mL"}]}
    staff = enter(client, "prep@example.com")
    assert client.get(PATH).json()["baseline"] == baseline
    assert client.put(PATH + "/baseline", json=baseline, params=edition, headers=staff).status_code == 403
    assert client.post(PATH + "/observations", json=record, params=edition, headers=owner).status_code == 409
    assert [l["id"] for l in client.get(PATH).json()["locations"]] == [loc]
    assert client.post(PATH + "/observations", json=dict(record, location_id=other_loc), params=edition, headers=staff).status_code == 403
    saved = client.post(PATH + "/observations", json=record, params=edition, headers=staff)
    assert saved.status_code == 201, saved.text
    assert saved.json()["recorded_at"] and saved.json()["actual_servings"] == 9
    retry = client.post(PATH + "/observations", json=record, params=edition, headers=staff)
    assert retry.json() == saved.json()
    assert client.post(PATH + "/observations", json=dict(record, actual_servings=8), params=edition, headers=staff).status_code == 409
    assert len(client.get(PATH).json()["entries"]) == 1
    other = enter(client, "other@example.com")
    duplicate = client.post(PATH + "/observations", json=dict(record, id=str(uuid4()), batch_label="carb-test-01"),
                            params=edition, headers=other)
    assert duplicate.status_code == 409 and duplicate.json()["detail"]["code"] == "PREP_BATCH_ALREADY_LOGGED"
    different_card = client.post("/api/v1/prep-planning/X02/observations",
                                 json=dict(record, id=str(uuid4())), params=edition, headers=other)
    assert different_card.status_code == 409
    alternate_location = client.post(PATH + "/observations", json=dict(record, id=str(uuid4()), location_id=other_loc),
                                     params=edition, headers=other)
    assert alternate_location.status_code == 201
    assert len(client.get(PATH).json()["entries"]) == 1  # only the other location's own entry
    viewer = enter(client, "view@example.com")
    assert client.post(PATH + "/observations", json=record, params=edition, headers=viewer).status_code == 403
    queue_path = "/api/v1/prep-planning/review/queue"
    receipt_path = "/api/v1/prep-planning/review/" + record["id"] + "/receipt"
    assert client.get(queue_path).status_code == 403
    assert client.put(receipt_path, json={}, headers=viewer).status_code == 403
    manager = enter(client, "prepared-review@example.com")
    queue = client.get(queue_path)
    assert queue.status_code == 200, queue.text
    assert [row["id"] for row in queue.json()["rows"]] == [record["id"]]
    row = queue.json()["rows"][0]
    assert row["location_name"] == "Synthetic Kitchen" and row["ingredients"] == record["ingredients"]
    assert row["actual_servings"] == 9 and row["lot_evidence"] == "Cream LOT-A"
    assert row["posting_blockers"] and row["review"] is None
    other_receipt = receipt_path.replace(record["id"], alternate_location.json()["id"])
    assert client.put(other_receipt, json={}, headers=manager).status_code == 404
    assert client.put(receipt_path, json={}, headers=owner).status_code == 409
    marked = client.put(receipt_path, json={"note": "Verify recipe mapping"}, headers=manager)
    assert marked.status_code == 200, marked.text
    retry_review = client.put(receipt_path, json={"note": "Verify recipe mapping"}, headers=manager)
    assert retry_review.json() == marked.json()
    assert client.put(receipt_path, json={"note": "Alter receipt"}, headers=manager).status_code == 409
    assert client.get(queue_path).json()["rows"] == []
    reviewed = client.get(queue_path, params={"status": "reviewed"}).json()["rows"]
    assert [row["id"] for row in reviewed] == [record["id"]]
    assert reviewed[0]["review"]["note"] == "Verify recipe mapping"
    staff = enter(client, "prep@example.com")
    assert client.get(queue_path).status_code == 403
    assert client.put(receipt_path, json={}, headers=staff).status_code == 403
    assert client.post(PATH + "/observations", json=record, params=edition, headers=staff).json() == saved.json()
    enter(client, "owner@example.com")
    assert len(client.get(queue_path).json()["rows"]) == 1
    assert {r["expected_servings"] for r in client.get(PATH).json()["entries"]} == {10}
    assert client.put(LIBRARY + "/playbook", json=dict(data, edition="New"), headers=owner).status_code == 200
    assert client.get(PATH).json()["baseline"] is None
    assert client.get(PATH).json()["entries"][0]["edition"] == data["edition"]
    assert client.put(PATH + "/baseline", json=baseline, params=edition, headers=owner).status_code == 409
    with SessionLocal() as db:
        assert db.scalar(select(func.count()).select_from(PrepReviewReceipt)) == 1
        for model in (PosProductMapping, StockMovement, ProductionBatch):
            assert db.scalar(select(func.count()).select_from(model)) == 0
