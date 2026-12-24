"""Temporary owner review. No registry, stock engine or upload access."""
from secrets import token_urlsafe
from threading import Lock
from time import monotonic
from typing import Literal

from fastapi import HTTPException, Request
from pydantic import BaseModel, ConfigDict, StrictBool

ROWS = [
    dict(name="Demo rice", sku="HO-ING-DEMO-RICE-G-AAC101", category="Grains",
         unit="G", source_reference="Practice 01"),
    dict(name="Demo oil", sku="HO-ING-DEMO-OIL-ML-AAC102", category="Oils",
         unit="ML", source_reference="Practice 02"),
]


class Step(BaseModel):
    model_config = ConfigDict(extra="forbid")
    action: Literal["open", "preview", "apply"]
    session: str = ""
    preview: str = ""
    confirmed: StrictBool = False


def install(router, identity, require_manager):
    sessions = {}
    lock = Lock()

    @router.post("/owner-ingredient-identities")
    def practice(step: Step, request: Request):
        learner = identity(request)
        if learner["role"] != "owner":
            raise HTTPException(403, "This exercise is for the owner.")
        uid = learner["id"]
        with lock:
            now = monotonic()
            for key in list(sessions):
                if sessions[key]["expires"] <= now:
                    del sessions[key]
            if step.action == "open":
                require_manager(request)
                token = token_urlsafe()
                sessions[uid] = dict(token=token, expires=now + 900, items={}, preview=None)
                return {"session": token}
            state = sessions.get(uid)
            if not state or state["token"] != step.session:
                raise HTTPException(403, "Ask your supervisor to open practice again.")
            items = state["items"]
            if step.action == "preview":
                state["preview"] = token_urlsafe()
                return {"preview": state["preview"], "rows": [
                    {**row, "cost": "Not verified",
                     "action": "Already created" if row["sku"] in items else "Create"}
                    for row in ROWS]}
            if not step.confirmed or not step.preview or state["preview"] != step.preview:
                raise HTTPException(409, "Preview and confirm these items again.")
            state["preview"] = None
            before = len(items)
            for row in ROWS:
                items.setdefault(row["sku"], {**row, "cost": None})
            return {"created": len(items) - before, "existing": before}
