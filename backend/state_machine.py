"""MediSense AI 2.0 — 8-State Dispensing State Machine integrated with VirtualClock, AlertManager & Diagnostics."""

from __future__ import annotations

import asyncio
import uuid
from datetime import datetime, timedelta
from typing import Any, Dict, List, Optional

from backend.alert_manager import (
    PRIORITY_CRITICAL,
    PRIORITY_HIGH,
    PRIORITY_INFORMATION,
    PRIORITY_MEDIUM,
    AlertManager,
)
from backend.diagnostics import DiagnosticsEngine
from backend.event_manager import LOW_STOCK, EventManager
from config import CAPACITY
from backend.meal_scheduler import compile_plan, load_plan, outcome
from backend.hardware_adapter import HardwareAdapter
from backend.storage import StorageManager
from backend.virtual_clock import VirtualClock

# All 8 required states (preserved)
STATE_SCHEDULED = "SCHEDULED"
STATE_REMINDER_ACTIVE = "REMINDER_ACTIVE"
STATE_DISPENSED = "DISPENSED"
STATE_PASSAGE_DETECTED = "PASSAGE_DETECTED"
STATE_ACKNOWLEDGED = "ACKNOWLEDGED"
STATE_MISSED_DOSE = "MISSED_DOSE"
STATE_DISPENSE_FAULT = "DISPENSE_FAULT"
STATE_EMERGENCY_ACTIVE = "EMERGENCY_ACTIVE"

ACTIVE_IN_FLIGHT_STATES = {STATE_REMINDER_ACTIVE, STATE_DISPENSED, STATE_PASSAGE_DETECTED}


class DoseStateMachine:
    """Async-safe 8-state medication dispensing state machine enforcing clinical safety & digital-twin faults."""

    def __init__(
        self,
        storage: StorageManager,
        events: EventManager,
        hardware: HardwareAdapter,
        clock: Optional[VirtualClock] = None,
        alert_manager: Optional[AlertManager] = None,
        diagnostics: Optional[DiagnosticsEngine] = None,
    ) -> None:
        self.storage = storage
        self.clock = clock or events.clock or VirtualClock()
        self.events = events
        self.events.clock = self.clock
        self.hardware = hardware
        self.alerts = alert_manager or AlertManager(storage=storage, clock=self.clock)
        self.diagnostics = diagnostics or DiagnosticsEngine(clock=self.clock)
        self._lock = asyncio.Lock()

        self.reload_plan()
        self.settings: Dict[str, Any] = self.storage.load_settings()

        # Per-slot live tracking (independent for slots 1..4)
        self.slot_states: Dict[int, Dict[str, Any]] = {
            slot: self._fresh_slot_state(slot) for slot in (1, 2, 3, 4)
        }
        # Prevents duplicate auto-trigger for the same scheduled date+HH:MM
        self.occurrences: set[tuple[int, str]] = set()

        # Independent Emergency SOS flag (never auto-cleared)
        self.emergency_active: bool = False
        self.emergency_started_at: Optional[str] = None
        self.emergency_episode_id: Optional[str] = None

        # Rehydrate unresolved emergency if server restarted while SOS was active
        self.recover_persisted_state()

    def reload_plan(self):
        self.plan = load_plan(self.storage)
        self.events.plan_revision = self.plan.revision
        self.base_schedules = self.storage.load_schedules()
        self.schedules, self.steps = compile_plan(self.plan, self.base_schedules)

    def save_plan(self, plan):
        schedules, steps = compile_plan(plan, self.base_schedules)
        plan.revision += 1
        self.storage._atomic_write(self.storage.data_dir / "plan.json", plan.model_dump())
        self.plan, self.schedules, self.steps = plan, schedules, steps
        self.events.plan_revision = plan.revision
        for slot in self.slot_states:
            self.sync_stock_alert(slot)
        self.events.log_event("PLAN_UPDATED", "Saved", "Caregiver updated the meal schedule.")

    def dependency_problem(self, step, key):
        dep = step["dependency"]
        if not dep:
            return None
        events = self.events.all_events()
        day = key[:10]
        earlier = outcome(events, day, *dep)
        recorded = any(e.get("schedule_key") == day + "_" + dep[1] and
                       e.get("slot") == dep[0] and e.get("plan_revision") == self.plan.revision
                       for e in events)
        if not recorded or not earlier or earlier["event_type"] != STATE_ACKNOWLEDGED:
            return f"Slot {dep[0]} at {dep[1]} lacks acknowledgement under this plan. Caregiver review required."
        return None

    def recover_persisted_state(self) -> None:
        """Recover scheduled occurrences and unresolved interlocks without actuating a gate."""
        self.slot_states = {slot: self._fresh_slot_state(slot) for slot in range(1, 5)}
        self.occurrences.clear()
        self.emergency_active = False
        self.emergency_episode_id = self.emergency_started_at = None
        for event in self.events.all_events():
            if event.get("schedule_key") and event.get("slot") in self.slot_states:
                self.occurrences.add((event["slot"], event["schedule_key"]))
        for slot in self.slot_states:
            self.sync_stock_alert(slot)
        for a in self.alerts.get_alerts(include_resolved=False):
            if a["type"] == "EMERGENCY_SOS":
                self.emergency_active = True
                self.emergency_started_at = a["created_at"]
                self.emergency_episode_id = next((
                    e.get("episode_id") for e in self.events.get_events(limit=0)
                    if e["event_type"] == STATE_EMERGENCY_ACTIVE
                ), None)
            elif (a["type"] == STATE_DISPENSE_FAULT and a.get("slot") in self.slot_states
                  and not a.get("description", "").startswith("[SIMULATED DIAGNOSTIC FAULT]")):
                self.slot_states[a["slot"]].update(
                    state=STATE_DISPENSE_FAULT, status_label="Fault – review required", retry_blocked=True
                )

    async def refresh_outputs(self) -> None:
        if self.emergency_active:
            await self._safe_set_lcd("EMERGENCY ALERT", "HELP REQUESTED")
            await self._safe_set_buzzer("SOS")
            self.hardware.set_leds(green=False, red=True, blue_blink=False, red_blink=True)
        elif self.overall_system_status() == STATE_DISPENSE_FAULT:
            await self._safe_set_lcd("DISPENSE FAULT", "Review alerts")
            self.hardware.set_leds(green=False, red=True, blue_blink=False, red_blink=True)
        else:
            await self.refresh_idle_lcd()

    def _fresh_slot_state(self, slot: int) -> Dict[str, Any]:
        return {
            "slot": slot,
            "state": STATE_SCHEDULED,
            "status_label": "Scheduled",
            "servo_open": False,
            "ir_detected": False,
            "acknowledged": False,
            "state_changed_at": self.clock.now().isoformat(timespec="seconds"),
            "deadline_ts": None,
            "passage_detected_at": None,
            "episode_id": None,
            "last_event_message": "Waiting for scheduled dose",
            "retry_blocked": False,
        }

    def get_schedule(self, slot: int) -> Optional[Dict[str, Any]]:
        for sched in self.schedules:
            if sched["slot"] == slot:
                return sched
        return None

    def get_settings(self) -> Dict[str, Any]:
        return dict(self.settings)

    def _find_next_schedule(self) -> Optional[Dict[str, Any]]:
        target = self.clock.find_next_schedule_target(self.schedules, self.occurrences)
        return target[0] if target else None

    def _idle_lcd_lines(self) -> tuple[str, str]:
        if self.diagnostics.has_fault("LCD_UNAVAILABLE"):
            return ("LCD BUS FAULT", "SIM UNAVAILABLE")
        if self.emergency_active:
            return ("EMERGENCY ALERT", "HELP REQUESTED")
        next_sched = self._find_next_schedule()
        if next_sched:
            return ("MEDISENSE AI", f"Next Dose {next_sched['time']}")
        return ("MEDISENSE AI", "System Ready")

    async def _safe_set_lcd(self, line1: str, line2: str) -> None:
        if self.diagnostics.has_fault("LCD_UNAVAILABLE"):
            await self.hardware.set_lcd("LCD BUS FAULT", "SIM UNAVAILABLE")
            return
        res = await self.hardware.set_lcd(line1, line2)
        self._set_disconnection_alert(res)

    async def _safe_set_buzzer(self, pattern: str) -> None:
        if self.diagnostics.has_fault("BUZZER_FAILURE") or not self.settings.get("audio_notifications", True):
            await self.hardware.set_buzzer("OFF")
            return
        res = await self.hardware.set_buzzer(pattern)
        self._set_disconnection_alert(res)

    def _set_disconnection_alert(self, hw_result: Dict[str, Any]) -> None:
        if hw_result.get("ok"):
            return
        err = hw_result.get("error", "Controller unreachable")
        self.alerts.create_alert(
            alert_type="DEVICE_DISCONNECTED",
            priority=PRIORITY_HIGH,
            title="Controller Disconnected",
            description=f"Could not reach controller ({err}).",
        )
        self.events.log_event(
            event_type="DEVICE_DISCONNECTED",
            status="Disconnected",
            message=f"Hardware command failed: {err}",
            mode=self.hardware.mode,
        )

    async def refresh_idle_lcd(self) -> None:
        any_active = any(s["state"] in ACTIVE_IN_FLIGHT_STATES for s in self.slot_states.values())
        if not any_active and not self.emergency_active:
            l1, l2 = self._idle_lcd_lines()
            await self._safe_set_lcd(l1, l2)

    async def update_schedules(self, items: List[Dict[str, Any]], strict=False) -> List[Dict[str, Any]]:
        async with self._lock:
            merged_by_slot = {s["slot"]: dict(s) for s in self.base_schedules}
            for item in items:
                slot = int(item["slot"])
                if slot not in (1, 2, 3, 4):
                    raise ValueError(f"Invalid compartment slot: {slot}")
                previous = merged_by_slot[slot]
                times = item.get("times")
                primary = item.get("time")
                if times is None:
                    if not primary:
                        raise ValueError("Provide at least one daily time.")
                    times = [primary, *previous["times"][1:]]
                elif primary and times == previous["times"] and primary != previous["time"]:
                    # Legacy editors change only the first time on a round-tripped record.
                    times = [primary, *times[1:]]
                if not times:
                    raise ValueError("Provide at least one daily time.")
                quantities = item.get("quantities")
                uniform = item.get("tablets_per_dose")
                if quantities == previous["quantities"] and primary and primary != previous["time"] and times == [primary, *previous["times"][1:]]:
                    quantities = {t: previous["quantities"][old] for t, old in zip(times, previous["times"])}
                if quantities is None:
                    quantities = {t: uniform or previous["quantities"].get(t, previous["tablets_per_dose"])
                                  for t in times}
                elif quantities == previous["quantities"] and uniform and uniform != previous["tablets_per_dose"]:
                    quantities = dict.fromkeys(times, uniform)
                merged_by_slot[slot] = {
                    "patient_id": self.storage.patient_id, "slot": slot, "medicine": item["medicine"].strip(),
                    "time": min(times), "times": sorted(times),
                    "tablets_per_dose": quantities.get(min(times), 1), "quantities": quantities,
                    "enabled": bool(item.get("enabled", True)),
                }
            ordered = [merged_by_slot[s] for s in (1, 2, 3, 4)]
            self.storage.validate_schedules(ordered)
            if strict:
                times = [t for row in ordered if row["enabled"] for t in row["times"]]
                if len(times) != len(set(times)):
                    raise ValueError("Conflicting fixed times across enabled compartments.")
            effective, steps = compile_plan(self.plan, ordered)
            for current, replacement in zip(self.schedules, effective):
                if current != replacement and self.slot_states[current["slot"]]["state"] in ACTIVE_IN_FLIGHT_STATES:
                    raise ValueError(f"Slot {current['slot']} has a dose in progress. Finish it before editing.")
            if ordered == self.base_schedules:
                return list(self.base_schedules)
            self.base_schedules = self.storage.save_schedules(ordered)
            self.schedules, self.steps = effective, steps
            for number in self.slot_states:
                self.sync_stock_alert(number)
            self.events.log_event(
                event_type="SCHEDULE_UPDATED",
                status="Saved",
                message="Updated medication schedule configuration.",
                mode=self.hardware.mode,
            )
            await self.refresh_idle_lcd()
            return list(self.base_schedules)

    async def update_settings(self, updates: Dict[str, Any]) -> Dict[str, Any]:
        async with self._lock:
            prev_mode = self.settings.get("operating_mode", "SIMULATION")
            self.settings = self.storage.save_settings(updates)
            new_mode = self.settings.get("operating_mode", "SIMULATION")

            if prev_mode != new_mode:
                self.events.log_event(
                    event_type="MODE_CHANGED",
                    status=new_mode,
                    message=f"Switched operating mode from {prev_mode} to {new_mode}.",
                    mode=new_mode,
                )
            if not self.settings.get("buzzer_enabled", True) or not self.settings.get("audio_notifications", True):
                await self.hardware.set_buzzer("OFF")
            if not self.settings.get("led_enabled", True) or not self.settings.get("visual_notifications", True):
                self.hardware.set_leds(green=False, red=False, blue_blink=False, red_blink=False)
            elif not self.emergency_active:
                self.hardware.set_leds(green=True, red=False, blue_blink=False, red_blink=False)

            return dict(self.settings)

    def next_slot_time(self, slot):
        return self.clock.upcoming_timeline([self.get_schedule(slot)], self.occurrences)[0]

    def supply_plan(self, upcoming, today):
        """Simulate each unused occurrence until the first dose that cannot be filled."""
        slot = upcoming["slot"]
        sched = self.get_schedule(slot)
        times, amounts = sched["times"], sched["quantities"]
        threshold = self.settings["stock_thresholds"].get(str(slot), LOW_STOCK)
        remaining = count = self.events.stock[slot - 1]
        target = datetime.fromisoformat(upcoming["target_iso"])
        index = times.index(upcoming["time"])
        dose = amounts[times[index]]
        low = count <= threshold or count < dose
        reminder = today if low else None
        covered = 0
        while remaining >= amounts[times[index]]:
            remaining -= amounts[times[index]]
            covered += 1
            supplied_on = target.date().isoformat()
            while True:
                index = (index + 1) % len(times)
                if index == 0:
                    target += timedelta(days=1)
                hour, minute = map(int, times[index].split(":"))
                target = target.replace(hour=hour, minute=minute)
                if (slot, target.strftime("%Y-%m-%d_%H:%M")) not in self.occurrences:
                    break
            if reminder is None and (remaining <= threshold or remaining < amounts[times[index]]):
                reminder = supplied_on
        inventory = {"patient_id": self.storage.patient_id, "remaining": count, "capacity": CAPACITY, "threshold": threshold,
                     "doses_left": covered, "insufficient": count < dose, "low": low,
                     "next_quantity": dose, "next_time": upcoming["time"]}
        forecast = {"days_supply": round(covered / len(times), 2), "reminder_date": reminder,
                    "refill_before": target.isoformat(timespec="minutes")}
        if not upcoming["enabled"]:
            forecast = dict.fromkeys(forecast)
        return inventory, forecast

    def inventory(self, slot: int) -> Dict[str, Any]:
        return self.supply_plan(self.next_slot_time(slot), self.clock.now().date().isoformat())[0]

    async def set_threshold(self, slot: int, threshold: int, expected: int):
        async with self._lock:
            current = self.inventory(slot)["threshold"]
            if current != expected:
                raise ValueError("The threshold changed on another screen. Reopen the form.")
            if threshold != current:
                thresholds = {**self.settings.get("stock_thresholds", {}), str(slot): threshold}
                self.settings = self.storage.save_settings({"stock_thresholds": thresholds})
                self.sync_stock_alert(slot)
            return self.inventory(slot)

    def sync_stock_alert(self, slot: int) -> None:
        remaining = self.events.stock[slot - 1]
        active = next((a for a in self.alerts.get_alerts(alert_type="LOW_STOCK")
                       if a.get("slot") == slot), None)
        stock = self.inventory(slot)
        if not stock["low"]:
            if active:
                self.alerts.resolve_matching(alert_type="LOW_STOCK", slot=slot,
                                             notes="Stock exceeds the low-stock threshold.", replenished=True)
            return
        medicine = self.get_schedule(slot)["medicine"]
        insufficient = stock["insufficient"]
        title = f"Slot {slot} · " + ("Empty compartment" if not remaining else
                                   "Insufficient stock" if insufficient else "Low stock")
        description = (f"{medicine} · {remaining} tablet{'s' if remaining != 1 else ''} left. "
                       + ("Refill soon." if not insufficient else f"Refill before dispensing a full dose of {stock['next_quantity']} at {stock['next_time']}."))
        if not active or active["description"] != description:
            self.alerts.create_alert("LOW_STOCK", PRIORITY_HIGH if insufficient else PRIORITY_MEDIUM,
                                     title, description, slot, medicine)

    async def refill(self, slot: int, quantity: int, expected: int, medicine: str):
        async with self._lock:
            count = self.events.stock[slot - 1]
            if expected != count or self.get_schedule(slot)["medicine"] != medicine:
                raise ValueError("Stock or medicine changed. Reopen the refill form.")
            if self.slot_states[slot]["state"] in ACTIVE_IN_FLIGHT_STATES:
                raise ValueError("Finish the active dose before refilling.")
            if not 1 <= quantity <= CAPACITY - count:
                raise ValueError(f"Refill exceeds the capacity of {CAPACITY} tablets.")
            self.events.log_event("STOCK_REFILLED", "Refilled",
                                  f"Slot {slot} · Added {quantity} tablets of {medicine}. {count+quantity} remaining.",
                                  medicine=medicine, slot=slot, stock_delta=quantity)
            self.sync_stock_alert(slot)
            return {"ok": True, "slot": slot, "inventory": self.inventory(slot)}

    async def trigger_dose(
        self,
        slot: int,
        source: str = "DEMO",
        schedule_key: Optional[str] = None,
        timestamp: Optional[datetime] = None,
    ) -> Dict[str, Any]:
        """Transitions slot: SCHEDULED -> REMINDER_ACTIVE -> DISPENSED (with fault & duplicate guards)."""
        async with self._lock:
            if slot not in (1, 2, 3, 4):
                return {"ok": False, "error": f"Invalid slot {slot}. Must be 1 to 4."}

            sched = self.get_schedule(slot)
            if not sched:
                return {"ok": False, "error": f"No schedule found for slot {slot}."}

            dose_time = schedule_key[-5:] if schedule_key else self.next_slot_time(slot)["time"]
            if dose_time not in sched["quantities"]:
                return {"ok": False, "error": "Schedule changed. Check the current dose times."}
            quantity = sched["quantities"][dose_time]
            if schedule_key and (slot, schedule_key) in self.occurrences:
                return {"ok": False, "error": f"Duplicate dispense blocked for slot {slot} ({schedule_key}).",
                        "slot": slot, "state": self.slot_states[slot]["state"]}
            step = self.steps.get((slot, dose_time))
            if step and not schedule_key:
                return {"ok": False, "error": "Use the virtual clock for sequence steps to preserve prescribed timing."}
            problem = self.dependency_problem(step, schedule_key) if step else None
            if problem:
                self.events.log_event("SEQUENCE_REVIEW", "Review required", problem, slot=slot,
                                      medicine=sched["medicine"], timestamp=timestamp, schedule_key=schedule_key)
                self.occurrences.add((slot, schedule_key))
                self.alerts.create_alert("SEQUENCE_REVIEW", PRIORITY_HIGH, "Sequence needs review",
                                         problem, slot, sched["medicine"], timestamp)
                return {"ok": False, "changed": True, "error": problem}
            if self.events.stock[slot - 1] < quantity:
                if schedule_key and (slot, schedule_key) not in self.occurrences:
                    self.events.log_event("STOCK_EMPTY", "Blocked", f"Slot {slot} needs {quantity} tablets. No dose dispensed.",
                                          slot=slot, medicine=sched["medicine"], schedule_key=schedule_key,
                                          timestamp=timestamp)
                    self.occurrences.add((slot, schedule_key))
                return {"ok": False, "changed": bool(schedule_key), "error": f"Refill slot {slot} first. A full dose requires {quantity} tablets."}

            # Diagnostics guard: virtual controller offline blocks actuation
            if self.diagnostics.has_fault("CONTROLLER_OFFLINE"):
                if schedule_key:
                    self.events.log_event("BLOCKED", "Blocked", "Controller offline", slot=slot,
                                          medicine=sched["medicine"], schedule_key=schedule_key, timestamp=timestamp)
                    self.occurrences.add((slot, schedule_key))
                self.alerts.create_alert(
                    alert_type="SYSTEM_ERROR",
                    priority=PRIORITY_CRITICAL,
                    title="Virtual Controller Offline (Simulated)",
                    description=f"Blocked dispense for Slot {slot} ({sched['medicine']}) while controller is offline.",
                    slot=slot,
                    medicine=sched["medicine"],
                )
                return {
                    "ok": False,
                    "changed": True,
                    "error": "Virtual ESP32 controller is OFFLINE (simulated fault). Clear fault in Diagnostics first.",
                    "slot": slot,
                }

            slot_st = self.slot_states[slot]

            # Duplicate command protection
            if slot_st["state"] in ACTIVE_IN_FLIGHT_STATES:
                if schedule_key:
                    self.events.log_event("BLOCKED", "Blocked", f"Slot {slot} unavailable at {schedule_key[-5:]}. No additional dose dispensed.",
                                          slot=slot, medicine=sched["medicine"], schedule_key=schedule_key,
                                          timestamp=timestamp)
                    self.occurrences.add((slot, schedule_key))
                return {
                    "ok": False, "changed": bool(schedule_key),
                    "error": f"Slot {slot} already has an active dose ({slot_st['state']}). Resolve or complete it first.",
                    "slot": slot,
                    "state": slot_st["state"],
                }

            if slot_st["state"] == STATE_DISPENSE_FAULT and slot_st.get("retry_blocked"):
                if schedule_key:
                    self.events.log_event("BLOCKED", "Blocked", f"Slot {slot} unavailable at {schedule_key[-5:]}. No additional dose dispensed.",
                                          slot=slot, medicine=sched["medicine"], schedule_key=schedule_key,
                                          timestamp=timestamp)
                    self.occurrences.add((slot, schedule_key))
                return {
                    "ok": False, "changed": bool(schedule_key),
                    "error": f"Slot {slot} is halted. Resolve its fault in the alert centre before retrying.",
                    "slot": slot,
                    "state": slot_st["state"],
                }

            if schedule_key:
                self.occurrences.add((slot, schedule_key))

            medicine = sched["medicine"]
            now = timestamp or self.clock.now()
            mode = self.hardware.mode
            episode_id = f"ep-{slot}-{uuid.uuid4().hex[:8]}"

            # Diagnostics guard: IR stuck active prevents reliable dispensing verification
            if self.diagnostics.has_fault("IR_STUCK_ACTIVE", slot):
                slot_st["state"] = STATE_DISPENSE_FAULT
                slot_st["status_label"] = "Dispense Fault – IR Stuck Active"
                slot_st["servo_open"] = False
                slot_st["retry_blocked"] = True
                slot_st["episode_id"] = episode_id
                slot_st["state_changed_at"] = now.isoformat(timespec="seconds")
                self.alerts.create_alert(
                    alert_type="DISPENSE_FAULT",
                    priority=PRIORITY_HIGH,
                    title=f"IR Sensor Stuck Active – Slot {slot}",
                    description=f"[SIMULATED FAULT] Blocked dispensing {medicine} because IR Sensor {slot} reads permanently active.",
                    slot=slot,
                    medicine=medicine,
                    timestamp=now,
                )
                self.events.log_event(
                    event_type=STATE_DISPENSE_FAULT,
                    status="Dispense Fault (IR Stuck Active)",
                    message=f"[SIMULATED FAULT] IR Sensor {slot} stuck active; dispensing prevented for {medicine}.",
                    medicine=medicine,
                    slot=slot,
                    mode=mode,
                    timestamp=now,
                    episode_id=episode_id, schedule_key=schedule_key,
                )
                return {"ok": False, "changed": True, "error": f"Slot {slot} IR sensor is stuck active (simulated fault).", "slot": slot, "state": STATE_DISPENSE_FAULT}

            # Diagnostics guard: Servo failure prevents gate opening
            if self.diagnostics.has_fault("SERVO_FAILURE", slot):
                slot_st["state"] = STATE_DISPENSE_FAULT
                slot_st["status_label"] = "Dispense Fault – Servo Failure"
                slot_st["servo_open"] = False
                slot_st["retry_blocked"] = True
                slot_st["episode_id"] = episode_id
                slot_st["state_changed_at"] = now.isoformat(timespec="seconds")
                if not self.emergency_active:
                    await self._safe_set_lcd("DISPENSE FAULT", f"Servo {slot} Failed")
                    await self._safe_set_buzzer("FAULT")
                    self.hardware.set_leds(green=False, red=True, blue_blink=False, red_blink=True)
                self.alerts.create_alert(
                    alert_type="DISPENSE_FAULT",
                    priority=PRIORITY_CRITICAL,
                    title=f"Servo Failure – Slot {slot}",
                    description=f"[SIMULATED FAULT] Servo Gate {slot} failed to actuate for {medicine}. Repeat dispensing halted.",
                    slot=slot,
                    medicine=medicine,
                    timestamp=now,
                )
                self.events.log_event(
                    event_type=STATE_DISPENSE_FAULT,
                    status="Dispense Fault (Servo Failure)",
                    message=f"[SIMULATED FAULT] Servo {slot} actuation failure for {medicine}.",
                    medicine=medicine,
                    slot=slot,
                    mode=mode,
                    timestamp=now,
                    episode_id=episode_id, schedule_key=schedule_key,
                )
                return {"ok": False, "changed": True, "error": f"Servo Gate {slot} failed to actuate (simulated fault).", "slot": slot, "state": STATE_DISPENSE_FAULT}

            slot_st["dose_time"] = dose_time
            slot_st["dose_quantity"] = quantity
            # Step 1: REMINDER_ACTIVE
            slot_st["state"] = STATE_REMINDER_ACTIVE
            slot_st["status_label"] = "Reminder Active"
            slot_st["servo_open"] = False
            slot_st["ir_detected"] = False
            slot_st["acknowledged"] = False
            slot_st["retry_blocked"] = False
            slot_st["episode_id"] = episode_id
            slot_st["passage_detected_at"] = None
            slot_st["state_changed_at"] = now.isoformat(timespec="seconds")
            slot_st["last_event_message"] = f"Reminder active for {medicine} ({source})"

            if not self.emergency_active:
                await self._safe_set_lcd("Medicine Reminder", f"S{slot}:{medicine[:13]}")
                await self._safe_set_buzzer("REMINDER")
                self.hardware.set_leds(green=False, red=False, blue_blink=True, red_blink=False)

            self.events.log_event(
                event_type=STATE_REMINDER_ACTIVE,
                status="Reminder Active",
                message=f"Audio-visual reminder triggered for {medicine} (Slot {slot}) via {source}.",
                medicine=medicine,
                slot=slot,
                mode=mode,
                timestamp=now,
                episode_id=episode_id, schedule_key=schedule_key,
            )

            # Step 2: DISPENSED (open ONLY the assigned servo gate)
            hw_res = await self.hardware.actuate_servo(slot, open_gate=True)
            self._set_disconnection_alert(hw_res)
            await self.hardware.set_ir_detected(slot, False)

            disp_timeout = int(self.settings.get("dispensing_timeout_sec", 8))
            slot_st["state"] = STATE_DISPENSED
            slot_st["status_label"] = "Dispensed – Awaiting IR Passage"
            slot_st["servo_open"] = True
            slot_st["state_changed_at"] = now.isoformat(timespec="seconds")
            slot_st["deadline_ts"] = now.timestamp() + disp_timeout
            slot_st["last_event_message"] = f"Slot {slot} gate opened for {medicine}; awaiting IR passage ({disp_timeout}s)."

            if not self.emergency_active:
                await self._safe_set_lcd("Dispensing Med..", f"S{slot} x{quantity} {medicine[:8]}")

            self.events.log_event(
                event_type=STATE_DISPENSED,
                status="Dispensed (Passage Unverified)",
                message=f"Servo gate for Slot {slot} opened for {medicine} × {quantity}. Waiting for IR passage detection.",
                medicine=medicine,
                slot=slot,
                mode=mode,
                timestamp=now,
                episode_id=episode_id,
            )

            return {
                "ok": True,
                "slot": slot,
                "state": slot_st["state"],
                "medicine": medicine,
                "mode": mode,
                "tablets_per_dose": quantity,
                "episode_id": episode_id,
            }

    async def detect_ir_passage(
        self,
        slot: Optional[int] = None,
        source: str = "SIMULATED_IR",
        timestamp: Optional[datetime] = None,
    ) -> Dict[str, Any]:
        """Transitions slot: DISPENSED -> PASSAGE_DETECTED."""
        async with self._lock:
            target = self._resolve_slot_by_state(slot, {STATE_DISPENSED})
            if target is None:
                return {"ok": False, "error": "No compartment is currently awaiting IR passage detection."}

            # Diagnostics guard: simulated IR stuck inactive or servo jam blocks passage
            fault_label = next((fault for fault in ("IR_STUCK_INACTIVE", "SERVO_JAM", "IR_PASSAGE_TIMEOUT")
                                if self.diagnostics.has_fault(fault, target)), None)
            if fault_label:
                return {
                    "ok": False,
                    "error": f"Passage blocked by active simulated fault ({fault_label}) on Slot {target}.",
                    "slot": target,
                }

            slot_st = self.slot_states[target]
            sched = self.get_schedule(target)
            medicine = sched["medicine"] if sched else f"Slot {target}"
            now = timestamp or self.clock.now()

            self.events.log_event(
                event_type=STATE_PASSAGE_DETECTED,
                stock_delta=-slot_st["dose_quantity"],
                status="Passage Detected (Ack Pending)",
                message=f"IR sensor detected medicine passage for {medicine} × {slot_st['dose_quantity']} (Slot {target}) [{source}]. Ingestion NOT verified.",
                medicine=medicine,
                slot=target,
                mode=self.hardware.mode,
                timestamp=now,
                episode_id=slot_st.get("episode_id"),
            )

            self._set_disconnection_alert(await self.hardware.actuate_servo(target, open_gate=False))
            await self.hardware.set_ir_detected(target, True)

            rem_timeout = int(self.settings.get("reminder_timeout_sec", 15))
            slot_st["state"] = STATE_PASSAGE_DETECTED
            slot_st["status_label"] = "Passage Detected – Awaiting ACK"
            slot_st["servo_open"] = False
            slot_st["ir_detected"] = True
            slot_st["passage_detected_at"] = now.isoformat(timespec="seconds")
            slot_st["state_changed_at"] = now.isoformat(timespec="seconds")
            slot_st["deadline_ts"] = now.timestamp() + rem_timeout
            slot_st["last_event_message"] = (
                f"IR passage detected for {medicine}. Waiting for patient ACK ({rem_timeout}s)."
            )

            if not self.emergency_active:
                await self._safe_set_lcd("Passage Detected", f"Press ACK S{target}")

            self.sync_stock_alert(target)
            return {"ok": True, "slot": target, "state": slot_st["state"], "medicine": medicine}

    async def trigger_dispense_fault(
        self,
        slot: Optional[int] = None,
        reason: str = "IR sensor did not detect medicine passage before dispensing timeout.",
        timestamp: Optional[datetime] = None,
    ) -> Dict[str, Any]:
        """Transitions slot: DISPENSED -> DISPENSE_FAULT (closes gate & stops repeated attempts)."""
        async with self._lock:
            target = self._resolve_slot_by_state(slot, {STATE_DISPENSED})
            if target is None:
                return {"ok": False, "error": "No compartment is currently dispensing (nothing to fault)."}

            return await self._apply_dispense_fault_unlocked(target, reason, timestamp=timestamp)

    async def _apply_dispense_fault_unlocked(
        self,
        target: int,
        reason: str,
        timestamp: Optional[datetime] = None,
    ) -> Dict[str, Any]:
        slot_st = self.slot_states[target]
        sched = self.get_schedule(target)
        medicine = sched["medicine"] if sched else f"Slot {target}"
        now = timestamp or self.clock.now()

        self._set_disconnection_alert(await self.hardware.actuate_servo(target, open_gate=False))
        slot_st["state"] = STATE_DISPENSE_FAULT
        slot_st["status_label"] = "Dispense Fault – Check Jam"
        slot_st["servo_open"] = False
        slot_st["ir_detected"] = False
        slot_st["deadline_ts"] = None
        slot_st["retry_blocked"] = True
        slot_st["state_changed_at"] = now.isoformat(timespec="seconds")
        slot_st["last_event_message"] = f"DISPENSE FAULT on Slot {target} ({medicine}). Repeat dispensing stopped."

        if not self.emergency_active:
            await self._safe_set_lcd("DISPENSE FAULT", f"Check Slot {target} Jam")
            await self._safe_set_buzzer("FAULT")
            self.hardware.set_leds(green=False, red=True, blue_blink=False, red_blink=True)

        self.alerts.create_alert(
            alert_type="DISPENSE_FAULT",
            priority=PRIORITY_HIGH,
            title=f"Dispense Fault – Slot {target}",
            description=f"{medicine}: {reason} Repeated dispensing halted until caregiver resolves.",
            slot=target,
            medicine=medicine,
            timestamp=now,
        )

        self.events.log_event(
            event_type=STATE_DISPENSE_FAULT,
            status="Dispense Fault",
            message=f"Dispenser jam / missing IR passage on Slot {target} ({medicine}). {reason}",
            medicine=medicine,
            slot=target,
            mode=self.hardware.mode,
            timestamp=now,
            episode_id=slot_st.get("episode_id"),
        )

        return {"ok": True, "slot": target, "state": slot_st["state"], "medicine": medicine}

    async def acknowledge(
        self,
        slot: Optional[int] = None,
        source: str = "BUTTON_ACK",
        timestamp: Optional[datetime] = None,
    ) -> Dict[str, Any]:
        """Transitions slot: PASSAGE_DETECTED -> ACKNOWLEDGED (Ingestion Unverified)."""
        async with self._lock:
            target = self._resolve_slot_by_state(slot, {STATE_PASSAGE_DETECTED})
            if target is None:
                return {
                    "ok": False,
                    "error": "No dose with detected passage is waiting for acknowledgement.",
                }

            slot_st = self.slot_states[target]
            sched = self.get_schedule(target)
            medicine = sched["medicine"] if sched else f"Slot {target}"
            now = timestamp or self.clock.now()

            delay_sec = None
            if slot_st.get("passage_detected_at"):
                try:
                    p_dt = datetime.fromisoformat(slot_st["passage_detected_at"])
                    delay_sec = max(0, round((now - p_dt).total_seconds()))
                except ValueError:
                    delay_sec = None

            slot_st["state"] = STATE_ACKNOWLEDGED
            slot_st["status_label"] = "Acknowledged – Ingestion Unverified"
            slot_st["acknowledged"] = True
            slot_st["deadline_ts"] = None
            slot_st["state_changed_at"] = now.isoformat(timespec="seconds")
            slot_st["last_event_message"] = f"Patient acknowledged {medicine} via {source} (ingestion unverified)."

            if not self.emergency_active:
                await self._safe_set_buzzer("ACK")
                await self._safe_set_lcd("Dose Acknowledged", f"S{target} Unverified")
                self.hardware.set_leds(green=True, red=False, blue_blink=False, red_blink=False)

            delay_note = f" (ack delay: {delay_sec}s)" if delay_sec is not None else ""
            self.events.log_event(
                event_type=STATE_ACKNOWLEDGED,
                status="Acknowledged – Ingestion Unverified",
                message=f"Patient pressed ACK for {medicine} (Slot {target}) via {source}{delay_note}. Ingestion is NOT confirmed.",
                medicine=medicine,
                slot=target,
                mode=self.hardware.mode,
                timestamp=now,
                episode_id=slot_st.get("episode_id"),
            )

            return {
                "ok": True,
                "slot": target,
                "state": slot_st["state"],
                "status": "Acknowledged – Ingestion Unverified",
                "medicine": medicine,
                "ack_delay_sec": delay_sec,
            }

    async def _mark_missed_dose(self, slot: int, timestamp: Optional[datetime] = None) -> None:
        slot_st = self.slot_states[slot]
        sched = self.get_schedule(slot)
        medicine = sched["medicine"] if sched else f"Slot {slot}"
        now = timestamp or self.clock.now()

        slot_st["state"] = STATE_MISSED_DOSE
        slot_st["status_label"] = "Missed Dose – Caregiver Notified"
        slot_st["deadline_ts"] = None
        slot_st["state_changed_at"] = now.isoformat(timespec="seconds")
        slot_st["last_event_message"] = (
            f"Acknowledgement timeout expired for {medicine}. No replacement dose recommended automatically."
        )

        if not self.emergency_active:
            await self._safe_set_lcd("Missed Dose", f"S{slot}:{medicine[:13]}")
            await self._safe_set_buzzer("FAULT")
            self.hardware.set_leds(green=False, red=True, blue_blink=False, red_blink=False)

        self.alerts.create_alert(
            alert_type="MISSED_DOSE",
            priority=PRIORITY_MEDIUM,
            title=f"Missed Dose – Slot {slot} ({medicine})",
            description=(
                f"Patient did not acknowledge {medicine} within the timeout window. "
                "Do NOT automatically double-dose; caregiver review recommended."
            ),
            slot=slot,
            medicine=medicine,
            timestamp=now,
        )

        self.events.log_event(
            event_type=STATE_MISSED_DOSE,
            status="Missed Dose",
            message=f"Acknowledgement timeout expired for {medicine} (Slot {slot}). Caregiver alerted.",
            medicine=medicine,
            slot=slot,
            mode=self.hardware.mode,
            timestamp=now,
            episode_id=slot_st.get("episode_id"),
        )

    async def trigger_emergency(self, source: str = "SOS_BUTTON") -> Dict[str, Any]:
        """Independent high-priority emergency interrupt. NEVER auto-clears."""
        async with self._lock:
            if self.emergency_active:
                existing = self.alerts.get_alerts(alert_type="EMERGENCY_SOS")[0]
                return {"ok": True, "emergency_active": True, "started_at": self.emergency_started_at,
                        "alert_id": existing["id"]}
            now = self.clock.now()
            self.emergency_active = True
            self.emergency_started_at = now.isoformat(timespec="seconds")
            self.emergency_episode_id = f"sos-{uuid.uuid4().hex[:8]}"

            await self._safe_set_lcd("EMERGENCY ALERT", "HELP REQUESTED")
            await self._safe_set_buzzer("SOS")
            self.hardware.set_leds(green=False, red=True, blue_blink=False, red_blink=True)

            alert = self.alerts.create_alert(
                alert_type="EMERGENCY_SOS",
                priority=PRIORITY_CRITICAL,
                title="EMERGENCY SOS ACTIVATED",
                description=(
                    f"Patient triggered Emergency SOS ({source}) at {now.strftime('%H:%M:%S')}. "
                    "Local caregiver alert active — requires explicit manual resolution."
                ),
                slot=None,
                medicine="Emergency",
                timestamp=now,
            )

            self.events.log_event(
                event_type=STATE_EMERGENCY_ACTIVE,
                status="Emergency Active",
                message=f"SOS Emergency activated via {source}. Waiting for explicit caregiver resolution.",
                medicine="Emergency",
                slot=None,
                mode=self.hardware.mode,
                timestamp=now,
                episode_id=self.emergency_episode_id,
            )

            return {
                "ok": True,
                "emergency_active": True,
                "started_at": self.emergency_started_at,
                "alert_id": alert["id"],
            }

    async def resolve_alert(
        self,
        alert_id: Optional[str] = None,
        alert_type: Optional[str] = None,
        slot: Optional[int] = None,
        notes: str = "",
    ) -> Dict[str, Any]:
        """Explicitly resolves emergency or other active alerts from caregiver dashboard."""
        async with self._lock:
            now = self.clock.now()
            resolved_list = self.alerts.resolve_matching(
                alert_id=alert_id,
                alert_type=alert_type,
                slot=slot,
                notes=notes,
                timestamp=now,
            )
            resolved_count = len(resolved_list)
            resolved_emergency = any(a["type"] == "EMERGENCY_SOS" for a in resolved_list)

            for a in resolved_list:
                if a["type"] == "DISPENSE_FAULT" and a.get("slot") in (1, 2, 3, 4):
                    s = int(a["slot"])
                    if self.slot_states[s]["state"] == STATE_DISPENSE_FAULT:
                        self.slot_states[s] = self._fresh_slot_state(s)
                    self.diagnostics.clear_fault("SERVO_JAM", s)
                    self.diagnostics.clear_fault("SERVO_FAILURE", s)
                    self.diagnostics.clear_fault("IR_PASSAGE_TIMEOUT", s)
                    self.diagnostics.clear_fault("IR_STUCK_ACTIVE", s)
                    self.diagnostics.clear_fault("IR_STUCK_INACTIVE", s)

            if resolved_emergency and self.emergency_active:
                self.emergency_active = False
                self.emergency_started_at = None
                await self.hardware.resolve_emergency_on_device()
                note_suffix = f" Notes: {notes}" if notes else ""
                self.events.log_event(
                    event_type="EMERGENCY_RESOLVED",
                    status="Resolved by Caregiver",
                    message=f"Emergency SOS alert explicitly resolved by caregiver.{note_suffix}",
                    medicine="Emergency",
                    mode=self.hardware.mode,
                    timestamp=now,
                    episode_id=self.emergency_episode_id,
                )
                self.emergency_episode_id = None
                resolved_count = max(resolved_count, 1)
            if not self.emergency_active and not any(
                s["state"] in ACTIVE_IN_FLIGHT_STATES for s in self.slot_states.values()
            ):
                self.hardware.set_leds(green=True, red=False, blue_blink=False, red_blink=False)
                await self._safe_set_buzzer("OFF")
                await self.refresh_outputs()
            elif resolved_emergency:
                await self._safe_set_buzzer("REMINDER")
                self.hardware.set_leds(green=False, red=False, blue_blink=True, red_blink=False)
                await self._safe_set_lcd("Active dose", "Check dispenser")

            return {
                "ok": True,
                "resolved_count": resolved_count,
                "emergency_active": self.emergency_active,
            }

    async def process_timeouts(self, now_ts: Optional[float] = None) -> bool:
        """Checks dispensing and acknowledgement deadlines using VirtualClock."""
        changed = False
        now_dt = datetime.fromtimestamp(now_ts) if now_ts is not None else self.clock.now()
        ts = now_ts if now_ts is not None else now_dt.timestamp()

        async with self._lock:
            for slot in sorted(self.slot_states, key=lambda k: self.slot_states[k]["deadline_ts"] or float("inf")):
                st = self.slot_states[slot]
                deadline = st.get("deadline_ts")
                if deadline is None or ts < deadline:
                    continue

                if st["state"] == STATE_DISPENSED:
                    await self._apply_dispense_fault_unlocked(
                        slot,
                        reason="No IR passage detected before dispensing timeout.",
                        timestamp=datetime.fromtimestamp(deadline),
                    )
                    changed = True
                elif st["state"] == STATE_PASSAGE_DETECTED:
                    await self._mark_missed_dose(slot, timestamp=datetime.fromtimestamp(deadline))
                    changed = True

        return changed

    async def inject_diagnostic_fault(self, fault_type: str, slot: Optional[int] = None) -> Dict[str, Any]:
        """Injects a simulated fault into DiagnosticsEngine, updates live twin state & logs event."""
        async with self._lock:
            key = self.diagnostics._key(fault_type, slot or 1)
            if key in self.diagnostics.active_faults:
                return {"ok": True, "fault": self.diagnostics.active_faults[key]}
            rec = self.diagnostics.inject_fault(fault_type=fault_type, slot=slot)
            rec["patient_id"] = self.storage.patient_id
            ft = rec["fault_type"]
            now = self.clock.now()

            self.events.log_event(
                event_type="DIAGNOSTIC_FAULT_INJECTED",
                status=f"Simulated Fault: {ft}",
                message=f"[SIMULATED FAULT] {rec['description']}" + (f" (Slot {rec['slot']})" if rec["slot"] else ""),
                medicine=f"Slot {rec['slot']}" if rec["slot"] else "Diagnostics",
                slot=rec["slot"],
                mode=self.hardware.mode,
                timestamp=now,
            )

            prio = PRIORITY_CRITICAL if ft in ("CONTROLLER_OFFLINE", "SERVO_FAILURE") else PRIORITY_HIGH
            self.alerts.create_alert(
                alert_type="SYSTEM_ERROR" if ft in ("CONTROLLER_OFFLINE", "LCD_UNAVAILABLE", "BUZZER_FAILURE", "WS_DISCONNECT") else "DISPENSE_FAULT",
                priority=prio,
                title=f"Simulated Fault: {ft.replace('_', ' ').title()}",
                description=f"[SIMULATED DIAGNOSTIC FAULT] {rec['description']}",
                slot=rec["slot"],
                medicine=f"Slot {rec['slot']}" if rec["slot"] else "System",
                timestamp=now,
            )

            # Immediate digital-twin effects
            if ft == "LCD_UNAVAILABLE":
                await self.hardware.set_lcd("LCD BUS FAULT", "SIM UNAVAILABLE")
            elif ft == "BUZZER_FAILURE":
                await self.hardware.set_buzzer("OFF")
            elif ft in ("SERVO_JAM", "IR_PASSAGE_TIMEOUT") and rec["slot"] in (1, 2, 3, 4):
                s = int(rec["slot"])
                if self.slot_states[s]["state"] == STATE_DISPENSED:
                    await self._apply_dispense_fault_unlocked(s, reason=f"[SIMULATED FAULT] {rec['description']}", timestamp=now)

            return {"ok": True, "fault": rec}

    async def clear_diagnostic_fault(self, fault_type: Optional[str] = None, slot: Optional[int] = None) -> Dict[str, Any]:
        async with self._lock:
            affected = {
                rec["slot"] for rec in self.diagnostics.active_faults.values()
                if (not fault_type or rec["fault_type"] == fault_type.upper())
                and (slot is None or rec["slot"] == slot)
            }
            cleared = self.diagnostics.clear_fault(fault_type=fault_type, slot=slot)
            if cleared > 0:
                for target in affected:
                    if any(rec["slot"] == target for rec in self.diagnostics.active_faults.values()):
                        continue
                    if target is None:
                        self.alerts.resolve_matching(alert_type="SYSTEM_ERROR", notes="Simulation cleared.")
                    else:
                        self.alerts.resolve_matching(alert_type="DISPENSE_FAULT", slot=target, notes="Simulation cleared.")
                        if self.slot_states[target]["state"] == STATE_DISPENSE_FAULT:
                            self.slot_states[target] = self._fresh_slot_state(target)
                self.events.log_event(
                    event_type="DIAGNOSTIC_FAULT_CLEARED",
                    status="Fault Cleared",
                    message=f"Cleared {cleared} simulated diagnostic fault(s).",
                    medicine=f"Slot {slot}" if slot else "Diagnostics",
                    slot=slot,
                    mode=self.hardware.mode,
                )
            if self.overall_system_status() == "SYSTEM_READY":
                await self._safe_set_buzzer("OFF")
                self.hardware.set_leds(green=True, red=False, blue_blink=False, red_blink=False)
            await self.refresh_outputs()
            return {"ok": True, "cleared": cleared}

    async def reset_demo(self) -> Dict[str, Any]:
        """Resets live demo state & virtual actuators while PRESERVING persistent event history."""
        async with self._lock:
            self.slot_states = {slot: self._fresh_slot_state(slot) for slot in (1, 2, 3, 4)}
            self.diagnostics.clear_fault()
            self.alerts.resolve_non_emergency_on_reset()
            await self.hardware.reset_virtual()
            await self.refresh_outputs()
            self.events.log_event(
                event_type="DEMO_RESET",
                status="SOS still active" if self.emergency_active else "System Ready",
                message="Demo live state reset. Previous event history preserved.",
                mode=self.hardware.mode,
            )
            return {"ok": True, "message": "Demo state reset (event history preserved)."}

    def _resolve_slot_by_state(self, slot: Optional[int], valid_states: set[str]) -> Optional[int]:
        if slot is not None:
            st = self.slot_states.get(slot)
            if st and st["state"] in valid_states:
                return slot
            return None
        candidates = [s for s in self.slot_states.values() if s["state"] in valid_states]
        if not candidates:
            return None
        candidates.sort(key=lambda x: x["state_changed_at"], reverse=True)
        return int(candidates[0]["slot"])

    def overall_system_status(self) -> str:
        if self.emergency_active:
            return STATE_EMERGENCY_ACTIVE
        if self.diagnostics.has_fault("CONTROLLER_OFFLINE"):
            return "CONTROLLER_OFFLINE"
        states = {s["state"] for s in self.slot_states.values()}
        if STATE_DISPENSE_FAULT in states:
            return STATE_DISPENSE_FAULT
        if STATE_MISSED_DOSE in states:
            return STATE_MISSED_DOSE
        if STATE_PASSAGE_DETECTED in states:
            return STATE_PASSAGE_DETECTED
        if STATE_DISPENSED in states:
            return STATE_DISPENSED
        if STATE_REMINDER_ACTIVE in states:
            return STATE_REMINDER_ACTIVE
        return "SYSTEM_READY"

    def unresolved_alerts(self) -> List[Dict[str, Any]]:
        return self.alerts.get_alerts(include_resolved=False)
