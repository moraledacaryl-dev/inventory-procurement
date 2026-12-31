from app.core.roles import accessible_modules, has_permission, permissions_for_role


def test_login_and_module_access(client):
    login = client.post("/api/v1/auth/login", json={"email": "owner@example.com", "password": "password123"})
    assert login.status_code == 200
    token = login.json()["access_token"]

    headers = {"Authorization": f"Bearer {token}"}
    me = client.get("/api/v1/auth/me", headers=headers)
    assert me.status_code == 200
    session = me.json()
    assert session["role"] == "owner"
    assert session["permissions"] == ["*"]
    assert "purchasing" in session["accessible_modules"]
    assert "counts" in session["accessible_modules"]

    items = client.get("/api/v1/items", headers=headers)
    assert items.status_code == 200
    assert isinstance(items.json(), list)


def test_browser_session_cookie_and_logout(client):
    login = client.post(
        "/api/v1/auth/login",
        json={"email": "owner@example.com", "password": "password123"},
        headers={"X-Requested-With": "HiddenOasisInventory"},
    )
    assert login.status_code == 200
    assert "inventory_session=" in login.headers["set-cookie"]
    assert "HttpOnly" in login.headers["set-cookie"]
    assert client.get("/api/v1/auth/me").status_code == 200

    blocked = client.post("/api/v1/auth/logout")
    assert blocked.status_code == 403

    logout = client.post("/api/v1/auth/logout", headers={"X-Requested-With": "HiddenOasisInventory"})
    assert logout.status_code == 204
    assert client.get("/api/v1/auth/me").status_code == 401
    assert client.get("/api/v1/auth/me", headers={"Authorization": "Bearer " + login.json()["access_token"]}).status_code == 401


def test_role_permission_matrix():
    assert has_permission("owner", "procurement.approve")
    assert has_permission("inventory_manager", "items.read")
    assert has_permission("inventory_manager", "counts.approve")
    assert has_permission("procurement_officer", "procurement.approve")
    assert has_permission("receiver", "receiving.create")
    assert has_permission("receiver", "procurement.read")
    assert not has_permission("receiver", "procurement.approve")
    assert has_permission("counter", "counts.submit")
    assert not has_permission("counter", "counts.approve")
    assert not has_permission("counter", "suppliers.read")
    assert has_permission("viewer", "reports.read")
    assert not has_permission("viewer", "items.create")
    assert permissions_for_role("unknown-role") == []
    assert "receiving" in accessible_modules("receiver")
    assert "purchasing" in accessible_modules("receiver")
    assert "suppliers" in accessible_modules("receiver")
    assert "counts" not in accessible_modules("receiver")


def test_logout_revokes_only_selected_token_and_preserves_other_cookie(client):
    from app.core.security import decode_access_token
    from app.db.session import SessionLocal
    from app.models.user import RevokedSessionToken, User
    from app.services.session_revocation import token_fingerprint

    login = {"email": "owner@example.com", "password": "password123"}
    first = client.post("/api/v1/auth/login", json=login).json()["access_token"]
    second = client.post("/api/v1/auth/login", json=login).json()["access_token"]
    assert first != second and decode_access_token(first)["jti"] != decode_access_token(second)["jti"]
    headers = {"Authorization": "Bearer " + first}
    with SessionLocal() as db:
        before = db.query(User).filter_by(email=login["email"]).one().session_version
    # A body-selected different token is ignored. A valid second cookie is
    # preserved when its independent bearer is not the selected credential.
    response = client.post("/api/v1/auth/logout", headers=headers, json={"token": second})
    assert response.status_code == 204
    assert client.get("/api/v1/auth/me", headers=headers).status_code == 401
    assert client.get("/api/v1/items", headers=headers).status_code == 401
    assert client.get("/api/v1/auth/me").status_code == 200
    assert client.get("/api/v1/auth/me", headers={"Authorization": "Bearer " + second}).status_code == 200
    assert client.post("/api/v1/auth/logout", headers=headers).status_code == 401
    with SessionLocal() as db:
        rows = db.query(RevokedSessionToken).all()
        assert len(rows) == 1 and rows[0].fingerprint == token_fingerprint(first)
        assert rows[0].expires_at == decode_access_token(first)["exp"]
        assert db.query(User).filter_by(email=login["email"]).one().session_version == before
    client.cookies.clear()
    assert client.post("/api/v1/auth/logout").status_code == 401


def test_legacy_bearer_logout_and_bounded_expired_cleanup(client):
    from time import time
    from jose import jwt
    from app.core.config import settings
    from app.core.security import ALGORITHM, decode_access_token
    from app.db.session import SessionLocal
    from app.models.user import RevokedSessionToken
    from app.services.session_revocation import PURGE_LIMIT, token_fingerprint

    token = client.post("/api/v1/auth/login", json={
        "email": "owner@example.com", "password": "password123"}).json()["access_token"]
    now = int(time())
    legacy = {key: value for key, value in decode_access_token(token).items() if key != "jti"}
    legacy_token = jwt.encode(legacy, settings.jwt_secret, algorithm=ALGORITHM)
    expired = jwt.encode({**legacy, "exp": now - 60}, settings.jwt_secret, algorithm=ALGORITHM)
    forged = jwt.encode(legacy, "fixture-wrong-secret", algorithm=ALGORITHM)
    for invalid in (expired, forged):
        assert client.post("/api/v1/auth/logout", headers={"Authorization": "Bearer " + invalid}).status_code == 401
    with SessionLocal() as db:
        assert db.query(RevokedSessionToken).count() == 0
        for index in range(PURGE_LIMIT + 4):
            db.add(RevokedSessionToken(fingerprint=f"{index:064x}", expires_at=now - 60, revoked_at=now - 120))
        db.add(RevokedSessionToken(fingerprint="f" * 64, expires_at=now + 300, revoked_at=now))
        db.commit()
    headers = {"Authorization": "Bearer " + legacy_token}
    assert client.get("/api/v1/auth/me", headers=headers).status_code == 200
    assert client.post("/api/v1/auth/logout", headers=headers).status_code == 204
    assert client.get("/api/v1/auth/me", headers=headers).status_code == 401
    assert client.get("/api/v1/auth/me").status_code == 200
    with SessionLocal() as db:
        assert db.query(RevokedSessionToken).filter(RevokedSessionToken.expires_at < now).count() == 4
        assert db.get(RevokedSessionToken, "f" * 64) is not None
        assert db.get(RevokedSessionToken, token_fingerprint(legacy_token)) is not None
