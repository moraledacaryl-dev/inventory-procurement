from test_guided_counts import auth_headers,seed_count_context

def test_password_change_and_reset_gate(client):
    owner=auth_headers(client);location,_=seed_count_context(client,owner)
    temporary="synthetic-initial-password"
    created=client.post("/api/v1/users",headers=owner,json={"email":"rotation@example.com","full_name":"Rotation Test","password":temporary,"role":"counter","location_ids":[location["id"]]}).json()
    assert created["password_change_required"]
    def login(password):
        return client.post("/api/v1/auth/login",json={"email":"rotation@example.com","password":password})
    def bearer(response):
        return {"Authorization":"Bearer "+response.json()["access_token"]}
    early=bearer(login(temporary))
    assert client.get("/api/v1/auth/me",headers=early).json()["permissions"]==[]
    for path in ("/counts/locations","/recipe-library","/counts/workspace","/counts/unknown/offline-pack"):
        response=client.get("/api/v1"+path,headers=early)
        assert response.status_code==403 and response.json()["detail"]["code"]=="PASSWORD_CHANGE_REQUIRED"
    change="/api/v1/auth/change-password"
    assert client.post(change,headers=early,json={"current_password":temporary,"new_password":temporary}).status_code==422
    assert client.post(change,headers=early,json={"current_password":"incorrect-password","new_password":"personal-password-123"}).status_code==400
    personal="personal-password-123"
    current=bearer(client.post(change,headers=early,json={"current_password":temporary,"new_password":personal}))
    assert client.get("/api/v1/counts/locations",headers=early).status_code==401
    assert client.get("/api/v1/counts/locations",headers=current).status_code==200
    assert login(temporary).status_code==401
    reset=f"/api/v1/users/{created['id']}/temporary-password"
    assert client.post(reset,headers=current,json={"password":"synthetic-second-temporary"}).status_code==403
    assert client.post(reset,headers=owner,json={"password":"synthetic-second-temporary"}).status_code==200
    assert client.get("/api/v1/counts/locations",headers=current).status_code==401
    assert login(personal).status_code==401
    reset_session=bearer(login("synthetic-second-temporary"))
    assert client.get("/api/v1/recipe-library",headers=reset_session).status_code==403
    # Existing owner remains functional and cannot be reset using staff controls.
    owner_id=client.get("/api/v1/auth/me",headers=owner).json()["id"]
    assert client.post(f"/api/v1/users/{owner_id}/temporary-password",headers=owner,json={"password":"synthetic-owner-reset"}).status_code==409
