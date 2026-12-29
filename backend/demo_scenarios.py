"""Judge Demo Control Centre — 6 Predefined Scenarios + Guided 5-Minute Presentation Mode.

Every scenario drives the ACTUAL DoseStateMachine, VirtualClock, DiagnosticsEngine,
and WebSocketManager (zero fake visual-only UI shortcuts).
"""

from __future__ import annotations

import asyncio
import logging
from typing import Any, Awaitable, Callable, Dict, List, Optional

from backend.state_machine import DoseStateMachine

logger = logging.getLogger(__name__)

SCENARIO_CATALOG: List[Dict[str, Any]] = [
    {
        "id": "normal_medication",
        "code": "A",
        "name": "Normal Medication",
        "description": "Triggers Slot 1 reminder & servo gate, simulates tablet IR passage, completes patient ACK, and updates caregiver dashboard.",
        "steps": [
            "Resetting live dispenser state (history preserved)",
            "Triggering Slot 1 reminder & opening virtual servo gate",
            "Detecting tablet passage across IR optical beam",
            "Recording patient acknowledgement (Ingestion Unverified)",
            "Synchronizing caregiver dashboard & smartwatch",
        ],
    },
    {
        "id": "missed_medication",
        "code": "B",
        "name": "Missed Medication",
        "description": "Dispenses Slot 2, detects passage, accelerates virtual clock past acknowledgement timeout, and generates a caregiver missed-dose alert.",
        "steps": [
            "Resetting live state & preparing Slot 2",
            "Triggering Slot 2 reminder & dispensing tablet",
            "Detecting IR passage into collection tray",
            "Advancing Virtual Clock past ACK timeout (no patient ACK)",
            "Generating Missed-Dose alert on dashboard & smartwatch",
        ],
    },
    {
        "id": "dispenser_jam",
        "code": "C",
        "name": "Dispenser Jam",
        "description": "Triggers Slot 3, simulates blocked tablet passage, closes gate, raises DISPENSE_FAULT, and blocks repeat retries until resolved.",
        "steps": [
            "Resetting live state & preparing Slot 3",
            "Triggering Slot 3 dispensing sequence",
            "Simulating blocked IR passage / mechanical jam",
            "Closing servo gate, blocking retries & notifying caregiver",
        ],
    },
    {
        "id": "emergency_sos",
        "code": "D",
        "name": "Emergency SOS",
        "description": "Activates Red SOS interrupt, triggers siren/LCD/smartwatch SOS & full-screen caregiver alert requiring explicit manual resolution.",
        "steps": [
            "Activating independent Red SOS emergency interrupt",
            "Engaging emergency siren, LCD alert & smartwatch red SOS",
            "Broadcasting full-screen caregiver emergency banner",
            "Waiting for explicit manual caregiver resolution",
        ],
    },
    {
        "id": "network_interruption",
        "code": "E",
        "name": "Network Interruption",
        "description": "Simulates temporary local WebSocket client drop, displays connection-lost indicator, auto-reconnects, and resyncs full state.",
        "steps": [
            "Injecting simulated WebSocket interruption",
            "Displaying connection-lost status in diagnostics & UI",
            "Restoring local LAN WebSocket synchronization",
            "Confirming complete state parity across connected devices",
        ],
    },
    {
        "id": "full_day_medication",
        "code": "F",
        "name": "Full-Day Medication",
        "description": "Advances the Virtual Time Machine across all 4 daily slots demonstrating normal, delayed ACK, missed-dose, and daily adherence analytics.",
        "steps": [
            "Setting Virtual Clock to start of day (08:55)",
            "09:00 Slot 1 — Normal dose acknowledged",
            "13:00 Slot 2 — Delayed acknowledgement logged",
            "18:00 Slot 3 — Missed-dose timeout alert",
            "21:00 Slot 4 — Pending / completed daily summary",
        ],
    },
    {
        "id": "guided_presentation",
        "code": "G",
        "name": "Guided 5-Minute Hackathon Presentation",
        "description": "Structured judge walkthrough covering Normal Dose, Dispenser Jam, Missed Dose, Full-Day Virtual Clock analytics, and Emergency SOS.",
        "steps": [
            "1. Normal Dose — Slot 1 dispense, IR passage & smartwatch ACK",
            "2. Missed Dose — Slot 2 accelerated timeout alert",
            "3. Dispenser Jam — Slot 3 fault isolation & retry block",
            "4. Virtual Time Machine — Accelerating clock & updating adherence",
            "5. Emergency SOS — Independent red alert awaiting caregiver resolve",
        ],
    },
]

SCENARIO_MAP = {s["id"]: s for s in SCENARIO_CATALOG}


class DemoScenarioEngine:
    """Executes real backend-backed demonstration scenarios with pause/resume/reset controls."""

    def __init__(
        self,
        state_machine: DoseStateMachine,
        on_broadcast: Callable[[], Awaitable[None]],
        step_delay_sec: float = 1.6,
    ) -> None:
        self.sm = state_machine
        self._broadcast = on_broadcast
        self.step_delay_sec = step_delay_sec

        self._task: Optional[asyncio.Task[None]] = None
        self._pause_event = asyncio.Event()
        self._pause_event.set()
        self._cancelled = False

        self.active_scenario_id: Optional[str] = None
        self.status: str = "IDLE"  # IDLE, RUNNING, PAUSED, WAITING_CAREGIVER, COMPLETED
        self.current_step: int = 0
        self.total_steps: int = 0
        self.step_label: str = "Select a scenario to begin live judge demonstration."
        self.completion_summary: str = ""
        self.guided_mode: bool = False
        self._paused_clock = False

    async def _wait_step(self, seconds: Optional[float] = None) -> None:
        await self._broadcast()
        delay = self.step_delay_sec if seconds is None else seconds
        elapsed = 0.0
        chunk = 0.1
        while elapsed < delay:
            await self._pause_event.wait()
            if self._cancelled:
                raise asyncio.CancelledError()
            await asyncio.sleep(min(chunk, delay - elapsed))
            elapsed += chunk
        await self._pause_event.wait()

    async def _set_step(self, idx: int, label: str) -> None:
        self.current_step = idx
        self.step_label = label

    async def start(self, scenario_id: str, fast: bool = False) -> Dict[str, Any]:
        if scenario_id not in SCENARIO_MAP:
            return {"ok": False, "error": f"Unknown scenario: {scenario_id}"}

        await self.stop()
        if scenario_id not in ("network_interruption", "emergency_sos"):
            self.sm.clock.set_speed(1)

        meta = SCENARIO_MAP[scenario_id]
        self._cancelled = False
        self._pause_event.set()
        self.active_scenario_id = scenario_id
        self.guided_mode = scenario_id == "guided_presentation"
        self.status = "RUNNING"
        self.current_step = 0
        self.total_steps = len(meta["steps"])
        self.step_label = meta["steps"][0]
        self.completion_summary = ""

        step_sec = 0.05 if fast else self.step_delay_sec
        self._task = asyncio.create_task(self._run_scenario(scenario_id, step_sec), name=f"demo-{scenario_id}")
        await self._broadcast()
        return {"ok": True, "scenario": self.snapshot()}

    async def pause(self) -> Dict[str, Any]:
        if self.status == "RUNNING":
            self._paused_clock = not self.sm.clock.paused
            if self._paused_clock:
                self.sm.clock.pause()
            self._pause_event.clear()
            self.status = "PAUSED"
            await self._broadcast()
        return {"ok": True, "scenario": self.snapshot()}

    async def resume(self) -> Dict[str, Any]:
        if self.status == "PAUSED":
            if self._paused_clock:
                self.sm.clock.resume()
                self._paused_clock = False
            self._pause_event.set()
            self.status = "RUNNING"
            await self._broadcast()
        return {"ok": True, "scenario": self.snapshot()}

    async def stop(self) -> None:
        self._cancelled = True
        if self._paused_clock:
            self.sm.clock.resume()
            self._paused_clock = False
        self._pause_event.set()
        if self._task is not None and not self._task.done():
            self._task.cancel()
            try:
                await self._task
            except asyncio.CancelledError:
                pass
        self._task = None

    async def reset(self) -> Dict[str, Any]:
        await self.stop()
        self.active_scenario_id = None
        self.status = "IDLE"
        self.current_step = 0
        self.total_steps = 0
        self.step_label = "Select a scenario to begin live judge demonstration."
        self.completion_summary = ""
        self.guided_mode = False
        self.sm.clock.reset()
        await self.sm.reset_demo()
        await self._broadcast()
        return {"ok": True, "scenario": self.snapshot()}

    async def _run_scenario(self, scenario_id: str, step_sec: float) -> None:
        meta = SCENARIO_MAP[scenario_id]
        steps = meta["steps"]
        try:
            if scenario_id == "normal_medication":
                await self._set_step(1, steps[0])
                await self.sm.reset_demo()
                await self._wait_step(step_sec * 0.6)

                await self._set_step(2, steps[1])
                await self.sm.trigger_dose(slot=1, source="DEMO_SCENARIO")
                await self._wait_step(step_sec)

                await self._set_step(3, steps[2])
                await self.sm.detect_ir_passage(slot=1, source="DEMO_SCENARIO_IR")
                await self._wait_step(step_sec)

                await self._set_step(4, steps[3])
                await self.sm.acknowledge(slot=1, source="SMARTWATCH_DEMO_ACK")
                await self._wait_step(step_sec * 0.8)

                await self._set_step(5, steps[4])
                self.status = "COMPLETED"
                self.completion_summary = "Slot 1 completed full cycle: Dispensed → IR Detected → Acknowledged (Ingestion Unverified)."

            elif scenario_id == "missed_medication":
                await self._set_step(1, steps[0])
                await self.sm.reset_demo()
                await self._wait_step(step_sec * 0.6)

                await self._set_step(2, steps[1])
                await self.sm.trigger_dose(slot=2, source="DEMO_SCENARIO")
                await self._wait_step(step_sec)

                await self._set_step(3, steps[2])
                await self.sm.detect_ir_passage(slot=2, source="DEMO_SCENARIO_IR")
                await self._wait_step(step_sec)

                await self._set_step(4, steps[3])
                timeout = int(self.sm.settings.get("reminder_timeout_sec", 15))
                self.sm.clock.advance(timeout + 5)
                await self.sm.process_timeouts(self.sm.clock.timestamp())
                await self._wait_step(step_sec * 0.8)

                await self._set_step(5, steps[4])
                self.status = "COMPLETED"
                self.completion_summary = "Slot 2 timed out under accelerated Virtual Clock and raised a Missed-Dose caregiver alert (no double-dose recommended)."

            elif scenario_id == "dispenser_jam":
                await self._set_step(1, steps[0])
                await self.sm.reset_demo()
                await self._wait_step(step_sec * 0.6)

                await self._set_step(2, steps[1])
                await self.sm.trigger_dose(slot=3, source="DEMO_SCENARIO")
                await self._wait_step(step_sec)

                await self._set_step(3, steps[2])
                await self.sm.inject_diagnostic_fault("SERVO_JAM", slot=3)
                await self._wait_step(step_sec)

                await self._set_step(4, steps[3])
                self.status = "COMPLETED"
                self.completion_summary = "Slot 3 entered DISPENSE_FAULT, virtual servo closed safely (0°), scheduled retries blocked, and caregiver alerted."

            elif scenario_id == "emergency_sos":
                await self._set_step(1, steps[0])
                await self.sm.trigger_emergency(source="DEMO_SCENARIO_SOS")
                await self._wait_step(step_sec * 0.8)

                await self._set_step(2, steps[1])
                await self._wait_step(step_sec * 0.8)

                await self._set_step(3, steps[2])
                await self._wait_step(step_sec * 0.8)

                await self._set_step(4, steps[3])
                self.status = "WAITING_CAREGIVER" if self.sm.emergency_active else "COMPLETED"
                self.completion_summary = ("Resolve the SOS from the caregiver dashboard."
                                           if self.sm.emergency_active else "Caregiver resolved the SOS.")

            elif scenario_id == "network_interruption":
                await self._set_step(1, steps[0])
                await self.sm.inject_diagnostic_fault("WS_DISCONNECT")
                await self._wait_step(step_sec * 1.2)

                await self._set_step(2, steps[1])
                await self._wait_step(step_sec * 1.4)

                await self._set_step(3, steps[2])
                await self.sm.clear_diagnostic_fault("WS_DISCONNECT")
                await self.sm.resolve_alert(alert_type="SYSTEM_ERROR", notes="Auto-reconnected during network interruption scenario.")
                await self._wait_step(step_sec * 0.8)

                await self._set_step(4, steps[3])
                self.status = "COMPLETED"
                self.completion_summary = "Simulated local Wi-Fi interruption displayed offline indicators and automatically resynchronized full state upon recovery."

            elif scenario_id == "full_day_medication":
                await self._set_step(1, steps[0])
                await self.sm.reset_demo()
                day_start = self.sm.clock.now().replace(hour=8, minute=55, second=0, microsecond=0)
                self.sm.clock.set_datetime(day_start)
                await self._wait_step(step_sec * 0.7)

                # 09:00 Slot 1 — Normal ACK (fast)
                await self._set_step(2, steps[1])
                t1 = day_start.replace(hour=9, minute=0)
                self.sm.clock.set_datetime(t1)
                await self.sm.trigger_dose(slot=1, source="DEMO_SCENARIO", schedule_key=f"{t1.strftime('%Y-%m-%d')}_09:00", timestamp=t1)
                self.sm.clock.advance(2)
                await self.sm.detect_ir_passage(slot=1, source="SIMULATED_IR")
                self.sm.clock.advance(3)
                await self.sm.acknowledge(slot=1, source="SMARTWATCH_ACK")
                await self._wait_step(step_sec)

                # 13:00 Slot 2 — Delayed ACK (11s)
                await self._set_step(3, steps[2])
                t2 = day_start.replace(hour=13, minute=0)
                self.sm.clock.set_datetime(t2)
                await self.sm.trigger_dose(slot=2, source="DEMO_SCENARIO", schedule_key=f"{t2.strftime('%Y-%m-%d')}_13:00", timestamp=t2)
                self.sm.clock.advance(2)
                await self.sm.detect_ir_passage(slot=2, source="SIMULATED_IR")
                self.sm.clock.advance(11)
                await self.sm.acknowledge(slot=2, source="BUTTON_ACK")
                await self._wait_step(step_sec)

                # 18:00 Slot 3 — Missed Dose
                await self._set_step(4, steps[3])
                t3 = day_start.replace(hour=18, minute=0)
                self.sm.clock.set_datetime(t3)
                await self.sm.trigger_dose(slot=3, source="DEMO_SCENARIO", schedule_key=f"{t3.strftime('%Y-%m-%d')}_18:00", timestamp=t3)
                self.sm.clock.advance(2)
                await self.sm.detect_ir_passage(slot=3, source="SIMULATED_IR")
                self.sm.clock.advance(int(self.sm.settings.get("reminder_timeout_sec", 15)) + 5)
                await self.sm.process_timeouts(self.sm.clock.timestamp())
                await self._wait_step(step_sec)

                # 21:00 Slot 4 — Dispensed & Pending ACK (demonstrates pending excluded from adherence denominator)
                await self._set_step(5, steps[4])
                t4 = day_start.replace(hour=21, minute=0)
                self.sm.clock.set_datetime(t4)
                await self.sm.trigger_dose(slot=4, source="DEMO_SCENARIO", schedule_key=f"{t4.strftime('%Y-%m-%d')}_21:00", timestamp=t4)
                self.sm.clock.advance(2)
                await self.sm.detect_ir_passage(slot=4, source="SIMULATED_IR")
                self.status = "COMPLETED"
                self.completion_summary = "Full-day simulation complete: Slot 1 ACK, Slot 2 Delayed ACK, Slot 3 Missed Dose, Slot 4 Pending ACK in tray. Check Adherence & Reports!"

            elif scenario_id == "guided_presentation":
                await self._set_step(1, steps[0])
                await self.sm.reset_demo()
                await self.sm.trigger_dose(slot=1, source="GUIDED_DEMO")
                await self._wait_step(step_sec)
                await self.sm.detect_ir_passage(slot=1, source="GUIDED_DEMO_IR")
                await self._wait_step(step_sec)
                await self.sm.acknowledge(slot=1, source="SMARTWATCH_ACK")
                await self._wait_step(step_sec)

                await self._set_step(2, steps[1])
                await self.sm.trigger_dose(slot=2, source="GUIDED_DEMO")
                await self._wait_step(step_sec * 0.8)
                await self.sm.detect_ir_passage(slot=2, source="GUIDED_DEMO_IR")
                self.sm.clock.advance(int(self.sm.settings.get("reminder_timeout_sec", 15)) + 5)
                await self.sm.process_timeouts(self.sm.clock.timestamp())
                await self._wait_step(step_sec)

                await self._set_step(3, steps[2])
                await self.sm.trigger_dose(slot=3, source="GUIDED_DEMO")
                await self._wait_step(step_sec * 0.8)
                await self.sm.inject_diagnostic_fault("SERVO_JAM", slot=3)
                await self._wait_step(step_sec)

                await self._set_step(4, steps[3])
                self.sm.clock.set_speed(10)
                await self._wait_step(step_sec)
                self.sm.clock.set_speed(1)

                await self._set_step(5, steps[4])
                await self.sm.trigger_emergency(source="GUIDED_DEMO_SOS")
                self.status = "WAITING_CAREGIVER"
                self.completion_summary = "Guided Hackathon Presentation reached Emergency SOS! Resolve SOS on the Caregiver Dashboard and open Adherence, Replay & Diagnostics to conclude."

            await self._broadcast()
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            logger.exception("Demo scenario %s failed: %s", scenario_id, exc)
            self.status = "IDLE"
            self.step_label = f"Scenario stopped: {exc}"
            await self._broadcast()

    def snapshot(self) -> Dict[str, Any]:
        progress = round((self.current_step / self.total_steps) * 100) if self.total_steps > 0 else 0
        if self.status == "COMPLETED":
            progress = 100
        return {
            "active_scenario_id": self.active_scenario_id,
            "status": self.status,
            "guided_mode": self.guided_mode,
            "current_step": self.current_step,
            "total_steps": self.total_steps,
            "progress_pct": progress,
            "step_label": self.step_label,
            "completion_summary": self.completion_summary,
            "catalog": SCENARIO_CATALOG,
        }
