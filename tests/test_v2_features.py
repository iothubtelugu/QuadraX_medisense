"""MediSense AI 2.0 comprehensive automated tests (Tests 7 through 20)."""

import time
from pathlib import Path

from fastapi.testclient import TestClient

from app import create_app


def test_virtual_time_machine_acceleration_and_no_duplicates(tmp_path):
    app = create_app(data_dir=tmp_path, enable_scheduler=False)
    with TestClient(app) as client:
        # Speed switches 1x -> 10x -> 60x, pause & resume
        assert client.post("/api/clock", json={"action": "speed", "speed": 10}).json()["virtual_clock"]["speed"] == 10
        assert client.post("/api/clock", json={"action": "speed", "speed": 60}).json()["virtual_clock"]["speed"] == 60
        assert client.post("/api/clock", json={"action": "pause"}).json()["virtual_clock"]["paused"] is True
        assert client.post("/api/clock", json={"action": "resume"}).json()["virtual_clock"]["paused"] is False

        # Trigger next scheduled dose via virtual clock
        r = client.post("/api/clock", json={"action": "next_dose"})
        assert r.status_code == 200
        state = client.get("/api/state").json()
        assert state["virtual_clock"]["is_accelerated"] is True
        dispensed_slots = [s for s in state["slots"] if s["state"] == "DISPENSED"]
        assert len(dispensed_slots) == 1

        # Advance 5 minutes -> dispensing timeout should become DISPENSE_FAULT once (no duplicates)
        client.post("/api/clock", json={"action": "advance", "seconds": 300})
        state2 = client.get("/api/state").json()
        faults = [e for e in state2["events"] if e["event_type"] == "DISPENSE_FAULT"]
        assert len(faults) == 1

        # Reset clock back to 1x
        rst = client.post("/api/clock", json={"action": "reset"}).json()["virtual_clock"]
        assert rst["speed"] == 1
        assert rst["is_accelerated"] is False


def test_full_day_medication_scenario_and_adherence_formula(tmp_path):
    app = create_app(data_dir=tmp_path, enable_scheduler=False)
    with TestClient(app) as client:
        r = client.post("/api/demo/scenarios", json={"action": "start", "scenario_id": "full_day_medication", "fast": True})
        assert r.status_code == 200
        # Wait briefly for fast scenario completion
        for _ in range(40):
            sc = client.get("/api/demo/scenarios").json()["demo_scenarios"]
            if sc["status"] == "COMPLETED":
                break
            time.sleep(0.1)
        assert sc["status"] == "COMPLETED"
        assert sc["progress_pct"] == 100

        # Slot 1 ACK, Slot 2 Delayed ACK, Slot 3 Missed, Slot 4 Pending -> Eligible = 2 + 1 = 3, Adherence = 67%
        metrics = client.get("/api/analytics").json()["metrics"]
        assert metrics["daily_adherence"]["acknowledged"] == 2
        assert metrics["daily_adherence"]["missed"] == 1
        assert metrics["daily_adherence"]["total_outcomes"] == 3
        assert metrics["daily_adherence"]["adherence_pct"] == 67
        assert "Adherence %" in metrics["formula"]
        assert len(metrics["explainable_insights"]) >= 1
        assert len(metrics["compartment_stats"]) == 4
        assert len(metrics["calendar_14d"]) == 14


def test_smartwatch_ack_and_dashboard_ws_sync(tmp_path):
    app = create_app(data_dir=tmp_path, enable_scheduler=False)
    with TestClient(app) as client:
        with client.websocket_connect("/ws") as ws_dash:
            ws_dash.receive_json()  # initial state
            client.post("/api/demo/trigger", json={"slot": 1})
            ws_dash.receive_json()
            client.post("/api/demo/ir-passage", json={"slot": 1})
            ws_dash.receive_json()

            ack = client.post("/api/device/ack", json={"slot": 1, "source": "SMARTWATCH_ACK"})
            assert ack.status_code == 200
            assert ack.json()["status"] == "Acknowledged – Ingestion Unverified"

            msg = ws_dash.receive_json()
            assert msg["data"]["slots"][0]["state"] == "ACKNOWLEDGED"
            assert any("SMARTWATCH_ACK" in e["message"] for e in msg["data"]["events"])


def test_network_interruption_scenario_and_resync(tmp_path):
    app = create_app(data_dir=tmp_path, enable_scheduler=False)
    with TestClient(app) as client:
        r = client.post("/api/demo/scenarios", json={"action": "start", "scenario_id": "network_interruption", "fast": True})
        assert r.status_code == 200
        for _ in range(40):
            sc = client.get("/api/demo/scenarios").json()["demo_scenarios"]
            if sc["status"] == "COMPLETED":
                break
            time.sleep(0.1)
        assert sc["status"] == "COMPLETED"
        state = client.get("/api/state").json()
        assert state["hardware"]["ws_simulated_disconnected"] is False


def test_diagnostics_15_components_and_fault_injection(tmp_path):
    app = create_app(data_dir=tmp_path, enable_scheduler=False)
    with TestClient(app) as client:
        diag = client.get("/api/diagnostics").json()["diagnostics"]
        assert len(diag["components"]) == 15
        assert diag["overall_health"] == "HEALTHY"
        assert all(c["is_simulated"] is True for c in diag["components"])

        # Inject CONTROLLER_OFFLINE -> blocks dispensing safely
        inj = client.post("/api/diagnostics/fault", json={"action": "inject", "fault_type": "CONTROLLER_OFFLINE"})
        assert inj.status_code == 200
        assert inj.json()["diagnostics"]["overall_health"] == "DEGRADED"
        blocked = client.post("/api/demo/trigger", json={"slot": 1})
        assert blocked.status_code == 409

        # Clear controller fault, inject SERVO_FAILURE on Slot 2 -> blocks opening gate
        client.post("/api/diagnostics/fault", json={"action": "clear", "fault_type": "CONTROLLER_OFFLINE"})
        client.post("/api/diagnostics/fault", json={"action": "inject", "fault_type": "SERVO_FAILURE", "slot": 2})
        fail_trig = client.post("/api/demo/trigger", json={"slot": 2})
        assert fail_trig.status_code == 409
        assert fail_trig.json()["state"] == "DISPENSE_FAULT"

        # Clear all faults
        clr = client.post("/api/diagnostics/fault", json={"action": "clear_all"})
        assert clr.status_code == 200
        assert clr.json()["diagnostics"]["active_fault_count"] == 0


def test_alert_4_stage_lifecycle_and_notes(tmp_path):
    app = create_app(data_dir=tmp_path, enable_scheduler=False)
    with TestClient(app) as client:
        sos = client.post("/api/device/emergency").json()
        alert_id = sos["alert_id"]

        alerts = client.get("/api/alerts").json()["alerts"]
        target = next(a for a in alerts if a["id"] == alert_id)
        assert target["status"] == "NEW"
        assert target["priority"] == "CRITICAL"

        # NEW -> VIEWED -> ACKNOWLEDGED -> RESOLVED with notes
        assert client.post(f"/api/alerts/{alert_id}/transition", json={"status": "VIEWED"}).json()["alert"]["status"] == "VIEWED"
        assert client.post(f"/api/alerts/{alert_id}/transition", json={"status": "ACKNOWLEDGED"}).json()["alert"]["status"] == "ACKNOWLEDGED"
        res = client.post(f"/api/alerts/{alert_id}/transition", json={"status": "RESOLVED", "notes": "Checked patient; safe."})
        assert res.status_code == 200
        assert res.json()["emergency_active"] is False

        hist = client.get("/api/alerts?include_resolved=true").json()
        resolved_alert = next(a for a in hist["alerts"] if a["id"] == alert_id)
        assert resolved_alert["status"] == "RESOLVED"
        assert resolved_alert["resolution_notes"] == "Checked patient; safe."
        assert hist["stats"]["resolved_count"] >= 1


def test_event_replay_is_strictly_read_only(tmp_path):
    app = create_app(data_dir=tmp_path, enable_scheduler=False)
    with TestClient(app) as client:
        client.post("/api/demo/trigger", json={"slot": 1})
        client.post("/api/demo/ir-passage", json={"slot": 1})
        client.post("/api/device/ack", json={"slot": 1})

        events_before = client.get("/api/events").json()["events"]
        state_before = client.get("/api/state").json()["slots"][0]["state"]

        rep = client.get("/api/replay").json()
        assert rep["read_only"] is True
        assert len(rep["episodes"]) >= 1
        ep = rep["episodes"][0]
        assert ep["frame_count"] == 4  # REMINDER, DISPENSED, PASSAGE, ACK

        # Confirm zero side effects on events or live state
        assert len(client.get("/api/events").json()["events"]) == len(events_before)
        assert client.get("/api/state").json()["slots"][0]["state"] == state_before


def test_reports_and_csv_export_tagged_simulated(tmp_path):
    app = create_app(data_dir=tmp_path, enable_scheduler=False)
    with TestClient(app) as client:
        client.post("/api/demo/trigger", json={"slot": 1})
        client.post("/api/demo/ir-passage", json={"slot": 1})
        client.post("/api/device/ack", json={"slot": 1})

        rep = client.get("/api/reports?report_type=daily").json()
        assert rep["ok"] is True
        assert "SIMULATED DATA" in rep["data_classification"]
        assert rep["summary"]["acknowledged"] == 1

        csv_resp = client.get("/api/reports/export.csv?report_type=complete")
        assert csv_resp.status_code == 200
        assert "text/csv" in csv_resp.headers["content-type"]
        assert "SIMULATED DATA" in csv_resp.text
        assert "Acknowledged" in csv_resp.text


def test_accessibility_english_telugu_and_persistence(tmp_path):
    app = create_app(data_dir=tmp_path, enable_scheduler=False)
    with TestClient(app) as client:
        r = client.post(
            "/api/settings",
            json={"language": "te", "large_font": True, "high_contrast": True, "audio_notifications": False},
        )
        assert r.status_code == 200
        assert r.json()["settings"]["language"] == "te"
        assert r.json()["settings"]["large_font"] is True

    # Confirm Telugu & A11y settings survive restart
    app2 = create_app(data_dir=tmp_path, enable_scheduler=False)
    with TestClient(app2) as client2:
        st = client2.get("/api/settings").json()["settings"]
        assert st["language"] == "te"
        assert st["large_font"] is True
        assert st["high_contrast"] is True

    # Verify Telugu dictionary is stored locally with zero external links
    i18n_js = (Path(__file__).resolve().parent.parent / "static" / "js" / "i18n.js").read_text(encoding="utf-8")
    assert "తెలుగు" in i18n_js or "మెడిసెన్స్" in i18n_js
    assert "https://" not in i18n_js


def test_demo_scenario_pause_resume_and_reset(tmp_path):
    app = create_app(data_dir=tmp_path, enable_scheduler=False)
    with TestClient(app) as client:
        r = client.post("/api/demo/scenarios", json={"action": "start", "scenario_id": "normal_medication", "fast": True})
        assert r.status_code == 200
        assert client.post("/api/demo/scenarios", json={"action": "pause"}).status_code == 200
        assert client.post("/api/demo/scenarios", json={"action": "resume"}).status_code == 200
        for _ in range(40):
            sc = client.get("/api/demo/scenarios").json()["demo_scenarios"]
            if sc["status"] == "COMPLETED":
                break
            time.sleep(0.1)
        assert sc["status"] == "COMPLETED"
        rst = client.post("/api/demo/scenarios", json={"action": "reset"}).json()["scenario"]
        assert rst["status"] == "IDLE"
