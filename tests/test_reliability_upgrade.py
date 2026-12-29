"""Regressions for multi-screen behavior and local persistence."""
import asyncio
from datetime import datetime, timedelta

import pytest
from fastapi.testclient import TestClient

from app import create_app
from backend.event_manager import EventManager
from backend.reliability import ReliabilityManager
from backend.storage import StorageManager


def client_for(path):
    return TestClient(create_app(data_dir=path, enable_scheduler=False))


def test_concurrent_gates_and_passage_are_independent(tmp_path):
    with client_for(tmp_path) as client:
        for slot in range(1, 5):
            assert client.post("/api/demo/trigger", json={"slot": slot}).is_success
        assert client.post("/api/device/ack", json={"slot": 1}).status_code == 409
        client.post("/api/demo/ir-passage", json={"slot": 3})
        assert client.post("/api/device/ack", json={"slot": 2}).status_code == 409
        state = client.get("/api/state").json()
        assert state["hardware"]["servos"] == {"1": 90, "2": 90, "3": 0, "4": 90}
        assert [s["state"] for s in state["slots"]] == ["DISPENSED", "DISPENSED", "PASSAGE_DETECTED", "DISPENSED"]
        episode = next(e for e in state["replay_episodes"] if e["slot"] == 3)
        assert [f["tablet_drop"] for f in episode["frames"]] == [False, False, True]


def test_schedule_validated_before_change(tmp_path):
    with client_for(tmp_path) as client:
        original = client.get("/api/schedule").json()["schedules"]
        item = original[0]
        for bad in ({"schedules": []}, {"schedules": [item, item]}, {**item, "medicine": "  "},
                    {**item, "time": "25:99"}, {**item, "slot": 5}):
            assert client.post("/api/schedule", json=bad).status_code == 422
        assert client.post("/api/schedule", json=item).is_success
        assert not client.get("/api/events").json()["events"]
        client.post("/api/demo/trigger", json={"slot": 1})
        pending = [{**s, "medicine": "Edited"} for s in original]
        assert client.post("/api/schedule", json={"schedules": pending}).status_code == 422
        assert client.get("/api/schedule").json()["schedules"] == original


def test_sos_repeats_reset_restart_and_explicit_resolution(tmp_path):
    with client_for(tmp_path) as client:
        first = client.post("/api/device/emergency").json()
        assert client.post("/api/device/emergency").json() == first
        assert client.post("/api/device/resolve", json={}).status_code == 422
        client.post("/api/demo/reset")
        assert client.get("/api/state").json()["emergency_active"]
    with client_for(tmp_path) as client:
        state = client.get("/api/state").json()
        assert state["hardware"]["buzzer_pattern"] == "SOS"
        assert len([e for e in state["events"] if e["event_type"] == "EMERGENCY_ACTIVE"]) == 1
        alert_id = first["alert_id"]
        assert client.post("/api/device/resolve", json={"alert_id": alert_id}).is_success
        assert not client.get("/api/state").json()["emergency_active"]
        assert client.post(f"/api/alerts/{alert_id}/transition", json={"status": "VIEWED"}).status_code == 422
        assert client.get("/api/replay").json()["episodes"][0]["frame_count"] == 2


def test_clock_tick_and_two_client_resync(tmp_path):
    with client_for(tmp_path) as client, client.websocket_connect("/ws") as a:
        a.receive_json()
        with client.websocket_connect("/ws") as b:
            assert b.receive_json()["data"]["connected_clients"] == 2
            a.send_text("clock")
            assert a.receive_json()["data"]["clients"] == 2
            client.post("/api/demo/trigger", json={"slot": 4})
            assert a.receive_json() == b.receive_json()
        client.post("/api/demo/ir-passage", json={"slot": 4})
        assert a.receive_json()["data"]["slots"][3]["ir_detected"]
        with client.websocket_connect("/ws") as b:
            assert b.receive_json()["data"]["slots"][3]["ir_detected"]
            a.send_text("sync")
            assert a.receive_json()["data"]["slots"][3]["state"] == "PASSAGE_DETECTED"


def test_scheduled_occurrence_survives_restart(tmp_path):
    app = create_app(tmp_path, enable_scheduler=False)
    when = datetime(2026, 1, 1, 9)
    assert asyncio.run(app.state.scheduler.check_once(when))
    reopened = create_app(tmp_path, enable_scheduler=False)
    assert not asyncio.run(reopened.state.scheduler.check_once(when + timedelta(seconds=10)))
    assert len(reopened.state.sm.events.all_events()) == 2


def test_time_jump_orders_deadlines_and_schedule(tmp_path):
    app = create_app(tmp_path, enable_scheduler=False)
    start = datetime(2026, 1, 1, 8, 59)
    with TestClient(app) as client:
        app.state.clock.pause()
        app.state.clock.set_datetime(start)
        client.post("/api/clock", json={"action": "advance", "seconds": 86400})
        events = app.state.sm.events.all_events()
        assert [e["timestamp"] for e in events] == sorted(e["timestamp"] for e in events)
        assert [e["time"] for e in events if e["event_type"] == "DISPENSE_FAULT"] == [
            "09:00:08", "13:00:08", "18:00:08", "21:00:08"
        ]


def test_fault_latch_isolated_from_unrelated_diagnostics(tmp_path):
    with client_for(tmp_path) as client:
        client.post("/api/demo/trigger", json={"slot": 2})
        client.post("/api/demo/jam", json={"slot": 2})
        for action in ("inject", "clear"):
            client.post("/api/diagnostics/fault", json={"action": action, "fault_type": "WS_DISCONNECT"})
        assert client.post("/api/demo/trigger", json={"slot": 2}).status_code == 409
    with client_for(tmp_path) as client:
        assert client.post("/api/demo/trigger", json={"slot": 2}).status_code == 409
        client.post("/api/device/resolve", json={"type": "DISPENSE_FAULT", "slot": 2})
        assert client.post("/api/demo/trigger", json={"slot": 2}).is_success


def test_failed_replace_keeps_event_memory_and_disk_consistent(tmp_path, monkeypatch):
    storage = StorageManager(tmp_path)
    events = EventManager(storage)
    events.log_event("A", "Saved", "original")

    def fail(*args):
        raise OSError("test write failure")

    monkeypatch.setattr("backend.storage.os.replace", fail)
    with pytest.raises(OSError):
        events.log_event("B", "Pending", "not persisted")
    assert len(events.all_events()) == 1
    assert events.all_events() == storage.load_events()
    assert not list(tmp_path.glob("*.tmp"))


def test_corrupt_history_preserved(tmp_path):
    storage = StorageManager(tmp_path)
    storage.events_path.write_bytes(b"[broken")
    with pytest.raises(ValueError):
        storage.load_events()
    assert storage.events_path.read_bytes() == b"[broken"


def test_report_ranges_and_software_only_mode(tmp_path):
    with client_for(tmp_path) as client:
        for path in ("/api/reports", "/api/reports/export.csv"):
            assert client.get(path, params={"date_from": "2026-01-02", "date_to": "2026-01-01"}).status_code == 422
            assert client.get(path, params={"slot": 5}).status_code == 422
        assert client.post("/api/settings", json={"operating_mode": "HARDWARE"}).status_code == 422
        assert client.get("/api/state").json()["hardware"]["mode"] == "SIMULATION"



def test_rewinding_skips_consumed_schedule_in_ui_and_scheduler(tmp_path):
    app = create_app(tmp_path, enable_scheduler=False)
    start = datetime(2026, 1, 1, 8, 55)
    with TestClient(app) as client:
        app.state.clock.pause()
        for expected in [1, 2, 3, 4]:
            app.state.clock.set_datetime(start)
            state = client.get("/api/state").json()
            assert state["next_medication"]["slot"] == expected
            assert client.post("/api/clock", json={"action": "next_dose"}).is_success
            assert app.state.sm.slot_states[expected]["state"] == "DISPENSED"
            client.post("/api/demo/reset")
        events = app.state.sm.events.all_events()
        assert len([e for e in events if e["event_type"] == "DISPENSED"]) == 4


@pytest.mark.parametrize("name", ["errors.json", "meta.json"])
def test_corrupt_system_files_survive_startup(tmp_path, name):
    storage = StorageManager(tmp_path)
    path = tmp_path / name
    path.write_bytes(b"{invalid")
    with pytest.raises(ValueError, match=name):
        ReliabilityManager(storage)
    assert path.read_bytes() == b"{invalid"


def test_error_log_only_changes_after_successful_save(tmp_path, monkeypatch):
    storage = StorageManager(tmp_path)
    manager = ReliabilityManager(storage)
    manager.log_error("testing", "initial entry")

    def fail(*args):
        raise OSError("simulated failure")

    monkeypatch.setattr(storage, "_atomic_write", fail)
    with pytest.raises(OSError):
        manager.log_error("testing", "unsaved entry")
    assert manager._errors == manager._load_errors()
