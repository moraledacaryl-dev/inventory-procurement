from decimal import Decimal

from app.db.session import SessionLocal
from app.models.audit_log import AuditLog
from app.models.pass6 import OperationalAccessScope
from app.models.user import User
from test_guided_counts import auth_headers, counter_headers


def setup(client, base_code="KG"):
    owner = auth_headers(client)
    root = "/api/v1"
    category = client.post(f"{root}/categories", headers=owner, json={"name": "Package test"}).json()
    unit = client.post(f"{root}/units", headers=owner, json={
        "code": base_code, "name": base_code, "precision": 3,
    }).json()
    first = client.post(f"{root}/locations", headers=owner, json={"code": "PKG-A", "name": "Package Area A"}).json()
    second = client.post(f"{root}/locations", headers=owner, json={"code": "PKG-B", "name": "Package Area B"}).json()
    item = client.post(f"{root}/items", headers=owner, json={
        "sku": "PKG-001", "name": "Synthetic testing ingredient", "category_id": category["id"], "base_unit_id": unit["id"],
    }).json()
    for index, location in enumerate((first, second)):
        assert client.post(f"{root}/stock/receipts", headers=owner, json={
            "location_id": location["id"], "idempotency_key": f"pkg-seed-{index}",
            "lines": [{"item_id": item["id"], "quantity": 5, "unit_cost": 10}],
        }).status_code == 201

    def new_count(location):
        result = client.post(f"{root}/counts", headers=owner, json={
            "location_id": location["id"], "blind_count": True, "approval_threshold": 1,
        })
        assert result.status_code == 201, result.text
        return result.json()["id"]

    first_id, second_id = new_count(first), new_count(second)
    counter = counter_headers(client)
    return owner, counter, first, first_id, second_id, item["id"], new_count


def item_url(count_id, item_id):
    return f"/api/v1/counts/{count_id}/items/{item_id}"


def assign(location):
    with SessionLocal() as db:
        user = db.query(User).filter_by(email="count-counter@example.com").one()
        db.add(OperationalAccessScope(user_id=user.id, location_id=location["id"], approval_limit=0))
        db.commit()


def test_count_package_open_and_sealed_are_one_blind_canonical_count(client):
    owner, counter, first, count, other, item, new_count = setup(client)
    url = item_url(count, item)
    body = {"package_label": "Brand A 1kg tub", "full_gross_g": "1120", "label_net_quantity": "1000", "label_net_unit": "g"}
    assert client.get(f"{url}/package-profiles", headers=counter).status_code == 403
    assign(first)
    assert client.get(f"{url}/package-profiles", headers=counter).json() == []
    assert client.get(f"{item_url(other, item)}/package-profiles", headers=counter).status_code == 403
    profile = client.post(f"{url}/package-profiles", headers=counter, json=body)
    assert profile.status_code == 200, profile.text
    profile_id = profile.json()["id"]
    again = client.post(f"{url}/package-profiles", headers=counter, json={**body, "package_label": " brand  A 1kg TUB "})
    assert again.status_code == 200 and again.json()["id"] == profile_id
    assert client.post(f"{url}/package-profiles", headers=counter, json={**body, "full_gross_g": 1130}).status_code == 409
    package = {"profile_id": profile_id, "gross_g": "500"}
    assert client.post(f"{item_url(other, item)}/package-preview", headers=owner, json=package).status_code == 422
    data = {"package_measurements": [package, {**package, "gross_g": "320"}],
            "sealed_packages": [{"profile_id": profile_id, "quantity": 2}], "direct_quantity": "0.250"}
    preview = client.post(f"{url}/package-preview", headers=counter, json=data)
    assert preview.status_code == 200, preview.text
    assert Decimal(preview.json()["counted_quantity"]) == Decimal("2.830")
    assert Decimal(preview.json()["net_weight_g"]) == Decimal("580")
    assert client.get(f"/api/v1/counts/{count}/detail", headers=counter).json()["lines"][0]["counted_quantity"] is None
    update_url = f"/api/v1/counts/{count}/entries"
    line = {"item_id": item, **data}
    assert client.put(update_url, headers=counter, json={"lines": [{**line, "counted_quantity": "10"}]}).status_code == 422
    saved = client.put(update_url, headers=counter, json={"lines": [line]})
    assert saved.status_code == 200, saved.text
    assert Decimal(saved.json()["lines"][0]["counted_quantity"]) == Decimal("2.830")
    for key in ("system_quantity", "snapshot_quantity", "live_quantity", "variance_quantity"):
        assert saved.json()["lines"][0][key] is None
    with SessionLocal() as db:
        audit = db.query(AuditLog).filter_by(action="count.entries_saved", entity_id=count).one()
        details = audit.details
        if isinstance(details, str):
            import json
            details = json.loads(details)
        record = details["package_totals"][0]
        assert record["evidence"][0]["profile"]["id"] == profile_id
        assert Decimal(record["evidence"][0]["net_weight_g"]) == Decimal("380")
    assert client.post(f"/api/v1/counts/{count}/submit", headers=counter).json()["status"] == "pending_approval"
    assert client.post(f"{url}/package-preview", headers=counter, json=package).status_code == 409
    future = new_count(first)
    assert client.get(f"{item_url(future, item)}/package-profiles", headers=counter).json()[0]["id"] == profile_id


def test_tare_open_only_milliliters_require_product_evidence(client):
    owner, _, _, count, _, item, _ = setup(client, "ML")
    url = item_url(count, item)
    def profile(body, expected=200):
        result = client.post(f"{url}/package-profiles", headers=owner, json=body)
        assert result.status_code == expected, result.text
        return result.json().get("id")
    def preview(profile_id, gross, expected=200):
        result = client.post(f"{url}/package-preview", headers=owner, json={"profile_id": profile_id, "gross_g": gross})
        assert result.status_code == expected, result.text
        return result.json()

    profile({"package_label": "mL only", "full_gross_g": 1000, "label_net_quantity": 750, "label_net_unit": "ml"}, 422)
    profile({"package_label": "False weight", "full_gross_g": 100, "label_net_quantity": 500, "label_net_unit": "g"}, 422)
    tare = profile({"package_label": "Empty tub", "empty_tare_g": 100})
    preview(tare, 350, 422)
    measured = profile({"package_label": "Empty tub with verified density", "empty_tare_g": 100, "density_g_per_ml": "1.25"})
    assert Decimal(preview(measured, 350)["counted_quantity"]) == 200
    assert Decimal(preview(measured, 100)["counted_quantity"]) == 0
    preview(measured, 99, 422)
    dual = profile({"package_label": "Dual label", "full_gross_g": 700, "label_net_quantity": 500,
                    "label_net_unit": "ml", "label_net_weight_g": 600})
    assert Decimal(preview(dual, 400)["counted_quantity"]) == 250
    preview(dual, 701, 422)


def test_piece_counts_do_not_require_or_accept_measurement_profiles(client):
    owner, counter, first, count, _, item, _ = setup(client, "EA")
    assign(first)
    url = item_url(count, item)
    assert client.post(f"{url}/package-profiles", headers=counter,
                       json={"package_label": "Irrelevant", "empty_tare_g": 100}).status_code == 422
    assert client.get(f"{item_url(count, 'not-in-count')}/package-profiles", headers=counter).status_code == 404
    saved = client.put(f"/api/v1/counts/{count}/entries", headers=counter,
                       json={"lines": [{"item_id": item, "counted_quantity": 7}]})
    assert saved.status_code == 200, saved.text
    assert Decimal(saved.json()["lines"][0]["counted_quantity"]) == 7


def test_profile_and_audit_are_atomic(client, monkeypatch):
    from app.api.routes import guided_counts

    owner, _, _, count, _, item, _ = setup(client)
    url = item_url(count, item)

    def fail_audit(*args, **kwargs):
        raise RuntimeError("synthetic audit failure")

    monkeypatch.setattr(guided_counts, "add_audit", fail_audit)
    result = client.post(f"{url}/package-profiles", headers=owner,
                         json={"package_label": "Test-only empty tub", "empty_tare_g": 100})
    assert result.status_code == 500
    assert client.get(f"{url}/package-profiles", headers=owner).json() == []
