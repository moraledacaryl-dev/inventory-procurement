def complete_temporary_login(client, response, temporary):
    assert response.status_code == 200, response.text
    if not response.json()["user"]["password_change_required"]:
        return response
    result = client.post("/api/v1/auth/change-password", headers={"Authorization": "Bearer " + response.json()["access_token"]},
                         json={"current_password": temporary, "new_password": temporary+"-personal"})
    assert result.status_code == 200, result.text
    return result
