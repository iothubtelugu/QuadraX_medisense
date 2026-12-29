"""Unit tests for the rule-based adherence monitoring engine."""

import asyncio
from datetime import datetime

from backend.event_manager import EventManager
from backend.hardware_adapter import HardwareAdapter
from backend.monitoring import MonitoringEngine
from backend.state_machine import DoseStateMachine
from backend.storage import StorageManager


def test_monitoring_metrics_accuracy(tmp_path):
    storage = StorageManager(data_dir=tmp_path)
    events = EventManager(storage=storage)
    ref = {}
    hw = HardwareAdapter(settings_getter=lambda: ref["sm"].get_settings() if "sm" in ref else storage.load_settings())
    sm = DoseStateMachine(storage=storage, events=events, hardware=hw)
    ref["sm"] = sm
    mon = MonitoringEngine(state_machine=sm)

    async def run():
        # Complete Slot 1 as ACKNOWLEDGED
        await sm.trigger_dose(slot=1)
        await sm.detect_ir_passage(slot=1)
        await sm.acknowledge(slot=1)

        # Complete Slot 2 as MISSED_DOSE
        await sm.update_settings({"reminder_timeout_sec": 5})
        await sm.trigger_dose(slot=2)
        await sm.detect_ir_passage(slot=2)
        await sm.process_timeouts(now_ts=datetime.now().timestamp() + 20)

        m = mon.compute_metrics()
        assert m["acknowledged"] == 1
        assert m["missed"] == 1
        assert m["today_adherence_pct"] == 50
        assert m["daily_adherence"]["adherence_pct"] == 50
        assert m["weekly_adherence"]["adherence_pct"] == 50
        assert m["monthly_adherence"]["adherence_pct"] == 50
        assert "Rule-Based" in m["engine_type"]
        assert len(m["daily_series"]) == 7

    asyncio.run(run())
