"""Atomic JSON-based persistent storage manager for MediSense AI 2.0."""

from __future__ import annotations

import copy
import json
import logging
import os
import re
import tempfile
import threading
from pathlib import Path
from typing import Any, Dict, List

from config import CAPACITY, DATA_DIR, DEFAULT_SCHEDULES, DEFAULT_SETTINGS

logger = logging.getLogger(__name__)


class StorageManager:
    """Safely reads and atomically writes schedules, events, alerts, and settings JSON files."""

    def __init__(self, data_dir: Path | None = None, patient_id: str = "MED-001") -> None:
        self.patient_id = patient_id
        self.data_dir = Path(data_dir) if data_dir is not None else DATA_DIR
        self.data_dir.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()

        self.schedules_path = self.data_dir / "schedules.json"
        self.events_path = self.data_dir / "events.json"
        self.settings_path = self.data_dir / "settings.json"
        self.alerts_path = self.data_dir / "alerts.json"

        self.ensure_initialized()
        # The v2 root stays in place. Upgrade records once and reject mixed ownership.
        for path in (self.schedules_path, self.events_path, self.alerts_path, self.settings_path):
            value = self._safe_read(path)
            rows = [value] if path == self.settings_path else value
            if not isinstance(rows, list) or any(not isinstance(r, dict) or
                    r.get("patient_id", patient_id) != patient_id for r in rows):
                raise ValueError(f"Invalid patient data in {path.name}")
            if any("patient_id" not in r for r in rows):
                for record in rows:
                    record["patient_id"] = patient_id
                self._atomic_write(path, value)


    def ensure_initialized(self) -> None:
        """Create missing JSON files with validated defaults without overwriting existing user data."""
        with self._lock:
            if not self.schedules_path.exists():
                self._atomic_write(self.schedules_path, copy.deepcopy(DEFAULT_SCHEDULES))
            if not self.events_path.exists():
                self._atomic_write(self.events_path, [])
            if not self.settings_path.exists():
                self._atomic_write(self.settings_path, copy.deepcopy(DEFAULT_SETTINGS))
            if not self.alerts_path.exists():
                self._atomic_write(self.alerts_path, [])

    def _atomic_write(self, path: Path, payload: Any) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp_name = tempfile.mkstemp(prefix=f".{path.stem}_", suffix=".tmp", dir=str(path.parent))
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as fh:
                json.dump(payload, fh, indent=2, ensure_ascii=False)
                fh.flush()
                os.fsync(fh.fileno())
            os.replace(tmp_name, path)
        except Exception:
            try:
                os.unlink(tmp_name)
            except OSError:
                pass
            raise

    def _safe_read(self, path: Path) -> Any:
        try:
            with path.open("r", encoding="utf-8") as fh:
                return json.load(fh)
        except (OSError, ValueError) as exc:
            logger.error("Cannot read %s. Original file preserved.", path)
            raise ValueError(f"Check {path.name} or restore a valid backup.") from exc

    @staticmethod
    def validate_schedules(data: Any) -> None:
        if not isinstance(data, list) or len(data) != 4:
            raise ValueError("Expected four compartment schedules.")
        slots = set()
        for item in data:
            if (not isinstance(item, dict)
                    or type(item.get("slot")) is not int
                    or not isinstance(item.get("medicine"), str)
                    or not 1 <= len(item["medicine"].strip()) <= 40
                    or not isinstance(item.get("enabled", True), bool)
                    or not re.fullmatch(r"(?:[01][0-9]|2[0-3]):[0-5][0-9]", str(item.get("time")))):
                raise ValueError("Invalid schedule record. Check the medicine, time and slot.")
            times = item.get("times", [item["time"]])
            quantity = item.get("tablets_per_dose", 1)
            if (not isinstance(times, list) or not times or any(
                    not isinstance(t, str) or not re.fullmatch(r"(?:[01][0-9]|2[0-3]):[0-5][0-9]", t)
                    for t in times) or len(set(times)) != len(times)):
                raise ValueError("Enter distinct daily times in HH:MM format.")
            if type(quantity) is not int or not 1 <= quantity <= CAPACITY:
                raise ValueError(f"Tablets per dose must be between 1 and {CAPACITY}.")
            quantities = item.get("quantities", dict.fromkeys(times, quantity))
            if (not isinstance(quantities, dict) or set(quantities) != set(times)
                    or any(type(q) is not int or not 1 <= q <= CAPACITY for q in quantities.values())):
                raise ValueError(f"Provide one whole quantity from 1 to {CAPACITY} for each daily time.")
            slots.add(item["slot"])
        if slots != {1, 2, 3, 4}:
            raise ValueError("Each compartment must appear exactly once.")

    def load_schedules(self) -> List[Dict[str, Any]]:
        with self._lock:
            data = self._safe_read(self.schedules_path)
            return self._normalize_schedules(data)

    def _normalize_schedules(self, raw: List[Any]) -> List[Dict[str, Any]]:
        self.validate_schedules(raw)
        normalized = []
        for item in sorted(raw, key=lambda row: row["slot"]):
            times = sorted(item.get("times", [item["time"]]))
            quantities = item.get("quantities", dict.fromkeys(times, item.get("tablets_per_dose", 1)))
            normalized.append({
                "patient_id": self.patient_id,
                "slot": item["slot"], "medicine": item["medicine"].strip(),
                "time": times[0], "times": times, "quantities": quantities,
                "tablets_per_dose": quantities[times[0]], "enabled": item.get("enabled", True),
            })
        return normalized

    @staticmethod
    def validate_records(data: Any, required: tuple[str, ...]) -> None:
        if not isinstance(data, list) or any(
            not isinstance(row, dict) or any(key not in row for key in required)
            for row in data
        ):
            raise ValueError("Invalid stored records. Restore a valid backup.")

    def save_schedules(self, schedules: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        with self._lock:
            normalized = self._normalize_schedules(schedules)
            self._atomic_write(self.schedules_path, normalized)
            return normalized

    def load_events(self) -> List[Dict[str, Any]]:
        with self._lock:
            data = self._safe_read(self.events_path)
            self.validate_records(data, ("event_type", "time", "medicine"))
            return data

    def save_events(self, events: List[Dict[str, Any]]) -> None:
        with self._lock:
            self._atomic_write(self.events_path, events)

    def load_alerts(self) -> List[Dict[str, Any]]:
        with self._lock:
            data = self._safe_read(self.alerts_path)
            self.validate_records(data, ("id", "type"))
            return data

    def save_alerts(self, alerts: List[Dict[str, Any]]) -> None:
        with self._lock:
            self._atomic_write(self.alerts_path, alerts)

    def _sanitize_settings(self, raw: Dict[str, Any]) -> Dict[str, Any]:
        merged = copy.deepcopy(DEFAULT_SETTINGS)
        merged.update(raw)
        merged["patient_id"] = self.patient_id
        thresholds = merged.get("stock_thresholds", {})
        if not isinstance(thresholds, dict) or any(
            key not in ("1", "2", "3", "4") or type(value) is not int or not 0 <= value < CAPACITY
            for key, value in thresholds.items()
        ):
            raise ValueError("Invalid stock thresholds.")
        merged["stock_thresholds"] = thresholds
        merged["reminder_timeout_sec"] = max(5, min(300, int(merged.get("reminder_timeout_sec", 15))))
        merged["dispensing_timeout_sec"] = max(3, min(120, int(merged.get("dispensing_timeout_sec", 8))))
        merged["buzzer_enabled"] = bool(merged.get("buzzer_enabled", True))
        merged["led_enabled"] = bool(merged.get("led_enabled", True))
        merged["demo_mode"] = bool(merged.get("demo_mode", True))
        mode = str(merged.get("operating_mode", "SIMULATION")).upper()
        merged["operating_mode"] = mode if mode in ("SIMULATION", "HARDWARE") else "SIMULATION"
        merged["esp32_base_url"] = str(merged.get("esp32_base_url") or "http://192.168.4.1").rstrip("/")
        lang = str(merged.get("language", "en")).lower()
        merged["language"] = lang if lang in ("en", "te") else "en"
        merged["large_font"] = bool(merged.get("large_font", False))
        merged["high_contrast"] = bool(merged.get("high_contrast", False))
        merged["audio_notifications"] = bool(merged.get("audio_notifications", True))
        merged["visual_notifications"] = bool(merged.get("visual_notifications", True))
        return merged

    def load_settings(self) -> Dict[str, Any]:
        with self._lock:
            raw = self._safe_read(self.settings_path)
            if not isinstance(raw, dict):
                raise ValueError("Invalid settings file. Restore a valid backup.")
            return self._sanitize_settings(raw)

    def save_settings(self, settings: Dict[str, Any]) -> Dict[str, Any]:
        with self._lock:
            current = self.load_settings()
            current.update(settings)
            sanitized = self._sanitize_settings(current)
            self._atomic_write(self.settings_path, sanitized)
            return sanitized
