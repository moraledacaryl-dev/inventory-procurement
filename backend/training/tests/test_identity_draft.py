from fastapi.testclient import TestClient
from fastapi import FastAPI, APIRouter, HTTPException


def test_draft(app):
    from training.identity_draft import install, PATH
    api = FastAPI()
    router = APIRouter()
    actor = dict(id="demo", role="receiver")

    def supervisor(request):
        if request.headers.get("x-training-manager-key") != "demo":
            raise HTTPException(403)

    install(router, lambda request: actor, supervisor)
    api.include_router(router, prefix="/api/v1/training")
    client = TestClient(api)
    path = "/api/v1/training"+PATH
    assert client.post(path).status_code == 403
    actor["role"] = "owner"
    assert client.post(path).status_code == 403
    client.headers["x-training-manager-key"] = "demo"
    rows = client.post(path).json()["rows"]

    def preview(batch):
        return client.post(path+"/preview", json={"rows":batch})

    assert preview([rows[0]]*2).status_code == 409
    assert preview([dict(rows[0], sku="HO-ING-DEMO-RICE-G-AAAAAA")]).status_code == 422
    assert preview([dict(rows[0], cost=0)]).status_code == 422
    assert preview([dict(rows[0], name="Other")]).status_code == 422
    assert preview(rows).json()["new_items"] == 2
    data = dict(rows=rows, preview_token=preview(rows).json()["preview_token"])
    assert client.post(path+"/apply",json=data).status_code == 422
    data["confirm_identity_only"] = True
    assert client.post(path+"/apply",json=dict(data,rows=rows[:1])).status_code == 409
    assert client.post(path+"/apply",json=data).json()["new_items"] == 2
    assert client.post(path+"/apply",json=data).json()["new_items"] == 0
    repeat = preview(rows).json()
    assert repeat["existing_items"] == 2
    assert all(row["cost_status"] == "not_verified" for row in repeat["rows"])
    actor["role"] = "receiver"
    assert preview(rows).status_code == 403
    assert client.post(path+"/apply",json=data).status_code == 403
    actor["role"] = "owner"
    client.post(path)
    assert preview(rows).json()["new_items"] == 2
    assert client.post(path+"/apply",json=data).status_code == 409
