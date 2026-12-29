"""System Reliability Centre: Health Monitoring, Schema Versioning, Error Logging, Backup & Restore."""

from __future__ import annotations

import json
import threading
import time
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional

from backend.event_manager import inventory_from
from backend.storage import StorageManager
from backend.meal_scheduler import load_plan, compile_plan, Plan

SCHEMA_VERSION = "2.1.0"


class ReliabilityManager:
    """Provides authoritative backend health status, persistent error logs, and JSON backup/restore."""

    def __init__(self, storage: StorageManager) -> None:
        self.storage = storage
        self.started_monotonic = time.monotonic()
        self.started_iso = datetime.now().isoformat(timespec="seconds")
        self._lock = threading.RLock()

        self.meta_path = self.storage.data_dir / "meta.json"
        self.errors_path = self.storage.data_dir / "errors.json"
        self.backups_dir = self.storage.data_dir / "backups"
        self.backups_dir.mkdir(parents=True, exist_ok=True)

        self._backup_cache = {}
        self._ensure_meta()
        self._errors: List[Dict[str, Any]] = self._load_errors()
        self.last_sync_at: str = datetime.now().isoformat(timespec="seconds")

    def _ensure_meta(self) -> None:
        with self._lock:
            meta = {
                "schema_version": SCHEMA_VERSION,
                "product": "MediSense AI 2.1",
                "updated_at": datetime.now().isoformat(timespec="seconds"),
            }
            if self.meta_path.exists():
                existing = self.storage._safe_read(self.meta_path)
                if not isinstance(existing, dict) or not existing.get("schema_version"):
                    raise ValueError("Invalid meta.json. Original file preserved.")
                if existing["schema_version"] == SCHEMA_VERSION:
                    return
                meta = {**existing, **meta}
            self.storage._atomic_write(self.meta_path, meta)

    def _load_errors(self) -> List[Dict[str, Any]]:
        if not self.errors_path.exists():
            self.storage._atomic_write(self.errors_path, [])
            return []
        data = self.storage._safe_read(self.errors_path)
        self.storage.validate_records(data, ("timestamp", "source", "message"))
        return data

    def log_error(self, source: str, message: str, detail: str = "") -> Dict[str, Any]:
        with self._lock:
            entry = {
                "timestamp": datetime.now().isoformat(timespec="seconds"),
                "source": source,
                "message": str(message)[:240],
                "detail": str(detail)[:400],
            }
            updated = [entry, *self._errors[:199]]
            self.storage._atomic_write(self.errors_path, updated)
            self._errors = updated
            return entry

    def mark_sync(self) -> None:
        self.last_sync_at = datetime.now().isoformat(timespec="seconds")

    def create_backup(self, label: str = "manual") -> Dict[str, Any]:
        with self._lock:
            ts = datetime.now().strftime("%Y%m%d_%H%M%S_%f")
            safe_label = "".join(c for c in label if c.isalnum() or c in ("-", "_"))[:24] or "manual"
            backup_id = f"backup_{ts}_{safe_label}"
            path = self.backups_dir / f"{backup_id}.json"

            env_settings_path = self.storage.data_dir / "environment_settings.json"
            env_history_path = self.storage.data_dir / "environment_history.json"
            env_settings = self.storage._safe_read(env_settings_path) if env_settings_path.exists() else None
            env_history = self.storage._safe_read(env_history_path) if env_history_path.exists() else None
            bundle = {
                "schema_version": SCHEMA_VERSION,
                "backup_id": backup_id,
                "created_at": datetime.now().isoformat(timespec="seconds"),
                "patient_id": self.storage.patient_id,
                "plan": load_plan(self.storage).model_dump(),
                "extension": self.storage.extension() if hasattr(self.storage, "extension") else None,
                "schedules": self.storage.load_schedules(),
                "events": self.storage.load_events(),
                "alerts": self.storage.load_alerts(),
                "settings": self.storage.load_settings(),
                "environment_settings": env_settings,
                "environment_history": env_history,
            }
            self.storage._atomic_write(path, bundle)
            return {
                "ok": True,
                "backup_id": backup_id,
                "created_at": bundle["created_at"],
                "schema_version": SCHEMA_VERSION,
                "event_count": len(bundle["events"]),
                "alert_count": len(bundle["alerts"]),
            }

    def list_backups(self) -> List[Dict[str, Any]]:
        with self._lock:
            items: List[Dict[str, Any]] = []
            for p in sorted(self.backups_dir.glob("backup_*.json"), reverse=True)[:25]:
                try:
                    stamp = p.stat().st_mtime_ns
                    if self._backup_cache.get(p, (None,))[0] == stamp:
                        items.append(self._backup_cache[p][1])
                        continue
                    data = json.loads(p.read_text(encoding="utf-8"))
                    if not isinstance(data, dict):
                        continue
                    items.append(
                        {
                            "backup_id": data.get("backup_id", p.stem),
                            "created_at": data.get("created_at", ""),
                            "schema_version": data.get("schema_version", "unknown"),
                            "event_count": len(data.get("events", [])),
                            "alert_count": len(data.get("alerts", [])),
                            "size_bytes": p.stat().st_size,
                        }
                    )
                    self._backup_cache[p] = (stamp, items[-1])
                except (OSError, ValueError, TypeError):
                    continue
            return items

    def restore_backup(self, backup_id: str, sm) -> Dict[str, Any]:
        safe_id = Path(backup_id).name
        if not safe_id.startswith("backup_"):
            return {"ok": False, "error": "Invalid backup identifier."}
        path = self.backups_dir / (safe_id if safe_id.endswith(".json") else f"{safe_id}.json")
        if not path.exists():
            return {"ok": False, "error": f"Backup '{backup_id}' not found."}

        with self._lock:
            try:
                bundle = json.loads(path.read_text(encoding="utf-8"))
                if not isinstance(bundle, dict) or "schedules" not in bundle or "events" not in bundle:
                    return {"ok": False, "error": "Backup file failed schema validation."}

                from backend.patient_manager import Profile, Motion
                pid = self.storage.patient_id
                if bundle.get("patient_id", "MED-001") != pid:
                    raise ValueError("Backup belongs to another patient.")
                for group in ("schedules", "alerts", "events"):
                    for row in bundle.get(group, []):
                        if row.setdefault("patient_id", pid) != pid:
                            raise ValueError("Mixed patient backup.")
                extra = bundle.get("extension")
                if extra:
                    profile = Profile.model_validate(extra["profile"])
                    Motion(mode=extra["animation"])
                    if profile.patient_id != pid or profile.archived:
                        raise ValueError("Invalid profile.")
                plan = Plan.model_validate(bundle.get("plan", {"patient_id": pid}))
                if plan.patient_id != pid:
                    raise ValueError("Invalid plan owner.")
                compile_plan(plan, self.storage._normalize_schedules(bundle["schedules"]))
                self.storage.validate_records(bundle["events"], ("event_type", "time", "medicine"))
                inventory_from(bundle["events"])
                if (sm.events.all_events() and "stock" in sm.events.all_events()[-1]
                        and (not bundle["events"] or "stock" not in bundle["events"][-1])):
                    # Legacy backups have no stock information. Preserve current supplies.
                    if bundle["events"]:
                        bundle["events"][-1]["stock"] = sm.events.stock
                    else:
                        return {"ok": False, "error": "Empty legacy backup lacks inventory."}
                self.storage.validate_records(bundle.get("alerts", []), ("id", "type"))
                self.storage._sanitize_settings(bundle.get("settings", {}))
                self.create_backup("before_restore")
                self.storage.save_schedules(bundle["schedules"])
                self.storage._atomic_write(self.storage.data_dir / "plan.json", plan.model_dump())
                sm.reload_plan()
                self.storage.save_events(bundle["events"])
                sm.events._events = self.storage.load_events()
                if isinstance(bundle.get("alerts"), list):
                    self.storage.save_alerts(bundle["alerts"])
                    sm.alerts._alerts = self.storage.load_alerts()
                if isinstance(bundle.get("settings"), dict):
                    sm.settings = self.storage.save_settings(bundle["settings"])
                if isinstance(bundle.get("environment_settings"), dict):
                    if bundle["environment_settings"].get("patient_id", pid) != pid:
                        raise ValueError("Invalid environment settings owner.")
                    self.storage._atomic_write(
                        self.storage.data_dir / "environment_settings.json",
                        bundle["environment_settings"],
                    )
                if isinstance(bundle.get("environment_history"), list):
                    if any(
                        not isinstance(row, dict) or row.get("patient_id", pid) != pid
                        for row in bundle["environment_history"]
                    ):
                        raise ValueError("Invalid environment history owner.")
                    self.storage._atomic_write(
                        self.storage.data_dir / "environment_history.json",
                        bundle["environment_history"],
                    )
                if getattr(sm, "environment", None) is not None:
                    sm.environment.reload()

                sm.events.log_event(
                    event_type="SYSTEM_BACKUP_RESTORED",
                    status="Restored",
                    message=f"Restored validated JSON snapshot {bundle.get('backup_id', safe_id)}.",
                    mode=sm.hardware.mode,
                )
                return {
                    "ok": True,
                    "backup_id": bundle.get("backup_id", safe_id),
                    "schema_version": bundle.get("schema_version", SCHEMA_VERSION),
                    "extension": extra,
                    "restored_events": len(sm.events.all_events()),
                }
            except Exception as exc:
                self.log_error("backup_restore", f"Failed restoring {backup_id}", str(exc))
                return {"ok": False, "error": f"Restore failed: {exc}"}

    def health_snapshot(self, sm, scheduler, ws_manager, diag=None) -> Dict[str, Any]:
        storage_ok = all(
            p.exists()
            for p in (
                self.storage.schedules_path,
                self.storage.events_path,
                self.storage.settings_path,
                self.storage.alerts_path,
            )
        )
        diag = diag or sm.diagnostics.build_snapshot(sm, ws_manager)
        active_alerts = sm.alerts.get_alerts(include_resolved=False)
        events = sm.events.get_events(limit=1)
        last_event = events[0] if events else None

        overall = "HEALTHY"
        if sm.emergency_active or not storage_ok:
            overall = "CRITICAL"
        elif diag["active_fault_count"] > 0 or len(active_alerts) > 0:
            overall = "DEGRADED"

        return {
            "ok": True,
            "overall_status": overall,
            "server_status": "RUNNING",
            "uptime_sec": int(time.monotonic() - self.started_monotonic),
            "started_at": self.started_iso,
            "schema_version": SCHEMA_VERSION,
            "scheduler_running": bool(getattr(scheduler, "_running", False)),
            "virtual_clock": sm.clock.snapshot()["clock_label"],
            "websocket_status": "SIMULATED_DISCONNECT" if sm.diagnostics.ws_simulated_disconnected else "CONNECTED",
            "connected_clients": ws_manager.client_count,
            "storage_status": "OK" if storage_ok else "ERROR",
            "operating_mode": sm.hardware.mode,
            "active_alerts": len(active_alerts),
            "last_sync_at": self.last_sync_at,
            "last_system_event": (
                f"{last_event['time']} · {last_event['event_type']} ({last_event['medicine']})"
                if last_event
                else "No events recorded"
            ),
            "error_count": len(self._errors),
            "recent_errors": self._errors[:10],
            "backups": self.list_backups(),
        }
