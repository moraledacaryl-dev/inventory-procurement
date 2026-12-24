from fastapi.testclient import TestClient
from training.identity_draft import install
from fastapi import FastAPI, APIRouter, HTTPException


def test_draft():
    app = FastAPI()
    router = APIRouter()
    actor = dict(id="demo", role="receiver")

    def supervisor(request):
        if request.headers.get("x-training-manager-key") != "demo":
            raise HTTPException(403)

    install(router, lambda request: actor, supervisor)
    app.include_router(router)
    client = TestClient(app)

    def step(action, **fields):
        return client.post("/owner-ingredient-identities", json=dict(action=action, **fields))

    assert step("open").status_code == 403
    actor["role"] = "owner"
    assert step("open").status_code == 403
    client.headers["x-training-manager-key"] = "demo"
    session = step("open").json()["session"]
    first = step("preview", session=session).json()
    second = step("preview", session=session).json()
    assert first["rows"] == second["rows"]
    assert step("apply", session=session, preview=first["preview"], confirmed=True).status_code == 409
    args = dict(session=session, preview=second["preview"])
    assert step("apply", **args).status_code == 409
    assert step("apply", **args, confirmed=True, cost=0).status_code == 422
    assert step("apply", **args, confirmed=True).json() == {"created": 2, "existing": 0}
    assert step("apply", **args, confirmed=True).status_code == 409
    repeat = step("preview", session=session).json()
    assert all(row["cost"] == "Not verified" and row["action"] == "Already created"
               for row in repeat["rows"])
    assert step("apply", session=session, preview=repeat["preview"], confirmed=True).json()["created"] == 0
    actor["role"] = "receiver"
    assert step("preview", session=session).status_code == 403
