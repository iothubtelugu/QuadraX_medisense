"""End-to-end API tests using isolated synthetic profiles and virtual time."""
from datetime import datetime
import json

import pytest
from fastapi.testclient import TestClient

from app import create_app

A = "/api/patients/MED-001"
B = "/api/patients/MED-002"
W = "/api/caregiver/watch"


@pytest.fixture
def client(tmp_path):
    with TestClient(create_app(tmp_path, enable_scheduler=False)) as c:
        yield c


def state(c, patient=A):
    res = c.get(patient + "/state")
    assert res.status_code == 200, res.text
    return res.json()


def post(c, url, payload=None):
    response = c.post(url, json=payload or {})
    assert response.is_success, response.text
    return response.json()


def setup_plan(c, patient=A):
    unit = c.app.state.directory.units[patient.split("/")[-1]].state
    unit.clock.pause()
    unit.clock.set_datetime(datetime(2031, 5, 1, 11, 0))
    rows = state(c, patient)["schedules"]
    post(c, patient+"/schedule", {"schedules": [dict(r,enabled=False) for r in rows]})
    return {"name":"Lunch","steps":[
        dict(slot=1,medicine=rows[0]["medicine"],anchor="lunch",relation="before",offset=30,quantity=2),
        dict(slot=2,medicine=rows[1]["medicine"],anchor="lunch",offset=60,quantity=1,requires_ack=True),
        dict(slot=3,medicine=rows[2]["medicine"],anchor="previous",offset=60,quantity=3,requires_ack=True)]}


def test_profile_lifecycle_and_lock(client):
    c = client
    assert c.get("/api/patients").json()["counts"]["total"] == 3
    pid = post(c,"/api/patients",{"name":"Delta"})["patient_id"]
    url = "/api/patients/"+pid
    assert c.delete(url+"?confirm="+pid).status_code == 409
    assert c.put(url,json={"active":False,"name":"New name"}).is_success
    assert c.post(url+"/demo/trigger",json={"slot":1}).status_code == 409
    assert c.delete(url+"?confirm=wrong").status_code == 409
    assert c.delete(url+"?confirm="+pid).is_success
    assert c.get(url+"/state").status_code == 404
    assert c.get(B+"/patients/MED-001/state").status_code == 404
    post(c,"/api/auth/lock")
    for path in (B+"/state",W+"/state","/api/patients","/api/state"):
        assert c.get(path).status_code == 401


def test_scope_clock_stock_schedule_and_export(client):
    c=client
    post(c,B+"/schedule",dict(slot=1,medicine="Blue",time="05:00",enabled=True))
    post(c,B+"/clock",dict(action="pause"))
    assert not state(c)["virtual_clock"]["paused"]
    assert state(c)["schedules"][0]["medicine"] != "Blue"
    post(c,B+"/demo/trigger",{"slot":1})
    assert state(c,B)["slots"][0]["inventory"]["remaining"]==12
    post(c,B+"/demo/ir-passage",{"slot":1})
    assert c.post(B+"/demo/ir-passage",json={"slot":1}).status_code==409
    assert state(c,B)["slots"][0]["inventory"]["remaining"]==11
    assert state(c)["slots"][0]["inventory"]["remaining"]==12
    assert all(x["patient_id"]=="MED-002" for key in ("schedules","events","slots") for x in state(c,B)[key])
    assert "MED-002" in c.get(B+"/reports/export.csv").text
    assert "Blue" not in c.get(A+"/reports/export.csv").text


def test_steps_preview_update_ack_and_remove(client):
    c=client
    body=setup_plan(c)
    preview=post(c,A+"/sequences?preview=true",body)
    assert [i["time"] for i in preview["timeline"] if i["kind"]=="dose"]==["12:30","14:00","15:00"]
    assert not state(c)["plan"]["sequences"]
    saved=post(c,A+"/sequences",body)
    url=A+"/sequences/"+saved["sequence_id"]
    assert c.put(url+"?revision=0",json=body).status_code==409
    assert c.put(url,json=body).is_success
    assert c.put(A+"/meals",json=dict(breakfast="07:00",lunch="13:15",dinner="20:00")).is_success
    assert state(c)["next_medication"]["time"]=="12:45"
    assert not state(c,B)["plan"]["sequences"]
    for slot,n in enumerate([2,1,3],1):
        post(c,A+"/clock",{"action":"next_dose"})
        assert state(c)["slots"][slot-1]["state"]=="DISPENSED"
        post(c,A+"/demo/ir-passage",{"slot":slot})
        post(c,A+"/device/ack",{"slot":slot})
        assert state(c)["slots"][slot-1]["inventory"]["remaining"]==12-n
    assert c.delete(url).is_success
    assert state(c)["next_medication"] is None


@pytest.mark.parametrize("mode", ["missed","fault","insufficient","revision"])
def test_prerequisite_blocks_without_rescheduling(client,mode):
    c=client
    body=setup_plan(c)
    if mode=="insufficient":
        body["steps"][0]["quantity"]=13
    result=post(c,A+"/sequences",body)
    if mode=="insufficient":
        assert any(r.get("warning") for r in result["timeline"])
    post(c,A+"/clock",{"action":"next_dose"})
    if mode in ("missed","revision"):
        post(c,A+"/demo/ir-passage",{"slot":1})
    if mode=="revision":
        post(c,A+"/device/ack",{"slot":1})
        assert c.put(A+"/sequences/"+result["sequence_id"],json=body).is_success
    post(c,A+"/clock",{"action":"advance","seconds":5400})
    s=state(c)
    assert s["slots"][1]["state"]=="SCHEDULED"
    assert s["slots"][1]["inventory"]["remaining"]==12
    assert s["slots"][0]["inventory"]["remaining"]==(10 if mode in ("missed","revision") else 12)
    assert [e["schedule_key"] for e in s["events"] if e["event_type"]=="SEQUENCE_REVIEW"]==["2031-05-01_14:00"]
    assert any(a["type"]=="SEQUENCE_REVIEW" for a in c.get(W+"/notifications").json()["notifications"])
    assert c.post(A+"/demo/trigger",json={"slot":2}).status_code==409


@pytest.mark.parametrize("patch", [dict(offset=-1),dict(offset=1000),dict(slot=5),dict(anchor="previous"),
                                     dict(quantity=0),dict(anchor="fixed"),dict(anchor="unknown"),
                                     dict(medicine="Wrong"),dict(requires_ack=True)])
def test_invalid_plan_is_atomic(client,patch):
    body=setup_plan(client)
    body["steps"][0].update(patch)
    assert client.post(A+"/sequences",json=body).status_code==422
    assert not state(client)["plan"]["sequences"]


def test_persistence_conflict_and_backup(tmp_path):
    with TestClient(create_app(tmp_path,False)) as c:
        body=setup_plan(c,B)
        post(c,B+"/sequences",body)
        assert c.post(B+"/sequences",json=body).status_code==422
        post(c,B+"/tft/page",{"page":"meals"})
        c.put(B,json={"name":"Beta test"})
        backup=post(c,B+"/system/backup",{"label":"plan"})
        c.put(B,json={"name":"Changed"})
        post(c,B+"/tft/page",{"page":"home"})
        assert not c.post(A+"/system/restore",json={"backup_id":backup["backup_id"]}).is_success
        post(c,B+"/system/restore",{"backup_id":backup["backup_id"]})
    with TestClient(create_app(tmp_path,False)) as c:
        data=state(c,B)
        assert data["patient_profile"]["name"]=="Beta test"
        assert data["tft"]["page"]=="meals"
        assert data["plan"]["sequences"][0]["steps"][1]["requires_ack"]
        assert state(c)["tft"]["page"]=="home"


def test_migration_twice(tmp_path):
    previous=[{"event_type":"STOCK_REFILLED","id":"old","time":"10:22","date":"2030-01-01",
               "medicine":"Demo","stock":[7,13,21,35]}]
    (tmp_path/"events.json").write_text(json.dumps(previous))
    for _ in range(2):
        with TestClient(create_app(tmp_path,False)) as c:
            assert [e["id"] for e in state(c)["events"]]==["old"]
            assert [s["inventory"]["remaining"] for s in state(c)["slots"]]==previous[0]["stock"]
            assert not state(c,B)["events"]


def test_sockets_animation_emergency_and_ack(client):
    c=client
    with c.websocket_connect("/ws/care") as watch,c.websocket_connect("/ws/MED-002") as device:
        assert watch.receive_json()["data"]["counts"]["total"]==3
        assert device.receive_json()["data"]["patient_id"]=="MED-002"
        c.put("/api/caregiver/animation",json={"mode":"off"})
        assert watch.receive_json()["data"]["animation"]=="off"
        post(c,B+"/device/emergency")
        data=device.receive_json()["data"]
        assert data["tft"]["page"]=="emergency"
        event=watch.receive_json()
        assert event["patient_id"]=="MED-002"
        alert=event["data"]["notifications"][0]
        post(c,W+"/notifications/"+alert["notification_id"]+"/ack")
        assert state(c,B)["emergency_active"] and not state(c)["emergency_active"]
        assert c.post(B+"/tft/page",json={"page":"inventory"}).status_code==409
        post(c,A+"/device/emergency")
        assert c.get(W+"/state").json()["counts"]["emergencies"]==2
        post(c,B+"/device/resolve",{"type":"EMERGENCY_SOS","notes":"Simulated check"})
        assert state(c)["emergency_active"] and not state(c,B)["emergency_active"]
    with c.websocket_connect("/ws/MED-002") as ws:
        assert ws.receive_json()["data"]["animation"]=="off"



def test_wrong_patient_payload_cannot_mutate(client):
    c=client
    before=state(c,B)
    assert c.post(B+"/schedule",json={"schedules":state(c)["schedules"]}).status_code==409
    assert c.post(B+"/demo/trigger",json=dict(patient_id="MED-001",slot=1)).status_code==409
    assert c.get(B+"/state?patient_id=MED-003").status_code==409
    assert state(c,B)["events"]==before["events"]
    assert state(c,B)["schedules"]==before["schedules"]


def test_archived_records_and_initial_recovery_file(tmp_path):
    import zipfile
    initial=b"[]"
    (tmp_path/"events.json").write_bytes(initial)
    with TestClient(create_app(tmp_path,False)) as c:
        assert all(not row["enabled"] for row in state(c,"/api/patients/"+post(
            c,"/api/patients",dict(name="Delta"))["patient_id"])["schedules"])
        post(c,B+"/device/emergency")
        assert c.put(B,json={"active":False}).status_code==409
        post(c,B+"/device/resolve",{"type":"EMERGENCY_SOS","notes":"Checked"})
        c.put(B,json={"active":False})
        assert c.delete(B+"?confirm=MED-002").is_success
    with TestClient(create_app(tmp_path,False)) as c:
        assert c.get(B).status_code==404
        assert c.get(B+"/state").status_code==404
        assert (tmp_path/"profiles"/"MED-002"/"events.json").exists()
    with zipfile.ZipFile(tmp_path/"before-v3.zip") as archive:
        assert archive.read("events.json")==initial


def test_fixed_and_relative_validation(client):
    c=client
    plan=setup_plan(c)
    plan["steps"][0].update(anchor="fixed",time="12:00",offset=0)
    post(c,A+"/sequences",plan)
    row=state(c)["schedules"][3]
    assert c.post(A+"/schedule",json=dict(slot=4,medicine=row["medicine"],time="12:00",enabled=True)).status_code==422
    assert c.put(A+"/meals",json={"breakfast":"08:00","dinner":"20:00"}).status_code==422
    assert c.put(A+"/meals",json={"breakfast":"08:00","lunch":"10:00","dinner":"20:00"}).status_code==422
    assert state(c)["plan"]["meals"]["lunch"]=="13:00"
    assert state(c)["next_medication"]["time"]=="12:00"


def test_event_replay_tft_metadata_and_v3_sequence_events(client):
    c = client
    body = setup_plan(c)
    post(c, A + "/sequences", body)
    # Trigger step 1, pass IR, let step 1 time out as missed -> step 2 logs SEQUENCE_REVIEW
    post(c, A + "/clock", {"action": "next_dose"})
    post(c, A + "/demo/ir-passage", {"slot": 1})
    post(c, A + "/clock", {"action": "advance", "seconds": 5400})

    before_events = len(state(c)["events"])
    before_stock = [s["inventory"]["remaining"] for s in state(c)["slots"]]
    replay = c.get(A + "/replay").json()
    assert replay["ok"] is True
    assert replay["read_only"] is True
    all_frames = [f for ep in replay["episodes"] for f in ep["frames"]]
    assert all_frames, "Expected replayable frames after missed dose and sequence review."
    assert any(f["event_type"] == "SEQUENCE_REVIEW" for f in all_frames)
    for frame in all_frames:
        assert frame["tft_page"] in ("home", "medication", "meals", "inventory", "notifications", "emergency")
        assert frame["tft_title"]
        assert frame["tft_subtitle"]
        assert frame["tft_accent"] in ("teal", "blue", "green", "amber", "red")
        assert "lcd_line1" in frame and "lcd_line2" in frame

    # Strictly read-only: querying replay never alters events or stock
    assert len(state(c)["events"]) == before_events
    assert [s["inventory"]["remaining"] for s in state(c)["slots"]] == before_stock


def test_v3_documentation_and_health_metadata(client):
    from pathlib import Path
    root = Path(__file__).resolve().parent.parent
    assert (root / "V3.md").exists(), "README.md links to V3.md which must exist."
    assert (root / "CODEX_HANDOVER.md").exists()
    health = client.get("/api/health").json()
    assert health["platform_version"] == "3.0"
    assert health["registry_schema"] == 3
    assert health["schema_version"] == "2.1.0"


