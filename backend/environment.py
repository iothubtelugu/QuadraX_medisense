"""Virtual DHT11 Medicine Chamber Environmental Monitoring Engine for MediSense AI 3.0.

100% software-simulated environmental sensor (no physical DHT11 or ESP32 required).
Each patient unit owns an independent instance persisted in that patient's data directory.
Never assumes a universal safe storage range and never declares medication safe/unsafe.
"""

from __future__ import annotations

import logging
import random
import threading
import time
from datetime import datetime
from typing import Any, Dict, List, Optional, Tuple

from pydantic import BaseModel, ConfigDict, Field, model_validator

from backend.alert_manager import (
    PRIORITY_HIGH,
    PRIORITY_MEDIUM,
    AlertManager,
)
from backend.event_manager import EventManager
from backend.storage import StorageManager
from backend.virtual_clock import VirtualClock

logger = logging.getLogger(__name__)

# Approximate DHT11 physical specification range
DHT11_TEMP_MIN = 0.0
DHT11_TEMP_MAX = 50.0
DHT11_HUM_MIN = 20.0
DHT11_HUM_MAX = 90.0

DEFAULT_SAMPLE_INTERVAL_SEC = 2.0
DEFAULT_STALE_THRESHOLD_SEC = 10.0
MAX_HISTORY = 1500

VALID_PRESETS = (
    "normal",
    "temp_increasing",
    "temp_decreasing",
    "humidity_increasing",
    "humidity_decreasing",
    "sensor_disconnected",
    "stale_reading",
    "invalid_reading",
    "restore_normal",
)

SAFETY_NOTICE = (
    "Software-simulated DHT11 readings only (not physical sensor measurements). "
    "No single temperature or humidity range applies to every medicine. "
    "This monitor checks caregiver-entered manufacturer storage limits and does not declare medicines safe or unsafe."
)


class MedicineStorageLimit(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    slot: int = Field(..., strict=True, ge=1, le=4)
    medicine: str = Field(..., min_length=1, max_length=40)
    min_temp_c: float = Field(..., ge=DHT11_TEMP_MIN, le=DHT11_TEMP_MAX)
    max_temp_c: float = Field(..., ge=DHT11_TEMP_MIN, le=DHT11_TEMP_MAX)
    min_humidity_pct: float = Field(..., ge=DHT11_HUM_MIN, le=DHT11_HUM_MAX)
    max_humidity_pct: float = Field(..., ge=DHT11_HUM_MIN, le=DHT11_HUM_MAX)
    source: str = Field(default="", max_length=160)

    @model_validator(mode="after")
    def validate_ranges(self) -> "MedicineStorageLimit":
        if not self.min_temp_c < self.max_temp_c:
            raise ValueError(
                f"Slot {self.slot}: minimum temperature must be less than maximum temperature."
            )
        if not self.min_humidity_pct < self.max_humidity_pct:
            raise ValueError(
                f"Slot {self.slot}: minimum humidity must be less than maximum humidity."
            )
        return self


class EnvironmentSettingsModel(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    limits_configured: bool = False
    min_temp_c: Optional[float] = Field(default=None, ge=DHT11_TEMP_MIN, le=DHT11_TEMP_MAX)
    max_temp_c: Optional[float] = Field(default=None, ge=DHT11_TEMP_MIN, le=DHT11_TEMP_MAX)
    min_humidity_pct: Optional[float] = Field(default=None, ge=DHT11_HUM_MIN, le=DHT11_HUM_MAX)
    max_humidity_pct: Optional[float] = Field(default=None, ge=DHT11_HUM_MIN, le=DHT11_HUM_MAX)
    limit_source: str = Field(default="", max_length=160)
    medicine_limits: List[MedicineStorageLimit] = Field(default_factory=list, max_length=4)
    sampling_interval_sec: float = Field(default=DEFAULT_SAMPLE_INTERVAL_SEC, ge=1.0, le=60.0)
    stale_threshold_sec: float = Field(default=DEFAULT_STALE_THRESHOLD_SEC, ge=4.0, le=300.0)
    deterministic: bool = False

    @model_validator(mode="after")
    def validate_all(self) -> "EnvironmentSettingsModel":
        slots = [item.slot for item in self.medicine_limits]
        if len(slots) != len(set(slots)):
            raise ValueError("Each compartment slot can have at most one medicine storage limit.")
        if self.limits_configured:
            if (
                self.min_temp_c is None
                or self.max_temp_c is None
                or self.min_humidity_pct is None
                or self.max_humidity_pct is None
            ):
                raise ValueError(
                    "Provide minimum and maximum temperature and humidity when enabling storage limits."
                )
            if not self.min_temp_c < self.max_temp_c:
                raise ValueError("Minimum temperature must be less than maximum temperature.")
            if not self.min_humidity_pct < self.max_humidity_pct:
                raise ValueError("Minimum humidity must be less than maximum humidity.")
        else:
            if self.min_temp_c is not None and self.max_temp_c is not None and not self.min_temp_c < self.max_temp_c:
                raise ValueError("Minimum temperature must be less than maximum temperature.")
            if (
                self.min_humidity_pct is not None
                and self.max_humidity_pct is not None
                and not self.min_humidity_pct < self.max_humidity_pct
            ):
                raise ValueError("Minimum humidity must be less than maximum humidity.")
        return self


class SimulationRequestModel(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    preset: str = Field(..., min_length=1, max_length=40)
    deterministic: Optional[bool] = None
    steps: int = Field(default=1, strict=True, ge=1, le=60)

    @model_validator(mode="after")
    def validate_preset(self) -> "SimulationRequestModel":
        val = self.preset.lower()
        if val not in VALID_PRESETS:
            raise ValueError(f"Unsupported simulation preset '{self.preset}'.")
        self.preset = val
        return self


def default_environment_settings(patient_id: str) -> Dict[str, Any]:
    return {
        "patient_id": patient_id,
        "limits_configured": False,
        "min_temp_c": None,
        "max_temp_c": None,
        "min_humidity_pct": None,
        "max_humidity_pct": None,
        "limit_source": "",
        "medicine_limits": [],
        "sampling_interval_sec": DEFAULT_SAMPLE_INTERVAL_SEC,
        "stale_threshold_sec": DEFAULT_STALE_THRESHOLD_SEC,
        "deterministic": False,
    }


def _is_valid_reading(temp: Any, hum: Any) -> bool:
    if isinstance(temp, bool) or isinstance(hum, bool):
        return False
    try:
        t = float(temp)
        h = float(hum)
    except (TypeError, ValueError):
        return False
    if t != t or h != h:  # NaN guard
        return False
    return DHT11_TEMP_MIN <= t <= DHT11_TEMP_MAX and DHT11_HUM_MIN <= h <= DHT11_HUM_MAX


class VirtualDHT11Engine:
    """Independent per-patient software-simulated DHT11 chamber sensor."""

    SENSOR_MODEL = "Virtual DHT11 (Software Simulated)"

    def __init__(
        self,
        storage: StorageManager,
        clock: VirtualClock,
        alert_manager: AlertManager,
        events: EventManager,
    ) -> None:
        self.storage = storage
        self.clock = clock
        self.alerts = alert_manager
        self.events = events
        self._lock = threading.RLock()

        self.settings_path = self.storage.data_dir / "environment_settings.json"
        self.history_path = self.storage.data_dir / "environment_history.json"

        self.settings: Dict[str, Any] = default_environment_settings(self.storage.patient_id)
        self._history: List[Dict[str, Any]] = []

        # Live reading baseline seeded stably per patient ID
        seed = sum(ord(ch) * (i + 1) for i, ch in enumerate(self.storage.patient_id))
        self._rng = random.Random(seed)
        self._base_temp = round(22.0 + (seed % 7) * 0.25, 1)
        self._base_hum = round(46.0 + (seed % 9) * 0.5, 1)

        self.temperature_c: Optional[float] = self._base_temp
        self.humidity_pct: Optional[float] = self._base_hum
        self._last_good_temp: float = self._base_temp
        self._last_good_hum: float = self._base_hum
        self.sensor_status: str = "ONLINE"  # ONLINE, DISCONNECTED, STALE, INVALID_READING
        self.preset: str = "normal"
        self.last_raw_error: Optional[str] = None
        self.temp_condition: str = "LIMITS_UNCONFIGURED"
        self.humidity_condition: str = "LIMITS_UNCONFIGURED"
        self.chamber_condition: str = "LIMITS_UNCONFIGURED"

        now = self.clock.now()
        self.last_updated_iso: str = now.isoformat(timespec="seconds")
        self.last_valid_ts: float = now.timestamp()
        self._last_sample_mono: float = time.monotonic()
        self._step_counter: int = 0

        self.reload()

    def reload(self) -> None:
        with self._lock:
            self._load_settings_unlocked()
            self._load_history_unlocked()
            # Rehydrate last valid sample if history exists and preserve sensor state
            if self._history:
                latest = self._history[-1]
                self.sensor_status = str(latest.get("sensor_status", "ONLINE"))
                self.last_updated_iso = str(latest.get("timestamp", self.last_updated_iso))
                if latest.get("valid") and _is_valid_reading(latest.get("temperature_c"), latest.get("humidity_pct")):
                    self.temperature_c = float(latest["temperature_c"])
                    self.humidity_pct = float(latest["humidity_pct"])
                    self._last_good_temp = self.temperature_c
                    self._last_good_hum = self.humidity_pct
                    try:
                        self.last_valid_ts = datetime.fromisoformat(self.last_updated_iso).timestamp()
                    except ValueError:
                        self.last_valid_ts = self.clock.now().timestamp()
                elif self.sensor_status in ("DISCONNECTED", "INVALID_READING"):
                    self.temperature_c = None
                    self.humidity_pct = None
            self._evaluate_conditions_unlocked()

    def _load_settings_unlocked(self) -> None:
        if not self.settings_path.exists():
            defaults = default_environment_settings(self.storage.patient_id)
            self.storage._atomic_write(self.settings_path, defaults)
            self.settings = defaults
            return
        raw = self.storage._safe_read(self.settings_path)
        if not isinstance(raw, dict) or raw.get("patient_id", self.storage.patient_id) != self.storage.patient_id:
            raise ValueError(f"Invalid patient data in {self.settings_path.name}")
        clean_raw = {k: v for k, v in raw.items() if k != "patient_id"}
        validated = EnvironmentSettingsModel.model_validate(clean_raw)
        self.settings = {"patient_id": self.storage.patient_id, **validated.model_dump()}

    def _load_history_unlocked(self) -> None:
        if not self.history_path.exists():
            self.storage._atomic_write(self.history_path, [])
            self._history = []
            return
        raw = self.storage._safe_read(self.history_path)
        if not isinstance(raw, list) or any(
            not isinstance(r, dict) or r.get("patient_id", self.storage.patient_id) != self.storage.patient_id
            for r in raw
        ):
            raise ValueError(f"Invalid patient data in {self.history_path.name}")
        self._history = raw[-MAX_HISTORY:]

    def _active_bounds_unlocked(self) -> Tuple[Optional[float], Optional[float], Optional[float], Optional[float], str]:
        """Return effective (min_t, max_t, min_h, max_h, source_label) from configured limits only."""
        candidates_min_t: List[float] = []
        candidates_max_t: List[float] = []
        candidates_min_h: List[float] = []
        candidates_max_h: List[float] = []
        sources: List[str] = []

        if self.settings.get("limits_configured"):
            candidates_min_t.append(float(self.settings["min_temp_c"]))
            candidates_max_t.append(float(self.settings["max_temp_c"]))
            candidates_min_h.append(float(self.settings["min_humidity_pct"]))
            candidates_max_h.append(float(self.settings["max_humidity_pct"]))
            src = self.settings.get("limit_source") or "Configured chamber limit"
            sources.append(src)

        for item in self.settings.get("medicine_limits", []):
            candidates_min_t.append(float(item["min_temp_c"]))
            candidates_max_t.append(float(item["max_temp_c"]))
            candidates_min_h.append(float(item["min_humidity_pct"]))
            candidates_max_h.append(float(item["max_humidity_pct"]))
            sources.append(f"Slot {item['slot']} ({item['medicine']})")

        if not candidates_min_t:
            return None, None, None, None, ""
        # Intersection of configured ranges; if disjoint, fall back to global or first limit.
        min_t = max(candidates_min_t)
        max_t = min(candidates_max_t)
        min_h = max(candidates_min_h)
        max_h = min(candidates_max_h)
        if min_t >= max_t:
            min_t, max_t = candidates_min_t[0], candidates_max_t[0]
        if min_h >= max_h:
            min_h, max_h = candidates_min_h[0], candidates_max_h[0]
        return min_t, max_t, min_h, max_h, " · ".join(sources[:3])

    def _evaluate_conditions_unlocked(self) -> Tuple[List[Tuple[str, str, str, str, Optional[str], Optional[str], Optional[int], str]], bool]:
        """Classify current reading against configured limits without claiming medicine safety.

        Returns (alerts_to_raise, outside_limits).
        """
        pending_alerts: List[Tuple[str, str, str, str, Optional[str], Optional[str], Optional[int], str]] = []
        if self.sensor_status != "ONLINE" or not _is_valid_reading(self.temperature_c, self.humidity_pct):
            self.temp_condition = "UNAVAILABLE"
            self.humidity_condition = "UNAVAILABLE"
            self.chamber_condition = self.sensor_status
            return pending_alerts, False

        temp = float(self.temperature_c)  # type: ignore[arg-type]
        hum = float(self.humidity_pct)  # type: ignore[arg-type]
        min_t, max_t, min_h, max_h, source_label = self._active_bounds_unlocked()

        if min_t is None or max_t is None or min_h is None or max_h is None:
            self.temp_condition = "LIMITS_UNCONFIGURED"
            self.humidity_condition = "LIMITS_UNCONFIGURED"
            self.chamber_condition = "LIMITS_UNCONFIGURED"
            return pending_alerts, False

        outside = False
        # Global configured bounds check
        if self.settings.get("limits_configured"):
            g_min_t = float(self.settings["min_temp_c"])
            g_max_t = float(self.settings["max_temp_c"])
            g_min_h = float(self.settings["min_humidity_pct"])
            g_max_h = float(self.settings["max_humidity_pct"])
            g_src = self.settings.get("limit_source") or "Configured chamber limits"

            if temp > g_max_t:
                self.temp_condition = "HIGH"
                outside = True
                pending_alerts.append((
                    "ENV_HIGH_TEMP", PRIORITY_HIGH, "High Chamber Temperature",
                    f"Simulated chamber temperature {temp:.1f}°C exceeded configured max {g_max_t:.1f}°C ({g_src}).",
                    f"{temp:.1f}°C", f"Max {g_max_t:.1f}°C", None, "Chamber",
                ))
            elif temp < g_min_t:
                self.temp_condition = "LOW"
                outside = True
                pending_alerts.append((
                    "ENV_LOW_TEMP", PRIORITY_HIGH, "Low Chamber Temperature",
                    f"Simulated chamber temperature {temp:.1f}°C fell below configured min {g_min_t:.1f}°C ({g_src}).",
                    f"{temp:.1f}°C", f"Min {g_min_t:.1f}°C", None, "Chamber",
                ))
            else:
                self.temp_condition = "WITHIN_LIMITS"

            if hum > g_max_h:
                self.humidity_condition = "HIGH"
                outside = True
                pending_alerts.append((
                    "ENV_HIGH_HUMIDITY", PRIORITY_MEDIUM, "High Chamber Humidity",
                    f"Simulated relative humidity {hum:.1f}% exceeded configured max {g_max_h:.1f}% ({g_src}).",
                    f"{hum:.1f}%", f"Max {g_max_h:.1f}%", None, "Chamber",
                ))
            elif hum < g_min_h:
                self.humidity_condition = "LOW"
                outside = True
                pending_alerts.append((
                    "ENV_LOW_HUMIDITY", PRIORITY_MEDIUM, "Low Chamber Humidity",
                    f"Simulated relative humidity {hum:.1f}% fell below configured min {g_min_h:.1f}% ({g_src}).",
                    f"{hum:.1f}%", f"Min {g_min_h:.1f}%", None, "Chamber",
                ))
            else:
                self.humidity_condition = "WITHIN_LIMITS"
        else:
            # Evaluate strictly against per-medicine configured limits
            self.temp_condition = "WITHIN_LIMITS"
            self.humidity_condition = "WITHIN_LIMITS"

        # Per-medicine storage limit checks
        for item in self.settings.get("medicine_limits", []):
            slot = int(item["slot"])
            med = item["medicine"]
            m_src = item.get("source") or f"Slot {slot} manufacturer limits"
            if temp > float(item["max_temp_c"]):
                self.temp_condition = "HIGH"
                outside = True
                pending_alerts.append((
                    "ENV_HIGH_TEMP", PRIORITY_HIGH, f"High Temperature · {med}",
                    f"Simulated reading {temp:.1f}°C exceeded max {float(item['max_temp_c']):.1f}°C for {med} (Slot {slot}, {m_src}).",
                    f"{temp:.1f}°C", f"Max {float(item['max_temp_c']):.1f}°C", slot, med,
                ))
            elif temp < float(item["min_temp_c"]):
                self.temp_condition = "LOW"
                outside = True
                pending_alerts.append((
                    "ENV_LOW_TEMP", PRIORITY_HIGH, f"Low Temperature · {med}",
                    f"Simulated reading {temp:.1f}°C fell below min {float(item['min_temp_c']):.1f}°C for {med} (Slot {slot}, {m_src}).",
                    f"{temp:.1f}°C", f"Min {float(item['min_temp_c']):.1f}°C", slot, med,
                ))
            if hum > float(item["max_humidity_pct"]):
                self.humidity_condition = "HIGH"
                outside = True
                pending_alerts.append((
                    "ENV_HIGH_HUMIDITY", PRIORITY_MEDIUM, f"High Humidity · {med}",
                    f"Simulated reading {hum:.1f}% exceeded max {float(item['max_humidity_pct']):.1f}% for {med} (Slot {slot}, {m_src}).",
                    f"{hum:.1f}%", f"Max {float(item['max_humidity_pct']):.1f}%", slot, med,
                ))
            elif hum < float(item["min_humidity_pct"]):
                self.humidity_condition = "LOW"
                outside = True
                pending_alerts.append((
                    "ENV_LOW_HUMIDITY", PRIORITY_MEDIUM, f"Low Humidity · {med}",
                    f"Simulated reading {hum:.1f}% fell below min {float(item['min_humidity_pct']):.1f}% for {med} (Slot {slot}, {m_src}).",
                    f"{hum:.1f}%", f"Min {float(item['min_humidity_pct']):.1f}%", slot, med,
                ))

        self.chamber_condition = "OUT_OF_LIMITS" if outside else "WITHIN_LIMITS"
        return pending_alerts, outside

    def _next_step_delta(self, deterministic: bool) -> Tuple[float, float]:
        self._step_counter += 1
        preset = self.preset
        if preset == "temp_increasing":
            dt = 1.5 if deterministic else self._rng.uniform(1.2, 1.8)
            dh = 0.0 if deterministic else self._rng.uniform(-0.3, 0.3)
        elif preset == "temp_decreasing":
            dt = -1.5 if deterministic else self._rng.uniform(-1.8, -1.2)
            dh = 0.0 if deterministic else self._rng.uniform(-0.3, 0.3)
        elif preset == "humidity_increasing":
            dt = 0.0 if deterministic else self._rng.uniform(-0.15, 0.15)
            dh = 3.0 if deterministic else self._rng.uniform(2.5, 3.5)
        elif preset == "humidity_decreasing":
            dt = 0.0 if deterministic else self._rng.uniform(-0.15, 0.15)
            dh = -3.0 if deterministic else self._rng.uniform(-3.5, -2.5)
        else:
            # Gentle realistic drift anchored toward the patient's baseline
            if deterministic:
                pattern = (0.15, 0.1, -0.15, -0.1)
                h_pattern = (0.4, -0.2, -0.4, 0.2)
                dt = pattern[(self._step_counter - 1) % len(pattern)]
                dh = h_pattern[(self._step_counter - 1) % len(h_pattern)]
            else:
                temp_pull = (self._base_temp - self._last_good_temp) * 0.12
                hum_pull = (self._base_hum - self._last_good_hum) * 0.12
                dt = temp_pull + self._rng.uniform(-0.25, 0.25)
                dh = hum_pull + self._rng.uniform(-0.6, 0.6)
        return dt, dh

    def _raise_env_alerts(
        self,
        alerts_to_raise: List[Tuple[str, str, str, str, Optional[str], Optional[str], Optional[int], str]],
        now: datetime,
    ) -> None:
        for alert_type, prio, title, desc, cur_reading, cfg_limit, slot, med in alerts_to_raise:
            self.alerts.create_alert(
                alert_type=alert_type,
                priority=prio,
                title=title,
                description=desc,
                slot=slot,
                medicine=med,
                timestamp=now,
                metadata={
                    "category": "ENVIRONMENT",
                    "current_reading": cur_reading,
                    "configured_limit": cfg_limit,
                    "temperature_c": self.temperature_c,
                    "humidity_pct": self.humidity_pct,
                    "is_simulated": True,
                },
            )

    def _append_history_unlocked(self, entry: Dict[str, Any]) -> None:
        self._history = (self._history + [entry])[-MAX_HISTORY:]
        self.storage._atomic_write(self.history_path, self._history)

    def sample(self, now: Optional[datetime] = None, force_stale: bool = False) -> Dict[str, Any]:
        """Generate one virtual DHT11 reading, validate it, persist history, and evaluate alerts."""
        with self._lock:
            current = now or self.clock.now()
            iso = current.isoformat(timespec="seconds")
            self._last_sample_mono = time.monotonic()
            interval = float(self.settings.get("sampling_interval_sec", DEFAULT_SAMPLE_INTERVAL_SEC))
            stale_limit = float(self.settings.get("stale_threshold_sec", DEFAULT_STALE_THRESHOLD_SEC))
            deterministic = bool(self.settings.get("deterministic", False))

            if self.preset == "sensor_disconnected":
                self.sensor_status = "DISCONNECTED"
                self.temperature_c = None
                self.humidity_pct = None
                self.last_raw_error = "Virtual DHT11 sensor disconnected — no data frame received."
                self.last_updated_iso = iso
                self._evaluate_conditions_unlocked()
                entry = {
                    "patient_id": self.storage.patient_id,
                    "date": current.strftime("%Y-%m-%d"),
                    "time": current.strftime("%H:%M:%S"),
                    "timestamp": iso,
                    "temperature_c": None,
                    "humidity_pct": None,
                    "sensor_status": "DISCONNECTED",
                    "valid": False,
                    "stale": False,
                    "outside_limits": False,
                    "temp_condition": "UNAVAILABLE",
                    "humidity_condition": "UNAVAILABLE",
                    "interval_sec": interval,
                    "measurement_origin": "SIMULATED_SENSOR",
                    "error": self.last_raw_error,
                }
                self._append_history_unlocked(entry)
                self._raise_env_alerts([(
                    "ENV_SENSOR_DISCONNECTED", PRIORITY_HIGH, "Virtual DHT11 Disconnected",
                    "Virtual chamber environmental sensor is disconnected. Missing readings are NOT treated as normal.",
                    "No reading", "Online sensor", None, "Chamber",
                )], current)
                return entry

            if self.preset == "invalid_reading":
                # Simulate corrupted/out-of-range DHT11 payload and reject it cleanly.
                raw_t, raw_h = 99.9, 140.0
                if not _is_valid_reading(raw_t, raw_h):
                    self.sensor_status = "INVALID_READING"
                    self.temperature_c = None
                    self.humidity_pct = None
                    self.last_raw_error = f"Rejected out-of-range raw reading ({raw_t}°C, {raw_h}% RH)."
                    self.last_updated_iso = iso
                    self._evaluate_conditions_unlocked()
                    entry = {
                        "patient_id": self.storage.patient_id,
                        "date": current.strftime("%Y-%m-%d"),
                        "time": current.strftime("%H:%M:%S"),
                        "timestamp": iso,
                        "temperature_c": None,
                        "humidity_pct": None,
                        "sensor_status": "INVALID_READING",
                        "valid": False,
                        "stale": False,
                        "outside_limits": False,
                        "temp_condition": "UNAVAILABLE",
                        "humidity_condition": "UNAVAILABLE",
                        "interval_sec": interval,
                        "measurement_origin": "SIMULATED_SENSOR",
                        "error": self.last_raw_error,
                    }
                    self._append_history_unlocked(entry)
                    self._raise_env_alerts([(
                        "ENV_INVALID_READING", PRIORITY_HIGH, "Invalid DHT11 Reading Rejected",
                        f"Rejected corrupted virtual DHT11 frame ({raw_t}°C, {raw_h}% RH outside 0–50°C / 20–90% RH).",
                        "Rejected frame", "0–50°C / 20–90% RH", None, "Chamber",
                    )], current)
                    return entry

            if self.preset == "stale_reading":
                age = max(0.0, current.timestamp() - self.last_valid_ts)
                if force_stale or age >= stale_limit:
                    self.sensor_status = "STALE"
                    self.last_raw_error = f"No fresh reading for {round(max(age, stale_limit))}s (threshold {round(stale_limit)}s)."
                    self.last_updated_iso = iso
                    self._evaluate_conditions_unlocked()
                    entry = {
                        "patient_id": self.storage.patient_id,
                        "date": current.strftime("%Y-%m-%d"),
                        "time": current.strftime("%H:%M:%S"),
                        "timestamp": iso,
                        "temperature_c": None,
                        "humidity_pct": None,
                        "sensor_status": "STALE",
                        "valid": False,
                        "stale": True,
                        "outside_limits": False,
                        "temp_condition": "UNAVAILABLE",
                        "humidity_condition": "UNAVAILABLE",
                        "interval_sec": interval,
                        "measurement_origin": "SIMULATED_SENSOR",
                        "error": self.last_raw_error,
                    }
                    self._append_history_unlocked(entry)
                    self._raise_env_alerts([(
                        "ENV_STALE_READING", PRIORITY_MEDIUM, "Stale DHT11 Reading",
                        f"Virtual chamber sensor stopped updating ({self.last_raw_error}).",
                        "Stale reading", f"<= {round(stale_limit)}s age", None, "Chamber",
                    )], current)
                    return entry

            # Normal or ramp gradual update clamped to DHT11 range
            dt, dh = self._next_step_delta(deterministic=deterministic)
            new_t = round(max(DHT11_TEMP_MIN, min(DHT11_TEMP_MAX, self._last_good_temp + dt)), 1)
            new_h = round(max(DHT11_HUM_MIN, min(DHT11_HUM_MAX, self._last_good_hum + dh)), 1)

            self._last_good_temp = new_t
            self._last_good_hum = new_h
            self.temperature_c = new_t
            self.humidity_pct = new_h
            self.sensor_status = "ONLINE"
            self.last_raw_error = None
            self.last_updated_iso = iso
            self.last_valid_ts = current.timestamp()

            alerts_to_raise, outside = self._evaluate_conditions_unlocked()
            entry = {
                "patient_id": self.storage.patient_id,
                "date": current.strftime("%Y-%m-%d"),
                "time": current.strftime("%H:%M:%S"),
                "timestamp": iso,
                "temperature_c": new_t,
                "humidity_pct": new_h,
                "sensor_status": "ONLINE",
                "valid": True,
                "stale": False,
                "outside_limits": outside,
                "temp_condition": self.temp_condition,
                "humidity_condition": self.humidity_condition,
                "interval_sec": interval,
                "measurement_origin": "SIMULATED_SENSOR",
                "error": None,
            }
            self._append_history_unlocked(entry)
            if alerts_to_raise:
                self._raise_env_alerts(alerts_to_raise, current)
            return entry

    def maybe_sample(self) -> bool:
        """Called by RTCScheduler loop; emits one reading per configured sampling interval."""
        with self._lock:
            interval = float(self.settings.get("sampling_interval_sec", DEFAULT_SAMPLE_INTERVAL_SEC))
            if (time.monotonic() - self._last_sample_mono) < interval:
                return False
        self.sample()
        return True

    def set_simulation(
        self,
        preset: str,
        deterministic: Optional[bool] = None,
        steps: int = 1,
    ) -> Dict[str, Any]:
        with self._lock:
            if deterministic is not None:
                self.settings["deterministic"] = bool(deterministic)
                self.storage._atomic_write(self.settings_path, self.settings)

            p = preset.lower()
            if p not in VALID_PRESETS:
                raise ValueError(f"Unsupported preset: {preset}")

            if p == "restore_normal":
                self.preset = "normal"
                self.sensor_status = "ONLINE"
                self.last_raw_error = None
                self._last_good_temp = self._base_temp
                self._last_good_hum = self._base_hum
                self.temperature_c = self._base_temp
                self.humidity_pct = self._base_hum
                self.last_valid_ts = self.clock.now().timestamp()
            else:
                if p == "stale_reading":
                    self.preset = p
                    self.sample(force_stale=True)
                    return self.snapshot()
                self.preset = p

            count = max(1, min(60, int(steps)))
            for _ in range(count):
                self.sample(force_stale=(self.preset == "stale_reading"))
            return self.snapshot()

    def update_settings(self, payload: Dict[str, Any]) -> Dict[str, Any]:
        with self._lock:
            merged = {
                k: v for k, v in self.settings.items() if k != "patient_id"
            }
            merged.update(payload)
            validated = EnvironmentSettingsModel.model_validate(merged)
            self.settings = {"patient_id": self.storage.patient_id, **validated.model_dump()}
            self.storage._atomic_write(self.settings_path, self.settings)
            alerts_to_raise, _ = self._evaluate_conditions_unlocked()
            if alerts_to_raise:
                self._raise_env_alerts(alerts_to_raise, self.clock.now())
            self.events.log_event(
                event_type="ENV_SETTINGS_UPDATED",
                status="Configured" if self.settings["limits_configured"] or self.settings["medicine_limits"] else "Limits Cleared",
                message="Updated virtual DHT11 chamber storage limits / sampling settings.",
                medicine="Chamber",
                mode="SIMULATION",
            )
            return dict(self.settings)

    def get_history(
        self,
        limit: int = 120,
        date_from: Optional[str] = None,
        date_to: Optional[str] = None,
    ) -> List[Dict[str, Any]]:
        with self._lock:
            items = self._history
            if date_from:
                items = [r for r in items if str(r.get("date", "")) >= date_from]
            if date_to:
                items = [r for r in items if str(r.get("date", "")) <= date_to]
            return items[-limit:] if limit > 0 else list(items)

    def compute_summary(
        self,
        date_from: Optional[str] = None,
        date_to: Optional[str] = None,
    ) -> Dict[str, Any]:
        rows = self.get_history(limit=0, date_from=date_from, date_to=date_to)
        valid_rows = [r for r in rows if r.get("valid")]
        missing_rows = [r for r in rows if not r.get("valid")]
        temps = [float(r["temperature_c"]) for r in valid_rows if r.get("temperature_c") is not None]
        hums = [float(r["humidity_pct"]) for r in valid_rows if r.get("humidity_pct") is not None]
        outside_sec = round(
            sum(float(r.get("interval_sec", DEFAULT_SAMPLE_INTERVAL_SEC)) for r in valid_rows if r.get("outside_limits")),
            1,
        )
        total = len(rows)
        availability = round((len(valid_rows) / total) * 100, 1) if total > 0 else None
        return {
            "total_samples": total,
            "valid_samples": len(valid_rows),
            "missing_or_fault_samples": len(missing_rows),
            "availability_pct": availability,
            "time_outside_limits_sec": outside_sec,
            "temp_min_c": min(temps) if temps else None,
            "temp_max_c": max(temps) if temps else None,
            "hum_min_pct": min(hums) if hums else None,
            "hum_max_pct": max(hums) if hums else None,
            "limits_configured": bool(self.settings.get("limits_configured") or self.settings.get("medicine_limits")),
        }

    def active_env_alerts(self) -> List[Dict[str, Any]]:
        return [
            a for a in self.alerts.get_alerts(include_resolved=False, sort_by="priority")
            if str(a.get("type", "")).startswith("ENV_")
        ]

    def compact_snapshot(self) -> Dict[str, Any]:
        with self._lock:
            env_alerts = self.active_env_alerts()
            return {
                "patient_id": self.storage.patient_id,
                "is_simulated": True,
                "sensor_status": self.sensor_status,
                "temperature_c": self.temperature_c,
                "humidity_pct": self.humidity_pct,
                "temp_condition": self.temp_condition,
                "humidity_condition": self.humidity_condition,
                "chamber_condition": self.chamber_condition,
                "last_updated": self.last_updated_iso,
                "env_alert_count": len(env_alerts),
            }

    def snapshot(self, history_limit: int = 40) -> Dict[str, Any]:
        with self._lock:
            age = max(0, round(self.clock.now().timestamp() - self.last_valid_ts))
            env_alerts = self.active_env_alerts()
            return {
                "patient_id": self.storage.patient_id,
                "is_simulated": True,
                "measurement_origin": "SIMULATED_SENSOR",
                "sensor_model": self.SENSOR_MODEL,
                "sensor_range": {
                    "temp_min_c": DHT11_TEMP_MIN,
                    "temp_max_c": DHT11_TEMP_MAX,
                    "hum_min_pct": DHT11_HUM_MIN,
                    "hum_max_pct": DHT11_HUM_MAX,
                },
                "sensor_status": self.sensor_status,
                "preset": self.preset,
                "deterministic": bool(self.settings.get("deterministic", False)),
                "temperature_c": self.temperature_c,
                "humidity_pct": self.humidity_pct,
                "temp_condition": self.temp_condition,
                "humidity_condition": self.humidity_condition,
                "chamber_condition": self.chamber_condition,
                "last_updated": self.last_updated_iso,
                "stale_age_sec": age,
                "error_message": self.last_raw_error,
                "settings": dict(self.settings),
                "active_alerts": env_alerts,
                "env_alert_count": len(env_alerts),
                "summary": self.compute_summary(),
                "history": self.get_history(limit=history_limit),
                "safety_notice": SAFETY_NOTICE,
            }
