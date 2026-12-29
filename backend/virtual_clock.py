"""Central Virtual Time Machine & deterministic simulation clock for MediSense AI 2.0."""

from __future__ import annotations

import math
import threading
import time
from datetime import datetime, timedelta
from typing import Any, Dict, List, Optional


class VirtualClock:
    """Single source of time for scheduler, state machine, timeouts, alerts, and analytics."""

    VALID_SPEEDS = (1, 10, 60)

    def __init__(self, initial_dt: Optional[datetime] = None) -> None:
        self._lock = threading.RLock()
        self._speed: int = 1
        self._paused: bool = False
        self._manual_offset_used: bool = False
        self._anchor_real: float = time.monotonic()
        self._anchor_sim: datetime = initial_dt or datetime.now()

    def _compute_now_unlocked(self) -> datetime:
        if self._paused:
            return self._anchor_sim
        elapsed_real = max(0.0, time.monotonic() - self._anchor_real)
        return self._anchor_sim + timedelta(seconds=elapsed_real * self._speed)

    def _commit_unlocked(self) -> datetime:
        current = self._compute_now_unlocked()
        self._anchor_sim = current
        self._anchor_real = time.monotonic()
        return current

    def now(self) -> datetime:
        with self._lock:
            return self._compute_now_unlocked()

    def timestamp(self) -> float:
        return self.now().timestamp()

    @property
    def speed(self) -> int:
        with self._lock:
            return self._speed

    @property
    def paused(self) -> bool:
        with self._lock:
            return self._paused

    @property
    def is_accelerated(self) -> bool:
        with self._lock:
            return self._speed != 1 or self._paused or self._manual_offset_used

    def set_speed(self, speed: int) -> Dict[str, Any]:
        if speed not in self.VALID_SPEEDS:
            raise ValueError(f"Unsupported speed {speed}. Choose from {self.VALID_SPEEDS}.")
        with self._lock:
            self._commit_unlocked()
            self._speed = speed
            return self.snapshot()

    def pause(self) -> Dict[str, Any]:
        with self._lock:
            self._commit_unlocked()
            self._paused = True
            return self.snapshot()

    def resume(self) -> Dict[str, Any]:
        with self._lock:
            if self._paused:
                self._anchor_real = time.monotonic()
            self._paused = False
            return self.snapshot()

    def advance(self, seconds: float) -> tuple[datetime, datetime]:
        """Advances simulated time cleanly and returns (before_dt, after_dt)."""
        if seconds < 0:
            raise ValueError("Cannot advance virtual clock backwards.")
        with self._lock:
            before = self._commit_unlocked()
            after = before + timedelta(seconds=seconds)
            self._anchor_sim = after
            self._anchor_real = time.monotonic()
            if seconds > 0:
                self._manual_offset_used = True
            return before, after

    def set_datetime(self, target: datetime) -> tuple[datetime, datetime]:
        with self._lock:
            before = self._commit_unlocked()
            self._anchor_sim = target
            self._anchor_real = time.monotonic()
            self._manual_offset_used = True
            return before, target

    def reset(self) -> Dict[str, Any]:
        with self._lock:
            self._speed = 1
            self._paused = False
            self._manual_offset_used = False
            self._anchor_real = time.monotonic()
            self._anchor_sim = datetime.now()
            return self.snapshot()

    def find_next_schedule_target(
        self, schedules: List[Dict[str, Any]], occurrences=()
    ) -> Optional[tuple[Dict[str, Any], datetime]]:
        """Select the same unused occurrence shown in the countdown."""
        for item in self.upcoming_timeline(schedules, occurrences):
            if item["enabled"]:
                sched = next(s for s in schedules if s["slot"] == item["slot"])
                return {**sched, "time": item["time"], "tablets_per_dose": item["tablets_per_dose"]}, datetime.fromisoformat(item["target_iso"])
        return None

    def upcoming_timeline(self, schedules: List[Dict[str, Any]], occurrences=()) -> List[Dict[str, Any]]:
        """Builds a sorted visual timeline of upcoming enabled doses relative to virtual clock."""
        current = self.now()
        items: List[Dict[str, Any]] = []
        for sched in schedules:
            for time in sched.get("times", [sched["time"]]):
                try:
                    hh, mm = map(int, time.split(":"))
                except ValueError:
                    continue
                dt_target = current.replace(hour=hh, minute=mm, second=0, microsecond=0)
                while dt_target <= current or (int(sched["slot"]), dt_target.strftime("%Y-%m-%d_%H:%M")) in occurrences:
                    dt_target += timedelta(days=1)
                days_ahead = (dt_target.date() - current.date()).days
                delta_min = math.ceil((dt_target - current).total_seconds() / 60)
                items.append(
                    {
                        "slot": int(sched["slot"]),
                        "medicine": sched["medicine"],
                        "time": time,
                        "tablets_per_dose": sched.get("quantities", {}).get(time, sched.get("tablets_per_dose", 1)),
                        "enabled": bool(sched.get("enabled", True)),
                        "is_tomorrow": days_ahead == 1,
                        "days_ahead": days_ahead,
                        "in_minutes": delta_min,
                        "target_iso": dt_target.isoformat(timespec="seconds"),
                    }
                )
        items.sort(key=lambda x: (not x["enabled"], x["in_minutes"], x["slot"]))
        return items

    def snapshot(self, schedules: Optional[List[Dict[str, Any]]] = None, occurrences=()) -> Dict[str, Any]:
        with self._lock:
            now_dt = self._compute_now_unlocked()
            real_dt = datetime.now()
            offset_sec = round((now_dt - real_dt).total_seconds())
            payload: Dict[str, Any] = {
                "simulated_iso": now_dt.isoformat(timespec="seconds"),
                "simulated_date": now_dt.strftime("%Y-%m-%d"),
                "simulated_time": now_dt.strftime("%H:%M:%S"),
                "simulated_hm": now_dt.strftime("%H:%M"),
                "speed": self._speed,
                "paused": self._paused,
                "is_accelerated": self._speed != 1 or self._paused or self._manual_offset_used,
                "offset_seconds": offset_sec,
                "clock_label": (
                    "PAUSED (VIRTUAL CLOCK)"
                    if self._paused
                    else (f"SIMULATED {self._speed}x" if self._speed != 1 or self._manual_offset_used else "REAL-TIME 1x (VIRTUAL RTC)")
                ),
            }
            if schedules is not None:
                payload["upcoming_timeline"] = self.upcoming_timeline(schedules, occurrences)
            return payload
