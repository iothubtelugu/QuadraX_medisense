"""Unit tests for MediSense AI 8-state medication dispensing state machine."""

import asyncio
from datetime import datetime

from backend.event_manager import EventManager
from backend.hardware_adapter import HardwareAdapter
from backend.state_machine import (
    STATE_ACKNOWLEDGED,
    STATE_DISPENSE_FAULT,
    STATE_DISPENSED,
    STATE_EMERGENCY_ACTIVE,
    STATE_MISSED_DOSE,
    STATE_PASSAGE_DETECTED,
    STATE_SCHEDULED,
    DoseStateMachine,
)
from backend.storage import StorageManager


def make_sm(tmp_path):
    storage = StorageManager(data_dir=tmp_path)
    events = EventManager(storage=storage)
    ref = {}
    hw = HardwareAdapter(settings_getter=lambda: ref["sm"].get_settings() if "sm" in ref else storage.load_settings())
    sm = DoseStateMachine(storage=storage, events=events, hardware=hw)
    ref["sm"] = sm
    return sm


def test_normal_dose_workflow(tmp_path):
    sm = make_sm(tmp_path)

    async def run():
        res = await sm.trigger_dose(slot=1)
        assert res["ok"] is True
        assert sm.slot_states[1]["state"] == STATE_DISPENSED
        assert sm.hardware.virtual_servos[1] == 90
        # Other compartments must NOT actuate
        assert sm.hardware.virtual_servos[2] == 0
        assert sm.hardware.virtual_servos[3] == 0
        assert sm.hardware.virtual_servos[4] == 0

        ir = await sm.detect_ir_passage(slot=1)
        assert ir["ok"] is True
        assert sm.slot_states[1]["state"] == STATE_PASSAGE_DETECTED
        assert sm.hardware.virtual_servos[1] == 0

        ack = await sm.acknowledge(slot=1)
        assert ack["ok"] is True
        assert sm.slot_states[1]["state"] == STATE_ACKNOWLEDGED
        assert ack["status"] == "Acknowledged – Ingestion Unverified"

    asyncio.run(run())


def test_missed_dose_timeout(tmp_path):
    sm = make_sm(tmp_path)

    async def run():
        await sm.update_settings({"reminder_timeout_sec": 5})
        await sm.trigger_dose(slot=2)
        await sm.detect_ir_passage(slot=2)
        # Force deadline into the past
        future_ts = datetime.now().timestamp() + 10
        changed = await sm.process_timeouts(now_ts=future_ts)
        assert changed is True
        assert sm.slot_states[2]["state"] == STATE_MISSED_DOSE
        assert any(a["type"] == "MISSED_DOSE" and a["slot"] == 2 for a in sm.unresolved_alerts())

    asyncio.run(run())


def test_dispenser_jam_and_timeout_fault(tmp_path):
    sm = make_sm(tmp_path)

    async def run():
        await sm.trigger_dose(slot=3)
        jam = await sm.trigger_dispense_fault(slot=3, reason="Jam test")
        assert jam["ok"] is True
        assert sm.slot_states[3]["state"] == STATE_DISPENSE_FAULT
        assert sm.slot_states[3]["retry_blocked"] is True
        assert sm.hardware.virtual_servos[3] == 0
        assert sm.hardware.lcd_line1 == "DISPENSE FAULT"
        # Scheduled retry must be blocked while faulted
        blocked = await sm.trigger_dose(slot=3, source="SCHEDULE")
        assert blocked["ok"] is False

    asyncio.run(run())


def test_emergency_sos_independent_and_manual_resolve(tmp_path):
    sm = make_sm(tmp_path)

    async def run():
        await sm.trigger_dose(slot=1)
        sos = await sm.trigger_emergency(source="TEST_SOS")
        assert sos["ok"] is True
        assert sm.emergency_active is True
        assert sm.overall_system_status() == STATE_EMERGENCY_ACTIVE
        assert sm.hardware.buzzer_pattern == "SOS"
        assert sm.hardware.lcd_line1 == "EMERGENCY ALERT"

        # Processing timeouts must NOT clear emergency
        await sm.process_timeouts(now_ts=datetime.now().timestamp() + 999)
        assert sm.emergency_active is True

        # Explicit caregiver resolution clears emergency
        res = await sm.resolve_alert(alert_type="EMERGENCY_SOS")
        assert res["ok"] is True
        assert sm.emergency_active is False
        assert sm.hardware.buzzer_pattern == "OFF"

    asyncio.run(run())


def test_duplicate_dispense_guard_and_slot_isolation(tmp_path):
    sm = make_sm(tmp_path)

    async def run():
        r1 = await sm.trigger_dose(slot=4)
        assert r1["ok"] is True
        r_dup = await sm.trigger_dose(slot=4)
        assert r_dup["ok"] is False
        assert sm.slot_states[1]["state"] == STATE_SCHEDULED
        assert sm.slot_states[2]["state"] == STATE_SCHEDULED
        assert sm.slot_states[3]["state"] == STATE_SCHEDULED

    asyncio.run(run())


def test_hardware_mode_never_actuates_virtual_servos(tmp_path):
    sm = make_sm(tmp_path)

    async def run():
        await sm.update_settings({"operating_mode": "HARDWARE", "esp32_base_url": "http://127.0.0.1:9"})
        res = await sm.hardware.actuate_servo(1, open_gate=True)
        assert res["ok"] is False
        assert res["mode"] == "HARDWARE"
        # Virtual servo MUST remain at 0 in HARDWARE mode
        assert sm.hardware.virtual_servos[1] == 0

    asyncio.run(run())
