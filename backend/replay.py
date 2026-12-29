"""Strictly READ-ONLY Event Replay Engine built from persistent events.json."""

from __future__ import annotations

from typing import Any, Dict, List

from backend.event_manager import EventManager

REPLAYABLE_TYPES = {
    "REMINDER_ACTIVE",
    "DISPENSED",
    "PASSAGE_DETECTED",
    "ACKNOWLEDGED",
    "MISSED_DOSE",
    "DISPENSE_FAULT",
    "SEQUENCE_REVIEW",
    "STOCK_EMPTY",
    "BLOCKED",
    "EMERGENCY_ACTIVE",
    "EMERGENCY_RESOLVED",
}


class EventReplayEngine:
    """Builds read-only replayable episodes from stored event history without ever mutating state."""

    def __init__(self, event_manager: EventManager) -> None:
        self.events = event_manager

    def list_episodes(self, limit: int = 30) -> List[Dict[str, Any]]:
        """Groups chronological events into completed or active episodes (read-only)."""
        all_evs = self.events.all_events()
        grouped: Dict[str, List[Dict[str, Any]]] = {}
        order: List[str] = []

        # Fallback grouping for legacy events without episode_id
        fallback_counter = 0
        active_slot_key: Dict[int, str] = {}
        active_sos_key: str | None = None

        for ev in all_evs:
            et = str(ev.get("event_type", ""))
            if et not in REPLAYABLE_TYPES:
                continue

            ep_id = ev.get("episode_id")
            if not ep_id:
                slot = ev.get("slot")
                if et == "EMERGENCY_ACTIVE":
                    fallback_counter += 1
                    ep_id = f"legacy-sos-{fallback_counter}"
                    active_sos_key = ep_id
                elif et == "EMERGENCY_RESOLVED":
                    ep_id = active_sos_key or f"legacy-sos-{fallback_counter}"
                    active_sos_key = None
                elif slot in (1, 2, 3, 4):
                    if et == "REMINDER_ACTIVE" or slot not in active_slot_key:
                        fallback_counter += 1
                        ep_id = f"legacy-s{slot}-{fallback_counter}"
                        active_slot_key[slot] = ep_id
                    else:
                        ep_id = active_slot_key[slot]
                    if et in ("ACKNOWLEDGED", "MISSED_DOSE", "DISPENSE_FAULT"):
                        active_slot_key.pop(slot, None)
                else:
                    fallback_counter += 1
                    ep_id = f"legacy-{fallback_counter}"

            if ep_id not in grouped:
                grouped[ep_id] = []
                order.append(ep_id)
            grouped[ep_id].append(ev)

        episodes: List[Dict[str, Any]] = []
        for ep_id in reversed(order):
            evs = grouped[ep_id]
            first = evs[0]
            last = evs[-1]
            frames = [self._to_frame(idx + 1, ev) for idx, ev in enumerate(evs)]
            episodes.append(
                {
                    "episode_id": ep_id,
                    "patient_id": first.get("patient_id"),
                    "read_only": True,
                    "medicine": first.get("medicine", "System"),
                    "slot": first.get("slot"),
                    "date": first.get("date"),
                    "started_at": first.get("time"),
                    "ended_at": last.get("time"),
                    "outcome": last.get("status"),
                    "outcome_type": last.get("event_type"),
                    "frame_count": len(frames),
                    "frames": frames,
                }
            )
            if len(episodes) >= limit:
                break

        return episodes

    def _to_frame(self, step: int, ev: Dict[str, Any]) -> Dict[str, Any]:
        et = str(ev.get("event_type", ""))
        slot = ev.get("slot")
        med = str(ev.get("medicine", "System"))

        servo_open = et == "DISPENSED"
        ir_detected = et in ("PASSAGE_DETECTED", "ACKNOWLEDGED", "MISSED_DOSE")
        tablet_drop = et == "PASSAGE_DETECTED"
        alert_generated = et in ("MISSED_DOSE", "DISPENSE_FAULT", "SEQUENCE_REVIEW", "STOCK_EMPTY", "EMERGENCY_ACTIVE")

        lcd_map = {
            "REMINDER_ACTIVE": ("Medicine Reminder", f"S{slot}:{med[:13]}"),
            "DISPENSED": ("Dispensing Med..", f"Slot {slot} {med[:9]}"),
            "PASSAGE_DETECTED": ("Passage Detected", f"Press ACK S{slot}"),
            "ACKNOWLEDGED": ("Dose Acknowledged", f"S{slot} Unverified"),
            "MISSED_DOSE": ("Missed Dose", f"S{slot}:{med[:13]}"),
            "DISPENSE_FAULT": ("DISPENSE FAULT", f"Check Slot {slot}"),
            "SEQUENCE_REVIEW": ("Sequence Review", f"Check Slot {slot}"),
            "STOCK_EMPTY": ("Stock Insufficient", f"Refill Slot {slot}"),
            "BLOCKED": ("Dispense Blocked", f"Slot {slot} Halted"),
            "EMERGENCY_ACTIVE": ("EMERGENCY ALERT", "HELP REQUESTED"),
            "EMERGENCY_RESOLVED": ("MEDISENSE AI", "SOS Resolved"),
        }
        l1, l2 = lcd_map.get(et, ("MEDISENSE AI", et[:16]))

        qty = -ev.get("stock_delta", -1) if tablet_drop else 0
        slot_label = f"Slot {slot}" if slot else "System"
        tft_map = {
            "REMINDER_ACTIVE": ("medication", "Medicine Reminder", f"{slot_label} · {med}", "blue", "normal"),
            "DISPENSED": ("medication", "Dispensing Medicine", f"{slot_label} · {med} · Servo 90°", "teal", "normal"),
            "PASSAGE_DETECTED": ("medication", "IR Passage Detected", f"{slot_label} · {med} × {qty} · Awaiting ACK", "teal", "normal"),
            "ACKNOWLEDGED": ("medication", "Acknowledged – Ingestion Unverified", f"{slot_label} · {med}", "green", "normal"),
            "MISSED_DOSE": ("notifications", "Missed Dose Alert", f"{slot_label} · {med} · No Auto Double-Dose", "amber", "normal"),
            "DISPENSE_FAULT": ("notifications", "Dispense Fault", f"{slot_label} · {med} · Gate Closed", "red", "normal"),
            "SEQUENCE_REVIEW": ("meals", "Sequence Review Required", f"{slot_label} · {med} · Prior ACK Missing", "amber", "normal"),
            "STOCK_EMPTY": ("inventory", "Insufficient Stock", f"{slot_label} · {med} · Refill Required", "red", "normal"),
            "BLOCKED": ("notifications", "Dispense Blocked", f"{slot_label} · {med}", "amber", "normal"),
            "EMERGENCY_ACTIVE": ("emergency", "EMERGENCY SOS ACTIVE", "Local caregiver alert — awaiting manual resolve", "red", "emergency"),
            "EMERGENCY_RESOLVED": ("home", "Emergency SOS Resolved", "Caregiver confirmed patient safety", "green", "normal"),
        }
        tft_page, tft_title, tft_subtitle, tft_accent, tft_bg = tft_map.get(
            et, ("home", et.replace("_", " ").title(), f"{slot_label} · {med}", "teal", "normal")
        )

        return {
            "step": step,
            "timestamp": ev.get("timestamp"),
            "date": ev.get("date"),
            "time": ev.get("time"),
            "event_type": et,
            "slot": slot,
            "patient_id": ev.get("patient_id"),
            "medicine": med,
            "status": "Acknowledged – Ingestion Unverified" if et == "ACKNOWLEDGED" else ev.get("status"),
            "message": ev.get("message"),
            "servo_open": servo_open,
            "tablet_drop": tablet_drop,
            "tablet_count": qty,
            "ir_detected": ir_detected,
            "alert_generated": alert_generated,
            "lcd_line1": l1,
            "lcd_line2": l2,
            "tft_page": tft_page,
            "tft_title": tft_title,
            "tft_subtitle": tft_subtitle,
            "tft_accent": tft_accent,
            "tft_bg": tft_bg,
        }
