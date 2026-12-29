from fastapi.testclient import TestClient
from app import create_app


def connect(path):
    return TestClient(create_app(path, enable_scheduler=False))


def state(c):
    return c.get("/api/state").json()


def counts(c):
    return [s["inventory"]["remaining"] for s in state(c)["slots"]]


def dispense(c, slot):
    for path in ("demo/trigger", "demo/ir-passage", "device/ack"):
        assert c.post("/api/"+path, json={"slot":slot}).is_success


def refill(c, expected, quantity):
    return c.post("/api/inventory/refill", json={"slot":1,"quantity":quantity,
                  "expected":expected,"medicine":"Metformin"})


def test_stock_passage_only_and_sync(tmp_path):
    with connect(tmp_path) as c, c.websocket_connect("/ws") as ws:
        ws.receive_json()
        for i in range(1,5):
            assert c.post("/api/demo/trigger",json={"slot":i}).is_success
            assert ws.receive_json()["data"]["slots"][i-1]["inventory"]["remaining"] == 12
            assert c.post("/api/demo/ir-passage",json={"slot":i}).is_success
            assert ws.receive_json()["data"]["slots"][i-1]["inventory"]["remaining"] == 11
            assert c.post("/api/demo/ir-passage",json={"slot":i}).status_code == 409
            ws.receive_json()
            c.post("/api/device/ack",json={"slot":i})
            ws.receive_json()
            assert counts(c) == [11]*i + [12]*(4-i)
    with connect(tmp_path) as c:
        assert counts(c)==[11]*4


def test_stock_alert_until_refilled(tmp_path):
    with connect(tmp_path) as c:
        for _ in range(7):
            dispense(c,1)
        alert=state(c)["alerts"][0]
        assert alert["type"]=="LOW_STOCK"
        assert c.post("/api/alerts/"+alert["id"]+"/transition",json={"status":"RESOLVED"}).is_error
        for _ in range(5):
            dispense(c,1)
        c.post("/api/demo/reset")
        assert counts(c)==[0,12,12,12]
        assert c.post("/api/demo/trigger",json={"slot":1}).status_code==409
        assert len(state(c)["alerts"])==1 and state(c)["alerts"][0]["priority"]=="HIGH"
    with connect(tmp_path) as c:
        assert refill(c,0,3).is_success
        assert state(c)["alerts"][0]["id"]==alert["id"]
        assert refill(c,3,5).is_success
        assert not state(c)["alerts"]
        assert counts(c)==[8,12,12,12]


def test_stock_validations_and_jam(tmp_path):
    with connect(tmp_path) as c:
        for qty in (0,-1,25,True,1.5):
            assert refill(c,12,qty).is_error
        c.post("/api/demo/trigger",json={"slot":1})
        assert refill(c,12,2).status_code==409
        c.post("/api/demo/jam",json={"slot":1})
        assert counts(c)[0]==12
        assert refill(c,12,2).is_success
        assert refill(c,12,2).status_code==409
        assert counts(c)[0]==14


def test_stock_restore_and_history_limit(tmp_path):
    with connect(tmp_path) as c:
        c.app.state.sm.events.max_events=2
        dispense(c,1)
        saved=c.post("/api/system/backup",json={}).json()
        assert refill(c,11,20).is_success
        assert c.post("/api/system/restore",json={"backup_id":saved["backup_id"]}).is_success
        assert counts(c)[0]==11



def test_forecast_includes_today_skips_rewound_dates_and_pauses(tmp_path):
    from datetime import datetime

    with connect(tmp_path) as c:
        clock = c.app.state.clock
        clock.pause()
        clock.set_datetime(datetime(2026, 12, 28, 8, 59))
        assert state(c)["slots"][0]["forecast"] == {
            "days_supply": 12, "reminder_date": "2027-01-03", "refill_before": "2027-01-09T09:00"
        }
        clock.set_datetime(datetime(2026, 12, 28, 9, 1))
        assert state(c)["slots"][0]["forecast"]["refill_before"] == "2027-01-10T09:00"
        c.app.state.sm.occurrences.add((1, "2026-12-31_09:00"))
        assert state(c)["slots"][0]["forecast"]["reminder_date"] == "2027-01-05"
        schedule = state(c)["schedules"][0]
        assert c.post("/api/schedule", json={**schedule, "enabled": False}).is_success
        assert all(v is None for v in state(c)["slots"][0]["forecast"].values())


def test_threshold_per_slot_validation_alert_and_persistence(tmp_path):
    def change(value, expected=5):
        return c.post("/api/inventory/threshold", json={"slot":1,"expected":expected,"threshold":value})

    with connect(tmp_path) as c:
        for invalid in (-1, 36, True, 0.5, "3"):
            assert change(invalid).status_code == 422
        assert change(12).is_success
        assert change(7).status_code == 409
        assert [s["inventory"]["threshold"] for s in state(c)["slots"]] == [12,5,5,5]
        assert state(c)["alerts"][0]["type"] == "LOW_STOCK"
    with connect(tmp_path) as c:
        assert state(c)["slots"][0]["inventory"]["threshold"] == 12
        assert change(0,12).is_success
        assert not state(c)["alerts"]
        assert counts(c)[0] == 12


def test_forecast_updates_with_stock_and_time(tmp_path):
    from datetime import datetime

    with connect(tmp_path) as c:
        clock = c.app.state.clock
        clock.pause()
        clock.set_datetime(datetime(2026, 2, 20, 8))
        dispense(c, 1)
        assert state(c)["slots"][0]["forecast"]["refill_before"] == "2026-03-03T09:00"
        assert refill(c, 11, 4).is_success
        assert state(c)["slots"][0]["forecast"]["refill_before"] == "2026-03-07T09:00"
        schedule = state(c)["schedules"][0]
        assert c.post("/api/schedule", json={**schedule, "time":"07:00"}).is_success
        assert state(c)["slots"][0]["forecast"]["refill_before"] == "2026-03-08T07:00"

