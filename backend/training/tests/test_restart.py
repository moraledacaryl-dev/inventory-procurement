import json
from fastapi.testclient import TestClient

BASE = "/api/v1/training"

def test_restart_archives_only_this_learner_and_preserves_login(learner, app):
    from training.curriculum import LESSONS, VERSION
    lesson = LESSONS[0]
    enrolled = learner.post(BASE+"/enrol", json={"name":"Restart learner", "role":lesson.roles[0]})
    assert enrolled.status_code == 200, enrolled.text
    before = learner.get(BASE+"/me").json()
    first = learner.post(BASE+"/start", json={"lesson_id":lesson.id,"mode":"guided"}).json()
    store = app.state.training_store
    with store.connect() as db:
        db.execute("UPDATE attempts SET status='passed',evidence='{\"saved\":true}' WHERE id=?",(first["attempt_id"],))
        db.execute("INSERT INTO events(attempt_id,kind,detail) VALUES (?,'record_read','{}')",(first["attempt_id"],))
        db.execute("INSERT INTO exams(id,learner_id,path_id,role,curriculum_version,assessment_version,status,blueprint,result) VALUES ('restart-test-'||?, ?,?,?,?,'test','passed','{}','{\"certificate\":true}')",(before["learner"]["id"],before["learner"]["id"],before["learner"]["path_id"],lesson.roles[0],VERSION))
    other = TestClient(app, headers=dict(learner.headers))
    other.post(BASE+"/enrol",json={"name":"Other learner","role":lesson.roles[0]})
    other.post(BASE+"/start",json={"lesson_id":lesson.id,"mode":"guided"})
    untouched = other.get(BASE+"/me").json()
    assert learner.post(BASE+"/restart",json={"confirmation":"no"}).status_code == 422
    assert len(learner.get(BASE+"/me").json()["history"]) == 1
    result = learner.post(BASE+"/restart",json={"confirmation":"RESTART"})
    assert result.status_code == 200, result.text
    after = learner.get(BASE+"/me").json()
    assert after["learner"]["id"] == before["learner"]["id"]
    assert after["learner"]["role"] == before["learner"]["role"]
    assert after["assignments"] == before["assignments"]
    assert after["history"] == [] and after["attempt"] is None
    assert learner.get(BASE+"/exams").json()["history"] == []
    assert other.get(BASE+"/me").json()["history"] == untouched["history"]
    with store.connect() as db:
        archive=json.loads(db.execute("SELECT snapshot FROM course_restarts WHERE id=?",(result.json()["archive_id"],)).fetchone()[0])
    assert archive["attempts"][0]["status"] == "passed"
    assert archive["events"] and archive["exams"]
    assert (store.root / ("attempt-"+first["attempt_id"]+".sqlite")).exists()
    assert learner.post(BASE+"/start",json={"lesson_id":lesson.id,"mode":"independent"}).status_code == 409
    fresh = learner.post(BASE+"/start",json={"lesson_id":lesson.id,"mode":"guided"})
    assert fresh.status_code == 200 and fresh.json()["attempt_id"] != first["attempt_id"]
    assert TestClient(app,headers=dict(learner.headers)).post(BASE+"/restart",json={"confirmation":"RESTART"}).status_code == 401


def test_failed_restart_rolls_back_progress_and_archive(learner, app):
    from training.curriculum import LESSONS
    lesson=LESSONS[0]
    learner.post(BASE+"/enrol",json={"name":"Rollback learner","role":lesson.roles[0]})
    learner.post(BASE+"/start",json={"lesson_id":lesson.id,"mode":"guided"})
    store=app.state.training_store
    before=learner.get(BASE+"/me").json()
    with store.connect() as db:
        db.execute("CREATE TEMP TABLE unused(value TEXT)")
        db.execute("CREATE TRIGGER refuse_course_restart BEFORE DELETE ON attempts BEGIN SELECT RAISE(ABORT,'test archive failure'); END")
    try:
        failure_client=TestClient(app,headers=dict(learner.headers),cookies=learner.cookies,raise_server_exceptions=False)
        assert failure_client.post(BASE+"/restart",json={"confirmation":"RESTART"}).status_code in (500,503)
    finally:
        with store.connect() as db:db.execute("DROP TRIGGER refuse_course_restart")
    after=learner.get(BASE+"/me").json()
    assert after["history"] == before["history"] and after["attempt"]["id"] == before["attempt"]["id"]
