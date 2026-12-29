"""Regression coverage for historical dose and alert wording."""
from fastapi.testclient import TestClient
import pytest

from app import create_app


@pytest.mark.parametrize("event_type, expected", [
    ("ACKNOWLEDGED", "Acknowledged – Ingestion Unverified"),
    ("ALERT_ACKNOWLEDGED", "Acknowledged"),
])
def test_legacy_acknowledgement_exports(tmp_path, event_type, expected):
    app = create_app(data_dir=tmp_path, enable_scheduler=False)
    with TestClient(app) as client:
        events = app.state.sm.events
        events.log_event(event_type, "Acknowledged", "Legacy response", slot=1)
        filters = {"slot": 1, "event_type": event_type}
        report = client.get("/api/reports", params=filters).json()
        assert report["records"][0]["status"] == expected
        assert report["summary"]["acknowledged"] == int(event_type == "ACKNOWLEDGED")
        csv = client.get("/api/reports/export.csv", params=filters)
        assert csv.status_code == 200
        assert expected in csv.content.decode("utf-8-sig")
        assert all(e["status"] == "Acknowledged" for e in events.all_events()
                   if e["event_type"] == event_type)
