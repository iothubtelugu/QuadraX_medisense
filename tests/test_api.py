"""Integration tests for FastAPI REST endpoints, WebSocket sync, persistence, and offline assets."""

from pathlib import Path

from fastapi.testclient import TestClient

from app import create_app


def test_full_api_and_websocket_sync(tmp_path):
    app = create_app(data_dir=tmp_path, enable_scheduler=False)
    with TestClient(app) as client:
        # Pages serve locally
        assert client.get("/device").status_code == 200
        assert client.get("/dashboard").status_code == 200

        # QR endpoint returns inline SVG
        qr = client.get("/api/qr?target=dashboard")
        assert qr.status_code == 200
        assert "image/svg+xml" in qr.headers["content-type"]
        assert "<svg" in qr.text

        # Schedule update
        s_resp = client.post(
            "/api/schedule",
            json={"slot": 1, "medicine": "Vitamin D", "time": "08:15", "enabled": True},
        )
        assert s_resp.status_code == 200
        assert s_resp.json()["schedules"][0]["medicine"] == "Vitamin D"

        # WebSocket receives immediate snapshot + broadcast on trigger
        with client.websocket_connect("/ws") as ws:
            init_msg = ws.receive_json()
            assert init_msg["type"] == "STATE_UPDATE"

            trig = client.post("/api/demo/trigger", json={"slot": 1})
            assert trig.status_code == 200
            upd = ws.receive_json()
            assert upd["type"] == "STATE_UPDATE"
            assert upd["data"]["slots"][0]["state"] == "DISPENSED"

            # IR passage -> ACK
            assert client.post("/api/demo/ir-passage", json={"slot": 1}).status_code == 200
            ws.receive_json()
            ack = client.post("/api/device/ack", json={"slot": 1})
            assert ack.status_code == 200
            assert ack.json()["status"] == "Acknowledged – Ingestion Unverified"
            ws.receive_json()

            # SOS -> Resolve
            assert client.post("/api/device/emergency").status_code == 200
            sos_upd = ws.receive_json()
            assert sos_upd["data"]["emergency_active"] is True

            assert client.post("/api/device/resolve", json={"type": "EMERGENCY_SOS"}).status_code == 200
            res_upd = ws.receive_json()
            assert res_upd["data"]["emergency_active"] is False

        # Reset demo must preserve event history
        before_count = len(client.get("/api/events").json()["events"])
        assert before_count >= 5
        assert client.post("/api/demo/reset").status_code == 200
        after_count = len(client.get("/api/events").json()["events"])
        assert after_count >= before_count

    # Persistence across restart
    app2 = create_app(data_dir=tmp_path, enable_scheduler=False)
    with TestClient(app2) as client2:
        scheds = client2.get("/api/schedule").json()["schedules"]
        assert scheds[0]["medicine"] == "Vitamin D"
        events = client2.get("/api/events").json()["events"]
        assert len(events) >= before_count


def test_offline_no_external_cdn_links():
    import re

    static_dir = Path(__file__).resolve().parent.parent / "static"
    external_ref_re = re.compile(r'(?:src|href)\s*=\s*["\']https?://', re.IGNORECASE)
    for html_file in static_dir.glob("*.html"):
        text = html_file.read_text(encoding="utf-8")
        assert not external_ref_re.search(text), f"Found external URL in {html_file.name}"
        assert "cdn." not in text.lower()
        assert "fonts.googleapis" not in text.lower()
