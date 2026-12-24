from decimal import Decimal

from app.core.security import hash_password
from app.services.ingredient_identity_import import identity_sku
from app.db.session import SessionLocal
from app.models.inventory import Category, Item, StockBalance, StockDocument, StockMovement, UnitOfMeasure
from app.models.classification import ItemWorkspaceAssignment
from app.models.audit_log import AuditLog
from app.models.production import Recipe, PosProductMapping
from app.models.request_department import RequestDepartmentAssignment
from app.models.user import User


def test_owner_identity_batch_atomic_and_idempotent(client):
    with SessionLocal() as db:
        db.add_all([
            UnitOfMeasure(code="G", name="Gram"), UnitOfMeasure(code="ML", name="Millilitre"),
            Category(name="Existing Ingredients"),
            User(email="manager@example.com",full_name="Manager",role="inventory_manager",password_hash=hash_password("password123")),
        ])
        db.commit()

    def login(email):
        result=client.post("/api/v1/auth/login",json={"email":email,"password":"password123"})
        assert result.status_code==200,result.text
        client.cookies.clear()
        return {"Authorization":"Bearer "+result.json()["access_token"]}

    owner=login("owner@example.com")
    manager=login("manager@example.com")
    base="/api/v1/items/identity-import"
    rows=[{"sku":identity_sku(f"Synthetic ingredient {i}","G"),"name":f"Synthetic ingredient {i}", "category":"Existing Ingredients" if i%2 else "New Ingredients","unit":"G","source_reference":f"Synthetic count sample #{i}"} for i in range(1,59)]
    rows[-1]={**rows[-1],"sku":identity_sku("Synthetic ingredient 58","ML"),"unit":"ML"}
    def preview(payload,headers=owner,status=200):
        response=client.post(base+"/preview",json={"rows":payload},headers=headers);assert response.status_code==status,response.text
        return response.json()
    def apply(payload,token,headers=owner,status=200,confirm=True):
        response=client.post(base+"/apply",json={"rows":payload,"preview_token":token,"confirm_identity_only":confirm},headers=headers);assert response.status_code==status,response.text
        return response.json()
    preview(rows,manager,403)
    plan=preview(rows)
    assert plan["new_items"]==58 and plan["new_categories"]==["New Ingredients"]
    token=plan["preview_token"]
    with SessionLocal() as db:
        assert db.query(Item).count()==0 and db.query(Category).count()==1
    apply(rows,token,manager,403)
    apply(rows,token,status=422,confirm=False)
    apply([{**rows[0],"name":"Tampered"}]+rows[1:],token,status=409)
    preview([{**rows[0],"standard_cost":0}],status=422)
    preview(rows+[rows[0]],status=409)
    preview([rows[0],{**rows[0],"name":rows[0]["name"].upper()}],status=409)
    preview([{**rows[0],"sku":rows[1]["sku"]}],status=422)
    with SessionLocal() as db:
        db.query(UnitOfMeasure).filter_by(code="ML").one().is_active=False
        db.commit()
    apply(rows,token,status=422)
    with SessionLocal() as db:
        assert db.query(Item).count()==0 and db.query(Category).count()==1
        db.query(UnitOfMeasure).filter_by(code="ML").one().is_active=True
        db.commit()

    result=apply(rows,token)
    assert result["new_items"]==58
    assert all(row["item_id"] and row["category_id"] for row in result["rows"])
    retry=apply(rows,token)
    assert retry["new_items"]==0 and retry["existing_items"]==58
    assert {row["sku"]:row["item_id"] for row in retry["rows"]}=={row["sku"]:row["item_id"] for row in result["rows"]}
    assert preview(rows)["existing_items"]==58
    edited=client.patch("/api/v1/items/"+result["rows"][0]["item_id"],json={"description":"Owner note added later"},headers=owner)
    assert edited.status_code==200,edited.text
    assert edited.json()["description"].startswith("Identity-only import: initial cost unverified")
    assert preview(rows)["existing_items"]==58
    with SessionLocal() as db:
        assert db.query(Item).count()==58 and db.query(Category).count()==2
        assert db.query(ItemWorkspaceAssignment).count()==58
        for item in db.query(Item):
            assert item.material_kind=="purchased" and item.track_stock and not item.allow_negative_stock
            assert item.standard_cost==Decimal(0) and item.minimum_stock==Decimal(0)
            assert item.department_id is None and item.default_location_id is None and item.cost_center_id is None
            assert item.description.startswith("Identity-only import: initial cost unverified")
        assert db.query(AuditLog).filter_by(action="ingredient_identity.created").count()==58
        assert db.query(StockBalance).count()==db.query(StockMovement).count()==db.query(StockDocument).count()==0
        assert db.query(Recipe).count()==db.query(PosProductMapping).count()==db.query(RequestDepartmentAssignment).count()==0
        item=db.query(Item).filter_by(sku=rows[0]["sku"]).one()
        item.name="Different identity"
        db.commit()
    preview(rows,status=409)
    with SessionLocal() as db:
        assert db.query(Item).count()==58


def test_concurrent_identical_apply_is_new_only(client):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier
    from fastapi.testclient import TestClient
    from app.main import app

    with SessionLocal() as db:
        db.add(UnitOfMeasure(code="G",name="Gram"));db.commit()
    login=client.post("/api/v1/auth/login",json={"email":"owner@example.com","password":"password123"})
    assert login.status_code==200
    header={"Authorization":"Bearer "+login.json()["access_token"]}
    row={"sku":identity_sku("Synthetic concurrent item","G"),"name":"Synthetic concurrent item","category":"Synthetic race category","unit":"G","source_reference":"Synthetic reference"}
    base="/api/v1/items/identity-import"
    token=client.post(base+"/preview",json={"rows":[row]},headers=header).json()["preview_token"]
    body={"rows":[row],"preview_token":token,"confirm_identity_only":True}
    synchronized=Barrier(2)

    def submit():
        with TestClient(app) as concurrent:
            synchronized.wait(timeout=10)
            result=concurrent.post(base+"/apply",json=body,headers=header)
            assert result.status_code==200,result.text
            return result.json()

    with ThreadPoolExecutor(max_workers=2) as pool:
        results=list(pool.map(lambda _:submit(),range(2)))
    assert sorted(r["new_items"] for r in results)==[0,1]
    assert results[0]["rows"][0]["item_id"]==results[1]["rows"][0]["item_id"]
    with SessionLocal() as db:
        assert db.query(Item).count()==db.query(Category).count()==1
        assert db.query(StockMovement).count()==0
