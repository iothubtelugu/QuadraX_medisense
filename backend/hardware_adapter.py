"""Hardware communication adapter with strict SIMULATION vs HARDWARE mode isolation."""

from __future__ import annotations

import logging
from datetime import datetime
from typing import Any, Dict, Optional

import httpx

logger = logging.getLogger(__name__)


class HardwareAdapter:
    """Routes actuator commands strictly to EITHER the virtual digital twin OR a physical ESP32."""

    def __init__(self, settings_getter) -> None:
        self._get_settings = settings_getter

        # Virtual Digital Twin state (updated ONLY in SIMULATION mode)
        self.virtual_servos: Dict[int, int] = {1: 0, 2: 0, 3: 0, 4: 0}
        self.virtual_ir: Dict[int, bool] = {1: False, 2: False, 3: False, 4: False}
        self.lcd_line1: str = "MEDISENSE AI"
        self.lcd_line2: str = "System Ready"
        self.buzzer_pattern: str = "OFF"  # OFF, REMINDER, ACK, FAULT, SOS
        self.leds: Dict[str, Any] = {
            "green": True,
            "red": False,
            "blue_blink": False,
            "red_blink": False,
        }

        # Physical ESP32 tracking (used ONLY in HARDWARE mode)
        self.esp32_connected: bool = False
        self.last_esp32_seen: Optional[str] = None
        self.last_esp32_rtc: Optional[str] = None
        self.last_hardware_error: Optional[str] = None

    @property
    def mode(self) -> str:
        return str(self._get_settings().get("operating_mode", "SIMULATION")).upper()

    @property
    def esp32_base_url(self) -> str:
        return str(self._get_settings().get("esp32_base_url", "http://192.168.4.1")).rstrip("/")

    def _fit_lcd(self, text: str) -> str:
        cleaned = str(text or "").replace("\n", " ").strip()
        return cleaned[:16]

    async def set_lcd(self, line1: str, line2: str) -> Dict[str, Any]:
        l1 = self._fit_lcd(line1)
        l2 = self._fit_lcd(line2)
        if self.mode == "SIMULATION":
            self.lcd_line1 = l1
            self.lcd_line2 = l2
            return {"ok": True, "mode": "SIMULATION", "line1": l1, "line2": l2}

        return await self._send_esp32("/lcd", {"line1": l1, "line2": l2})

    async def set_buzzer(self, pattern: str) -> Dict[str, Any]:
        enabled = bool(self._get_settings().get("buzzer_enabled", True))
        effective = pattern if enabled else "OFF"
        if self.mode == "SIMULATION":
            self.buzzer_pattern = effective
            return {"ok": True, "mode": "SIMULATION", "pattern": effective}

        return await self._send_esp32("/buzzer", {"pattern": effective})

    def set_leds(
        self,
        green: Optional[bool] = None,
        red: Optional[bool] = None,
        blue_blink: Optional[bool] = None,
        red_blink: Optional[bool] = None,
    ) -> None:
        if not bool(self._get_settings().get("led_enabled", True)):
            self.leds = {"green": False, "red": False, "blue_blink": False, "red_blink": False}
            return
        if green is not None:
            self.leds["green"] = green
        if red is not None:
            self.leds["red"] = red
        if blue_blink is not None:
            self.leds["blue_blink"] = blue_blink
        if red_blink is not None:
            self.leds["red_blink"] = red_blink

    async def actuate_servo(self, slot: int, open_gate: bool) -> Dict[str, Any]:
        if slot not in (1, 2, 3, 4):
            return {"ok": False, "error": f"Invalid slot {slot}"}

        if self.mode == "SIMULATION":
            # Strictly actuate only the requested compartment gate
            self.virtual_servos[slot] = 90 if open_gate else 0
            return {
                "ok": True,
                "mode": "SIMULATION",
                "slot": slot,
                "angle": self.virtual_servos[slot],
            }

        # HARDWARE mode: NEVER actuate virtual servos simultaneously
        return await self._send_esp32("/dispense", {"slot": slot, "action": "OPEN" if open_gate else "CLOSE"})

    async def set_ir_detected(self, slot: int, detected: bool) -> None:
        if self.mode == "SIMULATION" and slot in (1, 2, 3, 4):
            self.virtual_ir[slot] = detected

    async def resolve_emergency_on_device(self) -> Dict[str, Any]:
        if self.mode == "SIMULATION":
            self.buzzer_pattern = "OFF"
            self.set_leds(green=True, red=False, blue_blink=False, red_blink=False)
            self.lcd_line1 = "MEDISENSE AI"
            self.lcd_line2 = "System Ready"
            return {"ok": True, "mode": "SIMULATION"}

        return await self._send_esp32("/resolve", {"type": "EMERGENCY"})

    async def reset_virtual(self) -> None:
        if self.mode == "SIMULATION":
            self.virtual_servos = {1: 0, 2: 0, 3: 0, 4: 0}
            self.virtual_ir = {1: False, 2: False, 3: False, 4: False}
            self.buzzer_pattern = "OFF"
            self.set_leds(green=True, red=False, blue_blink=False, red_blink=False)
            self.lcd_line1 = "MEDISENSE AI"
            self.lcd_line2 = "System Ready"

    def record_esp32_heartbeat(self, rtc_time: Optional[str] = None) -> None:
        self.esp32_connected = True
        self.last_esp32_seen = datetime.now().isoformat(timespec="seconds")
        self.last_hardware_error = None
        if rtc_time:
            self.last_esp32_rtc = rtc_time

    async def _send_esp32(self, path: str, payload: Dict[str, Any]) -> Dict[str, Any]:
        url = f"{self.esp32_base_url}{path}"
        try:
            async with httpx.AsyncClient(timeout=3.0) as client:
                resp = await client.post(url, json=payload)
                resp.raise_for_status()
            self.esp32_connected = True
            self.last_esp32_seen = datetime.now().isoformat(timespec="seconds")
            self.last_hardware_error = None
            return {"ok": True, "mode": "HARDWARE", "url": url}
        except Exception as exc:
            self.esp32_connected = False
            self.last_hardware_error = str(exc)
            logger.warning("ESP32 communication failed (%s): %s", url, exc)
            return {"ok": False, "mode": "HARDWARE", "error": str(exc), "url": url}

    def snapshot(self) -> Dict[str, Any]:
        is_hw = self.mode == "HARDWARE"
        return {
            "mode": self.mode,
            "connected": self.esp32_connected if is_hw else True,
            "connection_label": (
                ("ESP32_CONNECTED" if self.esp32_connected else "ESP32_DISCONNECTED")
                if is_hw
                else "SIMULATED_CONNECTED"
            ),
            "clock_source": "HARDWARE_DS3231_RTC" if is_hw and self.last_esp32_rtc else "SIMULATED_SYSTEM_CLOCK",
            "esp32_rtc_time": self.last_esp32_rtc,
            "last_esp32_seen": self.last_esp32_seen,
            "last_hardware_error": self.last_hardware_error,
            "lcd_line1": self.lcd_line1,
            "lcd_line2": self.lcd_line2,
            "buzzer_pattern": self.buzzer_pattern,
            "leds": dict(self.leds),
            "servos": dict(self.virtual_servos),
            "ir_sensors": dict(self.virtual_ir),
        }
