"""Intelligent Alert Management with 5 priorities, 4-stage lifecycle, notes, and response-time stats."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any, Dict, List, Optional

from backend.storage import StorageManager
from backend.virtual_clock import VirtualClock

PRIORITY_INFORMATION = "INFORMATION"
PRIORITY_LOW = "LOW"
PRIORITY_MEDIUM = "MEDIUM"
PRIORITY_HIGH = "HIGH"
PRIORITY_CRITICAL = "CRITICAL"

PRIORITY_RANK = {
    PRIORITY_CRITICAL: 5,
    PRIORITY_HIGH: 4,
    PRIORITY_MEDIUM: 3,
    PRIORITY_LOW: 2,
    PRIORITY_INFORMATION: 1,
}

STATUS_NEW = "NEW"
STATUS_VIEWED = "VIEWED"
STATUS_ACKNOWLEDGED = "ACKNOWLEDGED"
STATUS_RESOLVED = "RESOLVED"


def priority_to_severity(priority: str) -> str:
    p = priority.upper()
    if p in (PRIORITY_CRITICAL, PRIORITY_HIGH):
        return "critical"
    if p == PRIORITY_MEDIUM:
        return "warning"
    return "info"


class AlertManager:
    """Manages persistent alert lifecycle (NEW -> VIEWED -> ACKNOWLEDGED -> RESOLVED) and response stats."""

    def __init__(self, storage: StorageManager, clock: VirtualClock) -> None:
        self.storage = storage
        self.clock = clock
        self._alerts: List[Dict[str, Any]] = self.storage.load_alerts()
        self._normalize_loaded()

    def _normalize_loaded(self) -> None:
        changed = False
        for a in self._alerts:
            if "priority" not in a:
                sev = str(a.get("severity", "info")).lower()
                a["priority"] = PRIORITY_CRITICAL if sev == "critical" else PRIORITY_MEDIUM if sev == "warning" else PRIORITY_INFORMATION
                changed = True
            if "status" not in a:
                a["status"] = STATUS_RESOLVED if a.get("resolved") else STATUS_NEW
                changed = True
            if "created_at" not in a:
                a["created_at"] = a.get("timestamp") or self.clock.now().isoformat(timespec="seconds")
                changed = True
            if "description" not in a:
                a["description"] = a.get("message", "")
                changed = True
            if "resolution_notes" not in a:
                a["resolution_notes"] = ""
                changed = True
        if changed:
            self.storage.save_alerts(self._alerts)

    def create_alert(
        self,
        alert_type: str,
        priority: str,
        title: str,
        description: str,
        slot: Optional[int] = None,
        medicine: str = "System",
        timestamp: Optional[datetime] = None,
        metadata: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        prio = priority.upper() if priority.upper() in PRIORITY_RANK else PRIORITY_MEDIUM
        now_dt = timestamp or self.clock.now()
        iso = now_dt.isoformat(timespec="seconds")
        extra = dict(metadata or {})

        # Avoid duplicate active alert for same type and slot
        for existing in self._alerts:
            if existing["type"] == alert_type and existing.get("slot") == slot and existing["status"] != STATUS_RESOLVED:
                existing["title"] = title
                existing["medicine"] = medicine
                existing["description"] = description
                existing["message"] = description
                existing["timestamp"] = iso
                existing["priority"] = prio
                existing["severity"] = priority_to_severity(prio)
                if extra:
                    existing.update(extra)
                self.storage.save_alerts(self._alerts)
                return existing

        alert: Dict[str, Any] = {
            "patient_id": self.storage.patient_id,
            "id": uuid.uuid4().hex[:10],
            "type": alert_type,
            "slot": slot,
            "medicine": medicine,
            "created_at": iso,
            "timestamp": iso,
            "priority": prio,
            "severity": priority_to_severity(prio),
            "title": title,
            "description": description,
            "message": description,
            "status": STATUS_NEW,
            "resolved": False,
            "viewed_at": None,
            "acknowledged_at": None,
            "resolved_at": None,
            "resolution_notes": "",
            "response_time_sec": None,
            "local_only_notice": "Local Wi-Fi caregiver alert only (not connected to external emergency services).",
        }
        if extra:
            alert.update(extra)
        self._alerts.insert(0, alert)
        if len(self._alerts) > 500:
            self._alerts = self._alerts[:500]
        self.storage.save_alerts(self._alerts)
        return alert

    def transition_alert(
        self,
        alert_id: str,
        new_status: str,
        notes: str = "",
        timestamp: Optional[datetime] = None,
    ) -> Optional[Dict[str, Any]]:
        target_status = new_status.upper()
        if target_status not in (STATUS_NEW, STATUS_VIEWED, STATUS_ACKNOWLEDGED, STATUS_RESOLVED):
            raise ValueError(f"Invalid alert status: {new_status}")

        now_dt = timestamp or self.clock.now()
        iso = now_dt.isoformat(timespec="seconds")

        for alert in self._alerts:
            if alert["id"] != alert_id:
                continue
            stages = (STATUS_NEW, STATUS_VIEWED, STATUS_ACKNOWLEDGED, STATUS_RESOLVED)
            if stages.index(target_status) < stages.index(alert["status"]):
                raise ValueError("Cannot move an alert back to an earlier stage.")
            if target_status == alert["status"]:
                return alert
            alert["status"] = target_status
            if target_status == STATUS_VIEWED and not alert.get("viewed_at"):
                alert["viewed_at"] = iso
            elif target_status == STATUS_ACKNOWLEDGED:
                if not alert.get("viewed_at"):
                    alert["viewed_at"] = iso
                alert["acknowledged_at"] = iso
            elif target_status == STATUS_RESOLVED:
                if not alert.get("viewed_at"):
                    alert["viewed_at"] = iso
                alert["resolved"] = True
                alert["resolved_at"] = iso
                if notes:
                    alert["resolution_notes"] = notes.strip()[:300]
                try:
                    created_dt = datetime.fromisoformat(alert["created_at"])
                    alert["response_time_sec"] = max(0, round((now_dt - created_dt).total_seconds()))
                except ValueError:
                    alert["response_time_sec"] = 0
            if notes and target_status != STATUS_RESOLVED:
                alert["resolution_notes"] = notes.strip()[:300]
            self.storage.save_alerts(self._alerts)
            return alert
        return None

    def resolve_matching(
        self,
        alert_id: Optional[str] = None,
        alert_type: Optional[str] = None,
        slot: Optional[int] = None,
        notes: str = "",
        timestamp: Optional[datetime] = None,
        replenished: bool = False,
    ) -> List[Dict[str, Any]]:
        resolved: List[Dict[str, Any]] = []
        for alert in list(self._alerts):
            if alert["status"] == STATUS_RESOLVED:
                continue
            if alert["type"] == "LOW_STOCK" and not replenished:
                continue
            match = False
            if alert_id:
                match = alert["id"] == alert_id
            elif alert_type and alert["type"].upper() == alert_type.upper():
                if slot is None or alert.get("slot") == slot:
                    match = True
            elif slot is not None:
                match = alert.get("slot") == slot
            if match:
                updated = self.transition_alert(alert["id"], STATUS_RESOLVED, notes=notes, timestamp=timestamp)
                if updated:
                    resolved.append(updated)
        return resolved

    def resolve_non_emergency_on_reset(self) -> None:
        now = self.clock.now()
        for alert in list(self._alerts):
            if alert["status"] != STATUS_RESOLVED and alert["type"] not in ("EMERGENCY_SOS", "LOW_STOCK"):
                self.transition_alert(alert["id"], STATUS_RESOLVED, notes="Cleared during demo reset.", timestamp=now)

    def get_alerts(
        self,
        include_resolved: bool = False,
        status: Optional[str] = None,
        priority: Optional[str] = None,
        alert_type: Optional[str] = None,
        sort_by: str = "newest",
    ) -> List[Dict[str, Any]]:
        items = list(self._alerts)
        if not include_resolved and not status:
            items = [a for a in items if a["status"] != STATUS_RESOLVED]
        if status and status.upper() != "ALL":
            items = [a for a in items if a["status"].upper() == status.upper()]
        if priority and priority.upper() != "ALL":
            items = [a for a in items if a["priority"].upper() == priority.upper()]
        if alert_type and alert_type.upper() != "ALL":
            items = [a for a in items if a["type"].upper() == alert_type.upper()]

        if sort_by == "priority":
            items.sort(key=lambda a: (PRIORITY_RANK.get(a["priority"], 0), a["created_at"]), reverse=True)
        else:
            items.sort(key=lambda a: a["created_at"], reverse=True)
        return items

    def stats(self) -> Dict[str, Any]:
        active = [a for a in self._alerts if a["status"] != STATUS_RESOLVED]
        resolved = [a for a in self._alerts if a["status"] == STATUS_RESOLVED]
        times = [a["response_time_sec"] for a in resolved if isinstance(a.get("response_time_sec"), (int, float))]
        avg_resp = round(sum(times) / len(times), 1) if times else None

        by_priority = {p: 0 for p in PRIORITY_RANK}
        for a in active:
            by_priority[a["priority"]] = by_priority.get(a["priority"], 0) + 1

        return {
            "total_alerts": len(self._alerts),
            "active_count": len(active),
            "resolved_count": len(resolved),
            "avg_response_time_sec": avg_resp,
            "active_by_priority": by_priority,
        }
