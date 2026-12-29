"""Chronological event logging engine persisted to events.json using VirtualClock."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any, Dict, List, Optional

from backend.storage import StorageManager
from config import CAPACITY
from backend.virtual_clock import VirtualClock


INITIAL_STOCK = 12
LOW_STOCK = 5


def inventory_from(events):
    """Each new event carries the current counts so journal truncation is safe."""
    counts = events[-1].get("stock") if events and "stock" in events[-1] else [INITIAL_STOCK] * 4
    if not isinstance(counts, list) or len(counts) != 4 or any(
        type(n) is not int or not 0 <= n <= CAPACITY for n in counts
    ):
        raise ValueError("Invalid inventory record.")
    return counts.copy()


class EventManager:
    """Appends and queries MediSense AI events. Event history is never cleared on normal reset."""

    def __init__(
        self,
        storage: StorageManager,
        clock: Optional[VirtualClock] = None,
        max_events: int = 3000,
    ) -> None:
        self.storage = storage
        self.clock = clock or VirtualClock()
        self.max_events = max_events
        self._events: List[Dict[str, Any]] = self.storage.load_events()

    @property
    def stock(self) -> List[int]:
        return inventory_from(self._events)

    def log_event(
        self,
        event_type: str,
        status: str,
        message: str,
        medicine: str = "System",
        slot: Optional[int] = None,
        mode: str = "SIMULATION",
        timestamp: Optional[datetime] = None,
        episode_id: Optional[str] = None,
        simulated_data: bool = True,
        schedule_key: Optional[str] = None,
        stock_delta: int = 0,
    ) -> Dict[str, Any]:
        now = timestamp or self.clock.now()
        entry: Dict[str, Any] = {
            "patient_id": self.storage.patient_id,
            "id": uuid.uuid4().hex[:10],
            "date": now.strftime("%Y-%m-%d"),
            "time": now.strftime("%H:%M:%S"),
            "timestamp": now.isoformat(timespec="seconds"),
            "medicine": medicine,
            "slot": slot,
            "event_type": event_type,
            "status": status,
            "message": message,
            "mode": mode,
            "episode_id": episode_id,
            "simulated_data": simulated_data,
        }
        if schedule_key:
            entry["plan_revision"] = getattr(self, "plan_revision", 0)
            entry["schedule_key"] = schedule_key
        # Persist passage and inventory in the same atomic JSON replacement.
        counts = self.stock
        if stock_delta:
            if slot not in (1, 2, 3, 4) or not 0 <= counts[slot-1] + stock_delta <= CAPACITY:
                raise ValueError("Inventory change out of range.")
            counts[slot-1] += stock_delta
            entry["stock_delta"] = stock_delta
        entry["stock"] = counts
        updated = (self._events + [entry])[-self.max_events :]
        self.storage.save_events(updated)
        self._events = updated
        return entry

    def get_events(self, limit: int = 200, newest_first: bool = True) -> List[Dict[str, Any]]:
        slice_items = self._events[-limit:] if limit > 0 else list(self._events)
        if newest_first:
            return list(reversed(slice_items))
        return slice_items

    def all_events(self) -> List[Dict[str, Any]]:
        return list(self._events)
