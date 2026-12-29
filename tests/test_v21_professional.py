"""Automated tests for MediSense AI 2.1 Professional Edition features."""

from pathlib import Path

from fastapi.testclient import TestClient

from app import create_app


def test_landing_page_branding_and_zero_cdn(tmp_path):
    app = create_app(data_dir=tmp_path, enable_scheduler=False)
    with TestClient(app) as client:
        land = client.get("/")
        assert land.status_code == 200
        assert "MEDISENSE AI" in land.text
        assert "Smarter Medication, Safer Living." in land.text
        assert "/device" in land.text and "/dashboard" in land.text

        assert client.get("/login").status_code == 200
        assert client.get("/favicon.ico").status_code == 200
        logo = client.get("/static/img/logo.svg")
        assert logo.status_code == 200
        assert "<svg" in logo.text

        # Zero external CDN across ALL static HTML files
        static_dir = Path(__file__).resolve().parent.parent / "static"
        for html_file in static_dir.glob("*.html"):
            txt = html_file.read_text(encoding="utf-8")
            assert "https://" not in txt
            assert "cdn." not in txt.lower()
            assert "fonts.googleapis" not in txt.lower()


def test_patient_overview_and_next_medication_from_backend(tmp_path):
    app = create_app(data_dir=tmp_path, enable_scheduler=False)
    with TestClient(app) as client:
        st = client.get("/api/state").json()
        assert st["version"] == "2.1"
        assert st["patient_profile"]["patient_id"] == "DEMO-PT-2026"
        assert "Synthetic" in st["patient_profile"]["synthetic_notice"]
        assert st["next_medication"] is not None
        assert st["next_medication"]["slot"] in (1, 2, 3, 4)


def test_local_caregiver_demo_login_lock_logout_and_no_frontend_pin(tmp_path):
    app = create_app(data_dir=tmp_path, enable_scheduler=False)
    with TestClient(app) as client:
        # Lock session
        lk = client.post("/api/auth/lock").json()
        assert lk["session"]["locked"] is True
        assert lk["session"]["authenticated"] is False

        # Invalid PIN rejected with 401
        bad = client.post("/api/auth/login", json={"username": "caregiver", "pin": "0000"})
        assert bad.status_code == 401
        assert bad.json()["ok"] is False

        # Valid demo PIN unlocks
        good = client.post("/api/auth/login", json={"username": "caregiver", "pin": "2026"})
        assert good.status_code == 200
        assert good.json()["session"]["authenticated"] is True
        assert good.json()["session"]["locked"] is False

        # Logout + Judge quick login
        assert client.post("/api/auth/logout").json()["session"]["authenticated"] is False
        quick = client.post("/api/auth/quick-login").json()
        assert quick["ok"] is True
        assert quick["session"]["authenticated"] is True

    # Ensure demo PIN is NOT hardcoded in frontend JS
    static_dir = Path(__file__).resolve().parent.parent / "static"
    for js_file in (static_dir / "js").glob("*.js"):
        assert "2026" not in js_file.read_text(encoding="utf-8")


def test_reliability_health_backup_and_restore(tmp_path):
    app = create_app(data_dir=tmp_path, enable_scheduler=False)
    with TestClient(app) as client:
        health = client.get("/api/health").json()
        assert health["ok"] is True
        assert health["schema_version"] == "2.1.0"
        assert health["storage_status"] == "OK"

        # Save custom schedule then create backup
        client.post("/api/schedule", json={"slot": 1, "medicine": "OriginalMed", "time": "08:30", "enabled": True})
        bak = client.post("/api/system/backup", json={"label": "test_snap"}).json()
        assert bak["ok"] is True
        backup_id = bak["backup_id"]

        # Overwrite schedule
        client.post("/api/schedule", json={"slot": 1, "medicine": "ChangedMed", "time": "10:00", "enabled": True})
        assert client.get("/api/schedule").json()["schedules"][0]["medicine"] == "ChangedMed"

        # Restore backup and verify original schedule is back
        res = client.post("/api/system/restore", json={"backup_id": backup_id}).json()
        assert res["ok"] is True
        assert client.get("/api/schedule").json()["schedules"][0]["medicine"] == "OriginalMed"
