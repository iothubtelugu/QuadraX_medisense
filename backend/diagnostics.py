"""Digital Twin Diagnostics Centre & Component Fault-Injection Laboratory."""

from __future__ import annotations

from typing import Any, Dict, List, Optional

from backend.virtual_clock import VirtualClock

SUPPORTED_FAULTS = {
    "SERVO_JAM": "Simulated servo gate mechanical jam (blocks tablet passage).",
    "SERVO_FAILURE": "Simulated SG90 servo actuation failure (gate will not open).",
    "IR_STUCK_ACTIVE": "Simulated IR sensor stuck permanently active/triggered.",
    "IR_STUCK_INACTIVE": "Simulated IR sensor stuck inactive (fails to detect tablet).",
    "IR_PASSAGE_TIMEOUT": "Simulated IR passage timeout fault.",
    "LCD_UNAVAILABLE": "Simulated colour TFT display failure.",
    "BUZZER_FAILURE": "Simulated buzzer actuator failure.",
    "CONTROLLER_OFFLINE": "Simulated Virtual ESP32 controller offline state.",
    "WS_DISCONNECT": "Simulated temporary WebSocket network interruption.",
}


class DiagnosticsEngine:
    """Tracks all 15 virtual hardware components and manages simulated fault injection."""

    def __init__(self, clock: VirtualClock) -> None:
        self.clock = clock
        # Active simulated faults keyed by fault_key (e.g. "SERVO_JAM:1", "LCD_UNAVAILABLE")
        self.active_faults: Dict[str, Dict[str, Any]] = {}
        self.fault_history: List[Dict[str, Any]] = []
        self.ws_simulated_disconnected: bool = False

    def _key(self, fault_type: str, slot: Optional[int] = None) -> str:
        ft = fault_type.upper()
        if slot is not None and ft in ("SERVO_JAM", "SERVO_FAILURE", "IR_STUCK_ACTIVE", "IR_STUCK_INACTIVE", "IR_PASSAGE_TIMEOUT"):
            return f"{ft}:{slot}"
        return ft

    def has_fault(self, fault_type: str, slot: Optional[int] = None) -> bool:
        ft = fault_type.upper()
        if slot is not None and f"{ft}:{slot}" in self.active_faults:
            return True
        return ft in self.active_faults

    def inject_fault(self, fault_type: str, slot: Optional[int] = None) -> Dict[str, Any]:
        ft = fault_type.upper()
        if ft not in SUPPORTED_FAULTS:
            raise ValueError(f"Unsupported fault type: {fault_type}")
        if ft in ("SERVO_JAM", "SERVO_FAILURE", "IR_STUCK_ACTIVE", "IR_STUCK_INACTIVE", "IR_PASSAGE_TIMEOUT"):
            slot = int(slot or 1)
            if slot not in (1, 2, 3, 4):
                raise ValueError("Slot must be between 1 and 4.")
        else:
            slot = None

        now_iso = self.clock.now().isoformat(timespec="seconds")
        key = self._key(ft, slot)
        record = {
            "key": key,
            "fault_type": ft,
            "slot": slot,
            "description": SUPPORTED_FAULTS[ft],
            "injected_at": now_iso,
            "simulated_fault": True,
        }
        self.active_faults[key] = record
        self.fault_history.insert(0, {**record, "action": "INJECTED"})
        self.fault_history = self.fault_history[:100]
        if ft == "WS_DISCONNECT":
            self.ws_simulated_disconnected = True
        return record

    def clear_fault(self, fault_type: Optional[str] = None, slot: Optional[int] = None) -> int:
        now_iso = self.clock.now().isoformat(timespec="seconds")
        removed = 0
        if fault_type is None and slot is None:
            for rec in list(self.active_faults.values()):
                self.fault_history.insert(0, {**rec, "action": "CLEARED", "cleared_at": now_iso})
            removed = len(self.active_faults)
            self.active_faults.clear()
            self.ws_simulated_disconnected = False
            return removed

        ft = fault_type.upper() if fault_type else None
        keys_to_drop = [
            k for k, v in self.active_faults.items()
            if (ft is None or v["fault_type"] == ft) and (slot is None or v.get("slot") == slot)
        ]
        for k in keys_to_drop:
            rec = self.active_faults.pop(k)
            self.fault_history.insert(0, {**rec, "action": "CLEARED", "cleared_at": now_iso})
            removed += 1
        if ft == "WS_DISCONNECT" and removed:
            self.ws_simulated_disconnected = False
        return removed

    def build_snapshot(self, sm, ws_manager) -> Dict[str, Any]:
        """Builds full 15-component diagnostics status table clearly marked as simulated."""
        now_iso = self.clock.now().isoformat(timespec="seconds")
        hw = sm.hardware.snapshot()
        servos = hw.get("servos", {})
        irs = hw.get("ir_sensors", {})
        leds = hw.get("leds", {})

        ctrl_offline = self.has_fault("CONTROLLER_OFFLINE")
        lcd_fail = self.has_fault("LCD_UNAVAILABLE")
        buz_fail = self.has_fault("BUZZER_FAILURE")
        ws_fail = self.has_fault("WS_DISCONNECT")

        components: List[Dict[str, Any]] = []

        # 1. Virtual ESP32 Controller
        components.append(
            {
                "id": "virtual_esp32",
                "name": "Virtual ESP32 Controller",
                "status": "SIMULATED_FAULT" if ctrl_offline else "OK",
                "value": "OFFLINE (SIM)" if ctrl_offline else f"ONLINE ({hw.get('mode', 'SIMULATION')})",
                "last_update": now_iso,
                "fault_state": ctrl_offline,
                "fault_type": "CONTROLLER_OFFLINE" if ctrl_offline else None,
                "message": "Simulated controller offline fault injected." if ctrl_offline else "Virtual MCU loop nominal.",
                "is_simulated": True,
            }
        )

        # 2–5. Servo Gates 1..4
        for s in (1, 2, 3, 4):
            jam = self.has_fault("SERVO_JAM", s)
            fail = self.has_fault("SERVO_FAILURE", s)
            fault_active = jam or fail
            angle = servos.get(s, 0)
            components.append(
                {
                    "id": f"servo_{s}",
                    "name": f"Servo Gate {s}",
                    "status": "SIMULATED_FAULT" if fault_active else ("ACTIVE" if angle > 0 else "OK"),
                    "value": f"{angle}° ({'OPEN' if angle > 0 else 'CLOSED'})",
                    "last_update": sm.slot_states[s]["state_changed_at"],
                    "fault_state": fault_active,
                    "fault_type": "SERVO_FAILURE" if fail else ("SERVO_JAM" if jam else None),
                    "message": (
                        f"Simulated servo actuation failure on Slot {s}."
                        if fail
                        else (f"Simulated mechanical jam on Slot {s}." if jam else f"SG90 virtual actuator ready ({angle}°).")
                    ),
                    "is_simulated": True,
                }
            )

        # 6–9. IR Sensors 1..4
        for s in (1, 2, 3, 4):
            stuck_on = self.has_fault("IR_STUCK_ACTIVE", s)
            stuck_off = self.has_fault("IR_STUCK_INACTIVE", s)
            ir_to = self.has_fault("IR_PASSAGE_TIMEOUT", s)
            fault_active = stuck_on or stuck_off or ir_to
            detected = True if stuck_on else (False if stuck_off else bool(irs.get(s, False)))
            components.append(
                {
                    "id": f"ir_{s}",
                    "name": f"IR Sensor {s}",
                    "status": "SIMULATED_FAULT" if fault_active else ("ACTIVE" if detected else "OK"),
                    "value": "STUCK ACTIVE" if stuck_on else ("STUCK INACTIVE" if stuck_off else ("BEAM BROKEN" if detected else "BEAM CLEAR")),
                    "last_update": sm.slot_states[s]["state_changed_at"],
                    "fault_state": fault_active,
                    "fault_type": "IR_STUCK_ACTIVE" if stuck_on else ("IR_STUCK_INACTIVE" if stuck_off else ("IR_PASSAGE_TIMEOUT" if ir_to else None)),
                    "message": (
                        f"Simulated IR sensor stuck active on Slot {s}."
                        if stuck_on
                        else (
                            f"Simulated IR sensor stuck inactive on Slot {s}."
                            if stuck_off
                            else (f"Simulated IR passage timeout on Slot {s}." if ir_to else "Optical passage beam nominal.")
                        )
                    ),
                    "is_simulated": True,
                }
            )

        # 10. Virtual LCD
        components.append(
            {
                "id": "lcd",
                "name": "Virtual colour TFT",
                "status": "SIMULATED_FAULT" if lcd_fail else "OK",
                "value": "UNAVAILABLE" if lcd_fail else ("EMERGENCY" if sm.emergency_active else sm.plan.page.upper()),
                "last_update": now_iso,
                "fault_state": lcd_fail,
                "fault_type": "LCD_UNAVAILABLE" if lcd_fail else None,
                "message": "Simulated TFT display unavailable." if lcd_fail else "Virtual 480 × 320 colour display active.",
                "is_simulated": True,
            }
        )

        # 11. Buzzer
        buz_pat = "FAULT" if buz_fail else hw.get("buzzer_pattern", "OFF")
        components.append(
            {
                "id": "buzzer",
                "name": "Virtual Buzzer (Web Audio)",
                "status": "SIMULATED_FAULT" if buz_fail else ("ACTIVE" if buz_pat != "OFF" else "OK"),
                "value": "FAILED (MUTED)" if buz_fail else buz_pat,
                "last_update": now_iso,
                "fault_state": buz_fail,
                "fault_type": "BUZZER_FAILURE" if buz_fail else None,
                "message": "Simulated buzzer actuator failure." if buz_fail else f"Web Audio synthesizer ({buz_pat}).",
                "is_simulated": True,
            }
        )

        # 12. Green LED
        components.append(
            {
                "id": "led_green",
                "name": "Green Status LED",
                "status": "ACTIVE" if leds.get("green") else "OK",
                "value": "ON" if leds.get("green") else "OFF",
                "last_update": now_iso,
                "fault_state": False,
                "fault_type": None,
                "message": "Ready / ACK indicator nominal.",
                "is_simulated": True,
            }
        )

        # 13. Red LED
        red_on = bool(leds.get("red") or leds.get("red_blink"))
        components.append(
            {
                "id": "led_red",
                "name": "Red Alert LED",
                "status": "ACTIVE" if red_on else "OK",
                "value": "BLINKING" if leds.get("red_blink") else ("ON" if leds.get("red") else "OFF"),
                "last_update": now_iso,
                "fault_state": False,
                "fault_type": None,
                "message": "Fault / SOS indicator nominal.",
                "is_simulated": True,
            }
        )

        # 14. Scheduler
        clk_snap = self.clock.snapshot()
        components.append(
            {
                "id": "scheduler",
                "name": "Software RTC Scheduler",
                "status": "OK",
                "value": clk_snap["clock_label"],
                "last_update": now_iso,
                "fault_state": False,
                "fault_type": None,
                "message": f"Virtual clock at {clk_snap['simulated_time']} ({clk_snap['speed']}×).",
                "is_simulated": True,
            }
        )

        # 15. WebSocket Communication
        components.append(
            {
                "id": "websocket",
                "name": "WebSocket Sync Hub",
                "status": "SIMULATED_FAULT" if ws_fail else "OK",
                "value": "SIMULATED DISCONNECT" if ws_fail else f"{ws_manager.client_count} client(s) synced",
                "last_update": now_iso,
                "fault_state": ws_fail,
                "fault_type": "WS_DISCONNECT" if ws_fail else None,
                "message": "Simulated local WebSocket interruption active." if ws_fail else "Local LAN WebSocket transport healthy.",
                "is_simulated": True,
            }
        )

        for component in components:
            component["patient_id"] = sm.storage.patient_id
        fault_count = sum(1 for c in components if c["fault_state"])
        health_score = round(((len(components) - fault_count) / len(components)) * 100)
        return {
            "notice": "Digital Twin Diagnostics — All component statuses and injected faults are SOFTWARE-SIMULATED (not physical hardware readings).",
            "overall_health": "DEGRADED" if fault_count > 0 else "HEALTHY",
            "health_score": health_score,
            "active_fault_count": fault_count,
            "components": components,
            "active_faults": list(self.active_faults.values()),
            "supported_faults": SUPPORTED_FAULTS,
            "fault_history": self.fault_history[:30],
        }
