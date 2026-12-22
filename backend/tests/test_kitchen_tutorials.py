from datetime import timedelta
from sqlalchemy import select
from app.core.security import hash_password
from app.db.session import SessionLocal
from app.models.user import User, utcnow
from app.models.tutorial import TutorialAssignment
from test_kitchen_playbook import login, SESSION

PATH="/api/v1/tutorials"

def test_owner_assignment_and_contiguous_playback(client):
    assert client.get(PATH).status_code==401
    with SessionLocal() as db:
        for e in ("cook","other"):
            db.add(User(email=e+"@example.com", full_name=e, password_hash=hash_password("password123"), role="counter"))
        db.add(User(email="invalid@example.com",full_name="Legacy no permission",password_hash=hash_password("password123"),role="legacy"))
        db.commit()
        ineligible=db.scalar(select(User.id).where(User.email=="invalid@example.com"))
        assigned=db.scalar(select(User.id).where(User.email=="cook@example.com"))
    login(client,"owner@example.com")
    body={"title":"Kitchen lesson","url":"https://youtu.be/M7lc1UVf-VE","duration":10,"user_ids":[assigned]}
    assert client.post(PATH,json=body).status_code==403
    assert ineligible not in [row["id"] for row in client.get(PATH+"/staff").json()]
    assert client.post(PATH,json=dict(body,user_ids=[ineligible]),headers=SESSION).status_code==422
    for url in ("https://youtube.com.evil.example/watch?v=M7lc1UVf-VE","javascript:alert(1)","https://youtube.com/playlist?list=x"):
        assert client.post(PATH,json=dict(body,url=url),headers=SESSION).status_code==422
    created=client.post(PATH,json=body,headers=SESSION)
    assert created.status_code==200,created.text
    id=created.json()["id"]
    assert len(client.get(PATH+"/overview").json()[0]["staff"])==1
    login(client,"other@example.com")
    assert client.get(PATH).json()==[]
    assert client.get(PATH+"/overview").status_code==403
    assert client.post(PATH+"/"+id+"/progress",json={"start":0,"end":10,"duration":10,"actor_id":client.get("/api/v1/auth/me").json()["id"]},headers=SESSION).status_code==404
    login(client,"cook@example.com")
    assert client.post(PATH,json=body,headers=SESSION).status_code==403
    def sample(a,b,length=10):
        response=client.post(PATH+"/"+id+"/progress",json={"start":a,"end":b,"duration":length,"actor_id":assigned},headers=SESSION)
        assert response.status_code==200,response.text
        return response.json()
    def rewind_clock():
        with SessionLocal() as db:
            row=db.get(TutorialAssignment,(id,assigned))
            row.last_seen=utcnow()-timedelta(seconds=2)
            db.commit()
    assert sample(0,10)["percent"]==0
    rewind_clock()
    assert sample(0,3)["percent"]==0
    rewind_clock()
    assert sample(0,0)["percent"]==0
    rewind_clock()
    assert sample(0,4)["percent"]==40
    rewind_clock()
    assert sample(4,8)["percent"]==80
    rewind_clock()
    assert sample(8,10)["completed_at"]
    rewind_clock()
    assert sample(8,10)["watched_seconds"]==10
    login(client,"owner@example.com")
    assert client.get(PATH+"/overview").json()[0]["staff"][0]["percent"]==100
    assert client.post(PATH+"/"+id+"/archive",headers=SESSION).status_code==200
    login(client,"cook@example.com")
    assert client.get(PATH).json()==[]
