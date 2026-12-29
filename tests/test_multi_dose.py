from datetime import datetime
import asyncio
import pytest
from fastapi.testclient import TestClient
from app import create_app


def schedule(**changes):
    return {"slot": 1, "medicine": "Demo A", "times": ["20:00", "08:00"],
            "tablets_per_dose": 3, **changes}


@pytest.fixture
def client(tmp_path):
    app = create_app(tmp_path, enable_scheduler=False)
    app.state.clock.pause()
    app.state.clock.set_datetime(datetime(2026, 12, 31, 7, 55))
    with TestClient(app) as c:
        assert c.post("/api/schedule", json=schedule()).is_success
        yield c


def state(c):
    return c.get("/api/state").json()


def finish(c):
    assert c.post("/api/demo/ir-passage", json={"slot":1}).is_success
    assert c.post("/api/device/ack", json={"slot":1}).is_success


def test_two_times_quantity_forecast_and_restart(client, tmp_path):
    c = client
    slot = state(c)["slots"][0]
    assert slot["times"] == ["08:00", "20:00"]
    assert slot["forecast"] == {"days_supply":2, "reminder_date":"2027-01-01",
                                "refill_before":"2027-01-02T08:00"}
    scheduler = c.app.state.scheduler
    for idx, hour in enumerate([8,20]):
        now = datetime(2026,12,31,hour)
        c.app.state.clock.set_datetime(now)
        assert asyncio.run(scheduler.check_once(now))
        assert not asyncio.run(scheduler.check_once(now))
        assert state(c)["next_medication"]["time"] == f"{hour:02d}:00"
        assert state(c)["slots"][0]["inventory"]["remaining"] == 12-idx*3
        assert c.post("/api/schedule", json=schedule(tablets_per_dose=1)).is_error
        finish(c)
        assert c.post("/api/demo/ir-passage",json={"slot":1}).is_error
        assert state(c)["slots"][0]["inventory"]["remaining"] == 9-idx*3
    assert [x["state"] for x in state(c)["metrics"]["daily_plan"] if x["slot"]==1] == ["ACKNOWLEDGED"]*2
    with TestClient(create_app(tmp_path, enable_scheduler=False)) as other:
        assert state(other)["schedules"][0]["tablets_per_dose"] == 3
        assert len(other.app.state.sm.occurrences) == 2
        assert state(other)["slots"][0]["inventory"]["remaining"] == 6


def test_partial_stock_is_blocked_even_with_zero_threshold(client):
    c = client
    assert c.post("/api/inventory/threshold",json={"slot":1,"threshold":0,"expected":5}).is_success
    assert c.post("/api/schedule",json=schedule(tablets_per_dose=5)).is_success
    assert state(c)["slots"][0]["forecast"]["refill_before"] == "2027-01-01T08:00"
    for _ in range(2):
        assert c.post("/api/demo/trigger",json={"slot":1}).is_success
        finish(c)
    assert c.post("/api/demo/trigger",json={"slot":1}).status_code==409
    assert state(c)["slots"][0]["inventory"]["remaining"]==2
    assert state(c)["alerts"][0]["priority"]=="HIGH"
    assert c.post("/api/inventory/refill",json={"slot":1,"medicine":"Demo A","expected":2,"quantity":3}).is_success
    assert not state(c)["alerts"]
    assert state(c)["slots"][0]["forecast"]["days_supply"]==.5


def test_invalid_multi_dose_updates_are_atomic(client):
    for bad in [[], ["05:00","05:00"], ["19:60"], ["10:00",""], None]:
        assert client.post("/api/schedule",json=schedule(times=bad)).status_code==422
    for bad in [0,-1,1.5,True,37,None]:
        assert client.post("/api/schedule",json=schedule(tablets_per_dose=bad)).status_code==422
    assert state(client)["schedules"][0]["times"] == ["08:00","20:00"]


def test_clock_next_dose_and_overlapping_schedule(client):
    c=client
    assert c.post("/api/settings",json={"dispensing_timeout_sec":120}).is_success
    assert c.post("/api/schedule",json=schedule(times=["08:00","08:01","08:20"])).is_success
    assert c.post("/api/clock",json={"action":"next_dose"}).is_success
    assert c.post("/api/clock",json={"action":"advance","seconds":60}).is_success
    assert state(c)["events"][0]["event_type"]=="BLOCKED"
    finish(c)
    assert state(c)["next_medication"]["time"]=="08:20"
    assert c.post("/api/clock",json={"action":"next_dose"}).is_success
    assert state(c)["slots"][0]["dose_time"]=="08:20"
    c.post("/api/demo/jam",json={"slot":1})
    assert state(c)["slots"][0]["inventory"]["remaining"]==9



def variable_plan(**changes):
    return schedule(**{"tablets_per_dose": 2, "quantities": {"08:00": 2, "20:00": 1}, **changes})


def test_time_specific_quantity_is_frozen_through_passage(client):
    c = client
    assert c.post("/api/schedule", json=variable_plan()).is_success
    assert state(c)["slots"][0]["forecast"] == {
        "days_supply": 4, "reminder_date": "2027-01-02", "refill_before": "2027-01-04T08:00"}
    for hour, quantity, balance in [(8,2,10), (20,1,9)]:
        now = datetime(2026,12,31,hour)
        c.app.state.clock.set_datetime(now)
        assert asyncio.run(c.app.state.scheduler.check_once(now))
        assert state(c)["next_medication"]["tablets_per_dose"] == quantity
        assert state(c)["slots"][0]["inventory"]["next_quantity"] != quantity
        assert c.post("/api/demo/ir-passage",json={"slot":1}).is_success
        snapshot = state(c)
        assert snapshot["slots"][0]["tablets_per_dose"] == quantity
        assert snapshot["slots"][0]["inventory"]["remaining"] == balance
        assert snapshot["events"][0]["stock_delta"] == -quantity
        assert c.post("/api/device/ack",json={"slot":1}).is_success
    assert state(c)["slots"][0]["forecast"]["days_supply"] == 3
    assert [row["tablets_per_dose"] for row in state(c)["metrics"]["daily_plan"]
            if row["slot"] == 1] == [2,1]


def test_supply_stops_at_first_unfillable_time(client):
    c = client
    assert c.post("/api/inventory/threshold",json={"slot":1,"threshold":0,"expected":5}).is_success
    assert c.post("/api/schedule",json=variable_plan(quantities={"08:00": 9, "20:00": 2})).is_success
    assert state(c)["slots"][0]["forecast"] == {
        "days_supply": 1, "reminder_date":"2026-12-31","refill_before":"2027-01-01T08:00"}
    for hour in [8, 20]:
        now = datetime(2026,12,31,hour)
        c.app.state.clock.set_datetime(now)
        asyncio.run(c.app.state.scheduler.check_once(now))
        finish(c)
    assert state(c)["slots"][0]["inventory"]["remaining"] == 1
    assert state(c)["slots"][0]["inventory"]["insufficient"]
    assert state(c)["alerts"][0]["priority"] == "HIGH"
    assert c.post("/api/demo/trigger",json={"slot":1}).is_error


def test_variable_quantities_validation_and_persistence(client,tmp_path):
    c = client
    for invalid in [None, {}, {"08:00":2}, {"09:00":2,"20:00":1},
                    *[{"08:00": v,"20:00":1} for v in (0,-1,37,1.5,True,"2")]]:
        assert c.post("/api/schedule",json=variable_plan(quantities=invalid)).status_code == 422
    payload = variable_plan()
    del payload["tablets_per_dose"]
    assert c.post("/api/schedule",json=payload).is_success
    with TestClient(create_app(tmp_path,enable_scheduler=False)) as other:
        slot = state(other)["schedules"][0]
        assert slot["quantities"] == {"08:00":2,"20:00":1}
        assert slot["times"] == ["08:00","20:00"]
        assert other.post("/api/schedule",json={**slot,"time":"07:30"}).is_success
        assert state(other)["schedules"][0]["quantities"] == {"07:30":2,"20:00":1}

