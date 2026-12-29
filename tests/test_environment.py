"""Comprehensive tests for MediSense AI 3.0 Virtual DHT11 Environmental Monitoring."""

from __future__ import annotations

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


def configure_limits(c, patient=A, **overrides):
    payload = {
        "limits_configured": True,
        "min_temp_c": 18.0,
        "max_temp_c": 26.0,
        "min_humidity_pct": 35.0,
        "max_humidity_pct": 60.0,
        "limit_source": "Manufacturer leaflet (synthetic test)",
        "sampling_interval_sec": 2.0,
        "stale_threshold_sec": 10.0,
        "deterministic": True,
    }
    payload.update(overrides)
    res = c.put(f"{patient}/environment/settings", json=payload)
    assert res.status_code == 200, res.text
    return res.json()


def test_1_normal_readings_gradual_and_unconfigured_limits(client):
    env = client.get(f"{A}/environment").json()
    assert env["ok"] is True
    assert env["is_simulated"] is True
    assert env["measurement_origin"] == "SIMULATED_SENSOR"
    assert env["sensor_status"] == "ONLINE"
    assert env["limits_configured"] if "limits_configured" in env else not env["settings"]["limits_configured"]
    assert env["temp_condition"] == "LIMITS_UNCONFIGURED"
    assert env["humidity_condition"] == "LIMITS_UNCONFIGURED"
    assert env["chamber_condition"] == "LIMITS_UNCONFIGURED"

    # Normal deterministic steps stay gradual and within DHT11 bounds
    s1 = client.post(f"{A}/environment/simulation", json={"preset": "normal", "deterministic": True, "steps": 5}).json()
    assert 0.0 <= s1["temperature_c"] <= 50.0
    assert 20.0 <= s1["humidity_pct"] <= 90.0
    temps = [r["temperature_c"] for r in s1["history"] if r["valid"]]
    assert len(temps) == 5
    for prev, nxt in zip(temps, temps[1:]):
        assert abs(nxt - prev) <= 0.5, f"Unexpected sudden normal jump: {prev} -> {nxt}"
    # No storage limit alerts raised when limits are unconfigured
    assert s1["env_alert_count"] == 0


def test_2_high_temp_alert_and_deduplication(client):
    configure_limits(client, max_temp_c=25.0)
    res = client.post(f"{A}/environment/simulation", json={"preset": "temp_increasing", "deterministic": True, "steps": 6}).json()
    assert res["temperature_c"] > 25.0
    assert res["temp_condition"] == "HIGH"
    high_alerts = [a for a in res["active_alerts"] if a["type"] == "ENV_HIGH_TEMP" and a["slot"] is None]
    assert len(high_alerts) == 1, "Consecutive readings must deduplicate active ENV_HIGH_TEMP alert."
    a = high_alerts[0]
    assert a["patient_id"] == "MED-001"
    assert a["priority"] == "HIGH"
    assert a["configured_limit"] == "Max 25.0°C"
    assert a["category"] == "ENVIRONMENT"


def test_3_low_temp_alert(client):
    configure_limits(client, min_temp_c=20.0)
    res = client.post(f"{A}/environment/simulation", json={"preset": "temp_decreasing", "deterministic": True, "steps": 5}).json()
    assert res["temperature_c"] < 20.0
    assert res["temp_condition"] == "LOW"
    assert any(a["type"] == "ENV_LOW_TEMP" for a in res["active_alerts"])


def test_4_high_humidity_alert(client):
    configure_limits(client, max_humidity_pct=55.0)
    res = client.post(f"{A}/environment/simulation", json={"preset": "humidity_increasing", "deterministic": True, "steps": 6}).json()
    assert res["humidity_pct"] > 55.0
    assert res["humidity_condition"] == "HIGH"
    assert any(a["type"] == "ENV_HIGH_HUMIDITY" for a in res["active_alerts"])


def test_5_low_humidity_alert(client):
    configure_limits(client, min_humidity_pct=42.0)
    res = client.post(f"{A}/environment/simulation", json={"preset": "humidity_decreasing", "deterministic": True, "steps": 5}).json()
    assert res["humidity_pct"] < 42.0
    assert res["humidity_condition"] == "LOW"
    assert any(a["type"] == "ENV_LOW_HUMIDITY" for a in res["active_alerts"])


def test_6_sensor_disconnected(client):
    res = client.post(f"{A}/environment/simulation", json={"preset": "sensor_disconnected", "steps": 2}).json()
    assert res["sensor_status"] == "DISCONNECTED"
    assert res["temperature_c"] is None
    assert res["humidity_pct"] is None
    assert res["history"][-1]["valid"] is False
    assert any(a["type"] == "ENV_SENSOR_DISCONNECTED" for a in res["active_alerts"])


def test_7_stale_reading(client):
    res = client.post(f"{A}/environment/simulation", json={"preset": "stale_reading", "steps": 1}).json()
    assert res["sensor_status"] == "STALE"
    assert res["history"][-1]["valid"] is False
    assert res["history"][-1]["stale"] is True
    assert any(a["type"] == "ENV_STALE_READING" for a in res["active_alerts"])


def test_8_invalid_reading_rejected(client):
    res = client.post(f"{A}/environment/simulation", json={"preset": "invalid_reading", "steps": 1}).json()
    assert res["sensor_status"] == "INVALID_READING"
    assert res["temperature_c"] is None
    assert res["humidity_pct"] is None
    assert res["history"][-1]["valid"] is False
    assert any(a["type"] == "ENV_INVALID_READING" for a in res["active_alerts"])
    assert res["summary"]["valid_samples"] == 0
    assert res["summary"]["missing_or_fault_samples"] == 1


def test_9_multi_patient_isolation(client):
    configure_limits(client, patient=A, max_temp_c=24.0)
    client.post(f"{A}/environment/simulation", json={"preset": "sensor_disconnected"})
    client.post(f"{B}/environment/simulation", json={"preset": "normal", "deterministic": True, "steps": 3})

    env_a = client.get(f"{A}/environment").json()
    env_b = client.get(f"{B}/environment").json()
    assert env_a["sensor_status"] == "DISCONNECTED"
    assert env_b["sensor_status"] == "ONLINE"
    assert env_a["settings"]["limits_configured"] is True
    assert env_b["settings"]["limits_configured"] is False
    assert env_a["env_alert_count"] >= 1
    assert env_b["env_alert_count"] == 0

    # Cross-patient mismatch is rejected by PatientRouting middleware
    assert client.put(f"{B}/environment/settings", json={"patient_id": "MED-001", "limits_configured": False}).status_code == 409


def test_10_settings_validation_medicine_limits_and_persistence(tmp_path):
    with TestClient(create_app(tmp_path, enable_scheduler=False)) as c:
        # Invalid ranges rejected with 422
        assert c.put(f"{A}/environment/settings", json={"limits_configured": True, "min_temp_c": 30, "max_temp_c": 20, "min_humidity_pct": 30, "max_humidity_pct": 60}).status_code == 422
        assert c.put(f"{A}/environment/settings", json={"limits_configured": True}).status_code == 422

        # Save global + per-slot medicine storage limits
        med_limits = [{
            "slot": 1, "medicine": "Metformin",
            "min_temp_c": 15.0, "max_temp_c": 24.0,
            "min_humidity_pct": 30.0, "max_humidity_pct": 55.0,
            "source": "Package insert",
        }]
        configure_limits(c, patient=B, max_temp_c=25.0, medicine_limits=med_limits)
        c.post(f"{B}/environment/simulation", json={"preset": "temp_increasing", "deterministic": True, "steps": 4})

    # Restart server against same tmp_path and confirm persistence
    with TestClient(create_app(tmp_path, enable_scheduler=False)) as c:
        env_b = c.get(f"{B}/environment").json()
        assert env_b["settings"]["limits_configured"] is True
        assert env_b["settings"]["max_temp_c"] == 25.0
        assert env_b["settings"]["medicine_limits"][0]["medicine"] == "Metformin"
        assert env_b["summary"]["valid_samples"] == 4


def test_11_caregiver_watch_notifications_and_routing(client):
    configure_limits(client, patient=B, max_temp_c=24.0)
    client.post(f"{B}/environment/simulation", json={"preset": "temp_increasing", "deterministic": True, "steps": 5})

    watch_state = client.get(f"{W}/state").json()
    beta = next(p for p in watch_state["patients"] if p["patient_id"] == "MED-002")
    assert beta["environment"]["temperature_c"] > 24.0
    assert beta["environment"]["env_alert_count"] >= 1

    notes = client.get(f"{W}/notifications").json()["notifications"]
    env_note = next(n for n in notes if n["patient_id"] == "MED-002" and n["type"] == "ENV_HIGH_TEMP")
    assert env_note["temperature_c"] > 24.0
    assert env_note["category"] == "ENVIRONMENT"

    # Acknowledge from watch leaves alert active for dashboard review
    ack = client.post(f"{W}/notifications/{env_note['notification_id']}/ack")
    assert ack.status_code == 200
    assert ack.json()["status"] == "ACKNOWLEDGED"
    assert ack.json()["resolved"] is False


def test_12_tft_environment_screen(client):
    client.post(f"{A}/environment/simulation", json={"preset": "normal", "deterministic": True, "steps": 2})
    sw = client.post(f"{A}/tft/page", json={"page": "environment"})
    assert sw.status_code == 200
    assert sw.json()["page"] == "environment"

    tft_state = client.get(f"{A}/tft/state").json()
    assert tft_state["page"] == "environment"
    assert tft_state["environment"]["sensor_status"] == "ONLINE"
    assert tft_state["environment"]["temperature_c"] is not None


def test_13_websocket_realtime_environment_updates(client):
    with client.websocket_connect("/ws/MED-001") as ws_dev, client.websocket_connect("/ws/care") as ws_care:
        init_dev = ws_dev.receive_json()
        init_care = ws_care.receive_json()
        assert init_dev["data"]["environment"]["sensor_status"] == "ONLINE"
        assert init_care["data"]["patients"][0]["environment"]["sensor_status"] == "ONLINE"

        client.post(f"{A}/environment/simulation", json={"preset": "sensor_disconnected"})
        upd_dev = ws_dev.receive_json()
        upd_care = ws_care.receive_json()
        assert upd_dev["data"]["environment"]["sensor_status"] == "DISCONNECTED"
        alpha = next(p for p in upd_care["data"]["patients"] if p["patient_id"] == "MED-001")
        assert alpha["environment"]["sensor_status"] == "DISCONNECTED"


def test_14_environment_report_and_csv_export_no_fabrication(client):
    configure_limits(client, max_temp_c=24.0)
    client.post(f"{A}/environment/simulation", json={"preset": "temp_increasing", "deterministic": True, "steps": 3})
    client.post(f"{A}/environment/simulation", json={"preset": "sensor_disconnected", "steps": 1})

    rep = client.get(f"{A}/reports", params={"report_type": "environment"}).json()
    assert rep["ok"] is True
    assert rep["summary"]["valid_samples"] == 3
    assert rep["summary"]["missing_or_fault_samples"] == 1
    assert rep["summary"]["availability_pct"] == 75.0
    assert rep["summary"]["time_outside_limits_sec"] >= 2.0
    assert any(r["event_type"] == "ENV_MISSING_DATA" and r["temperature_c"] is None for r in rep["records"])
    assert all(r["data_origin"] == "SIMULATED DATA" for r in rep["records"])

    csv_res = client.get(f"{A}/reports/export.csv", params={"report_type": "environment"})
    assert csv_res.status_code == 200
    assert "Environmental Monitoring Report" in csv_res.text
    assert "ENV_MISSING_DATA" in csv_res.text
    assert "SIMULATED DATA" in csv_res.text


def test_15_sos_independence_and_dispensing_preserved(client):
    # Activate SOS independently
    assert client.post(f"{A}/device/emergency", json={"source": "TEST_SOS"}).status_code == 200
    configure_limits(client, max_temp_c=24.0)
    client.post(f"{A}/environment/simulation", json={"preset": "temp_increasing", "deterministic": True, "steps": 4})
    # Restore normal environment must NEVER resolve active SOS
    client.post(f"{A}/environment/simulation", json={"preset": "restore_normal", "steps": 2})
    st = client.get(f"{A}/state").json()
    assert st["emergency_active"] is True
    assert st["tft"]["page"] == "emergency"

    # Existing medication dispensing & IR passage remain unaffected
    assert client.post(f"{A}/demo/trigger", json={"slot": 1}).status_code == 200
    assert client.post(f"{A}/demo/ir-passage", json={"slot": 1}).status_code == 200
    ack = client.post(f"{A}/device/ack", json={"slot": 1})
    assert ack.status_code == 200
    assert ack.json()["status"] == "Acknowledged – Ingestion Unverified"

    # Resolve SOS explicitly
    assert client.post(f"{A}/device/resolve", json={"type": "EMERGENCY_SOS", "notes": "Verified safe"}).status_code == 200
    assert client.get(f"{A}/state").json()["emergency_active"] is False


def test_environment_backup_and_restore(client):
    configure_limits(client, patient=B, max_temp_c=24.5)
    client.post(f"{B}/environment/simulation", json={"preset": "temp_increasing", "deterministic": True, "steps": 2})
    backup = client.post(f"{B}/system/backup", json={"label": "envtest"}).json()
    assert backup["ok"] is True

    client.put(f"{B}/environment/settings", json={"limits_configured": False})
    assert client.get(f"{B}/environment").json()["settings"]["limits_configured"] is False

    res = client.post(f"{B}/system/restore", json={"backup_id": backup["backup_id"]})
    assert res.status_code == 200, res.text
    env_b = client.get(f"{B}/environment").json()
    assert env_b["settings"]["limits_configured"] is True
    assert env_b["settings"]["max_temp_c"] == 24.5
