"""Supervisor-opened, owner-only sample database. No learner history changes."""
from secrets import token_urlsafe
from threading import Lock
from time import monotonic

from fastapi import HTTPException, Request, Response
from sqlalchemy.orm import Session
from training.identity_adapter import new_database
from training import identity_service as service

PATH = "/owner-ingredient-identities"
COOKIE = "training_identity_practice"


def samples():
    return [dict(name=name, sku=service.identity_sku(name, unit), unit=unit,
                 category=category, source_reference=source)
            for name, unit, category, source in (
                ("Demo rice", "G", "Grains", "Practice 01"),
                ("Demo oil", "ML", "Oils", "Practice 02"))]


def install(router, identity, require_manager):
    sessions = {}
    lock = Lock()

    def owner(request):
        learner = identity(request)
        if learner["role"] != "owner":
            raise HTTPException(403, "This exercise is for the owner.")
        now = monotonic()
        for key in list(sessions):
            if sessions[key]["expires"] <= now:
                sessions.pop(key)["engine"].dispose()
        return learner["id"]

    @router.post(PATH)
    def open_practice(request: Request, response: Response):
        with lock:
            uid = owner(request)
            require_manager(request)
            if uid in sessions:
                sessions.pop(uid)["engine"].dispose()
            token = token_urlsafe()
            sessions[uid] = dict(token=token, expires=monotonic()+900, engine=new_database())
            response.set_cookie(COOKIE, token, httponly=True, samesite="strict", max_age=900,
                                secure=request.url.scheme == "https", path="/api/v1/training"+PATH)
            return {"rows": samples()}

    def execute(request, payload):
        with lock:
            state = sessions.get(owner(request))
            if not state or request.cookies.get(COOKIE) != state["token"]:
                raise HTTPException(403, "Ask your supervisor to open practice again.")
            rows = payload.rows
            allowed = [service.IngredientIdentity(**sample).model_dump(exclude={"sku"})
                       for sample in samples()]
            if any(row.model_dump(exclude={"sku"}) not in allowed for row in rows):
                raise HTTPException(422, "Use only the sample file from this lesson.")
            actor = state["token"]
            with Session(state["engine"]) as db:
                if isinstance(payload, service.IdentityApply):
                    service.check_preview_token(rows, actor, payload.preview_token)
                    service.lock_catalogue(db)
                    plan = service.plan_identity_batch(db, rows)
                    result = service.apply_identity_batch(db, plan, "training-owner")
                    db.commit()
                    return result
                plan = service.plan_identity_batch(db, rows)
                return {**service.describe_plan(plan), "preview_token": service.preview_token(rows, actor)}

    @router.post(PATH+"/preview")
    def preview(request: Request, payload: service.IdentityBatch):
        return execute(request, payload)

    @router.post(PATH+"/apply")
    def apply(request: Request, payload: service.IdentityApply):
        return execute(request, payload)
