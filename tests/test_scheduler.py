"""Unit tests for the RTC Scheduler Engine."""

import asyncio
from datetime import datetime

from backend.event_manager import EventManager
from backend.hardware_adapter import HardwareAdapter
from backend.scheduler import RTCScheduler
from backend.state_machine import STATE_DISPENSED, DoseStateMachine
from backend.storage import StorageManager


def test_scheduler_triggers_due_slot_once_per_minute(tmp_path):
    storage = StorageManager(data_dir=tmp_path)
    events = EventManager(storage=storage)
    ref = {}
    hw = HardwareAdapter(settings_getter=lambda: ref["sm"].get_settings() if "sm" in ref else storage.load_settings())
    sm = DoseStateMachine(storage=storage, events=events, hardware=hw)
    ref["sm"] = sm

    async def noop():
        return None

    scheduler = RTCScheduler(state_machine=sm, on_state_change=noop)

    async def run():
        await sm.update_schedules([{"slot": 1, "medicine": "Metformin", "time": "09:30", "enabled": True}])
        now = datetime(2026, 12, 28, 9, 30, 5)
        changed1 = await scheduler.check_once(now=now)
        assert changed1 is True
        assert sm.slot_states[1]["state"] == STATE_DISPENSED

        # Second check in same minute must NOT duplicate dispense
        await sm.detect_ir_passage(slot=1)
        await sm.acknowledge(slot=1)
        changed2 = await scheduler.check_once(now=datetime(2026, 12, 28, 9, 30, 45))
        assert changed2 is False

    asyncio.run(run())
