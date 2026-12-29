"""Reporting & Export Centre (JSON, CSV, Print-to-PDF) with SIMULATED DATA tagging."""

from __future__ import annotations

import csv
import io
from datetime import timedelta
from typing import Any, Dict, List, Optional

from backend.monitoring import MonitoringEngine
from backend.state_machine import (
    STATE_ACKNOWLEDGED,
    STATE_DISPENSE_FAULT,
    STATE_EMERGENCY_ACTIVE,
    STATE_MISSED_DOSE,
    DoseStateMachine,
)

REPORT_TYPES = {
    "daily": "Daily Medication Report",
    "weekly": "Weekly Adherence Report (7 Days)",
    "monthly": "Monthly Adherence Report (30 Days)",
    "missed": "Missed-Dose Report",
    "faults": "Dispenser Fault Report",
    "emergency": "Emergency History Report",
    "environment": "Environmental Monitoring Report",
    "complete": "Complete Event Log",
}


class ReportGenerator:
    """Generates filtered structured reports and safe RFC-4180 CSV exports."""

    DATA_BADGE = "SIMULATED DATA — MEDISENSE AI"

    def __init__(self, state_machine: DoseStateMachine, monitoring: MonitoringEngine) -> None:
        self.sm = state_machine
        self.monitoring = monitoring

    def generate(
        self,
        report_type: str = "daily",
        date_from: Optional[str] = None,
        date_to: Optional[str] = None,
        slot: Optional[int] = None,
        event_type: Optional[str] = None,
    ) -> Dict[str, Any]:
        rtype = report_type.lower() if report_type.lower() in REPORT_TYPES else "complete"
        now = self.sm.clock.now()
        today_str = now.strftime("%Y-%m-%d")

        # Default date range per report type
        if not date_from:
            if rtype == "daily":
                date_from = today_str
            elif rtype == "weekly":
                date_from = (now - timedelta(days=6)).strftime("%Y-%m-%d")
            elif rtype == "monthly":
                date_from = (now - timedelta(days=29)).strftime("%Y-%m-%d")
        if not date_to:
            date_to = today_str

        if rtype == "environment":
            return self._generate_environment(date_from=date_from, date_to=date_to, slot=slot, now=now)

        events = self.sm.events.all_events()
        filtered: List[Dict[str, Any]] = []

        for ev in reversed(events):
            ev_date = str(ev.get("date", ""))
            if date_from and ev_date < date_from:
                continue
            if date_to and ev_date > date_to:
                continue
            if slot is not None and ev.get("slot") != slot:
                continue
            et = str(ev.get("event_type", ""))
            if event_type and event_type.upper() != "ALL" and et.upper() != event_type.upper():
                continue

            if rtype == "missed" and et != STATE_MISSED_DOSE:
                continue
            if rtype == "faults" and et not in (STATE_DISPENSE_FAULT, "DIAGNOSTIC_FAULT_INJECTED"):
                continue
            if rtype == "emergency" and et not in (STATE_EMERGENCY_ACTIVE, "EMERGENCY_RESOLVED"):
                continue

            # Sanitize exported record (never expose internal secrets/IPs)
            filtered.append(
                {
                    "patient_id": self.sm.storage.patient_id,
                    "date": ev_date,
                    "time": ev.get("time", ""),
                    "medicine": ev.get("medicine", "System"),
                    "slot": ev.get("slot") if ev.get("slot") is not None else "-",
                    "event_type": et,
                    "status": "Acknowledged – Ingestion Unverified" if et == STATE_ACKNOWLEDGED else ev.get("status", ""),
                    "message": ev.get("message", ""),
                    "data_origin": "SIMULATED DATA",
                }
            )

        ack_c = sum(1 for e in filtered if e["event_type"] == STATE_ACKNOWLEDGED)
        miss_c = sum(1 for e in filtered if e["event_type"] == STATE_MISSED_DOSE)
        fault_c = sum(1 for e in filtered if e["event_type"] == STATE_DISPENSE_FAULT)
        sos_c = sum(1 for e in filtered if e["event_type"] == STATE_EMERGENCY_ACTIVE)
        elig = ack_c + miss_c
        adh_pct = round((ack_c / elig) * 100) if elig > 0 else None


        return {
            "patient_id": self.sm.storage.patient_id,
            "ok": True,
            "report_type": rtype,
            "title": REPORT_TYPES[rtype],
            "generated_at": now.isoformat(timespec="seconds"),
            "monitoring_period": f"{date_from or 'Start'} to {date_to or today_str}",
            "data_classification": self.DATA_BADGE,
            "formula": self.monitoring.FORMULA_TEXT,
            "disclaimer": "Acknowledgement does not verify ingestion.",
            "summary": {
                "record_count": len(filtered),
                "acknowledged": ack_c,
                "missed": miss_c,
                "faults": fault_c,
                "emergencies": sos_c,
                "eligible_due": elig,
                "adherence_pct": adh_pct,
            },
            "records": filtered,
        }

    def _generate_environment(
        self,
        date_from: Optional[str],
        date_to: str,
        slot: Optional[int],
        now,
    ) -> Dict[str, Any]:
        env = getattr(self.sm, "environment", None)
        records: List[Dict[str, Any]] = []
        env_summary: Dict[str, Any] = {
            "total_samples": 0,
            "valid_samples": 0,
            "missing_or_fault_samples": 0,
            "availability_pct": None,
            "time_outside_limits_sec": 0.0,
            "temp_min_c": None,
            "temp_max_c": None,
            "hum_min_pct": None,
            "hum_max_pct": None,
            "limits_configured": False,
        }
        if env is not None:
            env_summary = env.compute_summary(date_from=date_from, date_to=date_to)
            for row in reversed(env.get_history(limit=0, date_from=date_from, date_to=date_to)):
                valid = bool(row.get("valid"))
                t_val = row.get("temperature_c")
                h_val = row.get("humidity_pct")
                if valid and t_val is not None and h_val is not None:
                    msg = f"Temp {float(t_val):.1f}°C · Humidity {float(h_val):.1f}% RH"
                    if row.get("outside_limits"):
                        msg += " (Outside configured limits)"
                    status = "OUTSIDE LIMITS" if row.get("outside_limits") else row.get("temp_condition", "ONLINE")
                    ev_type = "ENV_READING"
                else:
                    msg = row.get("error") or "No valid sensor measurement — missing/fault sample."
                    status = f"NO DATA · {row.get('sensor_status', 'FAULT')}"
                    ev_type = "ENV_MISSING_DATA"
                records.append({
                    "patient_id": self.sm.storage.patient_id,
                    "date": row.get("date", ""),
                    "time": row.get("time", ""),
                    "medicine": "Chamber (DHT11)",
                    "slot": "-",
                    "event_type": ev_type,
                    "status": status,
                    "message": msg,
                    "temperature_c": t_val if valid else None,
                    "humidity_pct": h_val if valid else None,
                    "sensor_status": row.get("sensor_status", "UNKNOWN"),
                    "valid": valid,
                    "data_origin": "SIMULATED DATA",
                })

        # Include environmental alerts in chronological history
        env_alert_count = 0
        for alert in self.sm.alerts.get_alerts(include_resolved=True, sort_by="newest"):
            a_type = str(alert.get("type", ""))
            if not a_type.startswith("ENV_"):
                continue
            a_date = str(alert.get("created_at", ""))[:10]
            if date_from and a_date < date_from:
                continue
            if date_to and a_date > date_to:
                continue
            if slot is not None and alert.get("slot") != slot:
                continue
            env_alert_count += 1
            records.append({
                "patient_id": self.sm.storage.patient_id,
                "date": a_date,
                "time": str(alert.get("created_at", ""))[11:19],
                "medicine": alert.get("medicine", "Chamber"),
                "slot": alert.get("slot") if alert.get("slot") is not None else "-",
                "event_type": a_type,
                "status": f"{alert.get('priority', 'MEDIUM')} · {alert.get('status', 'NEW')}",
                "message": alert.get("description", ""),
                "temperature_c": alert.get("temperature_c"),
                "humidity_pct": alert.get("humidity_pct"),
                "sensor_status": "ALERT",
                "valid": False,
                "data_origin": "SIMULATED DATA",
            })

        records.sort(key=lambda r: (r["date"], r["time"]), reverse=True)
        return {
            "patient_id": self.sm.storage.patient_id,
            "ok": True,
            "report_type": "environment",
            "title": REPORT_TYPES["environment"],
            "generated_at": now.isoformat(timespec="seconds"),
            "monitoring_period": f"{date_from or 'Start'} to {date_to}",
            "data_classification": self.DATA_BADGE,
            "formula": "Availability % = (Valid sensor samples / Total recorded samples) × 100",
            "disclaimer": "Software-simulated DHT11 readings. Missing/fault data are never fabricated or treated as normal.",
            "summary": {
                "record_count": len(records),
                "acknowledged": 0,
                "missed": 0,
                "faults": env_summary["missing_or_fault_samples"],
                "emergencies": 0,
                "eligible_due": 0,
                "adherence_pct": None,
                "env_alert_count": env_alert_count,
                **env_summary,
            },
            "records": records,
        }

    def to_csv(
        self,
        report_type: str = "daily",
        date_from: Optional[str] = None,
        date_to: Optional[str] = None,
        slot: Optional[int] = None,
        event_type: Optional[str] = None,
    ) -> str:
        report = self.generate(
            report_type=report_type,
            date_from=date_from,
            date_to=date_to,
            slot=slot,
            event_type=event_type,
        )
        buf = io.StringIO()
        writer = csv.writer(buf)
        writer.writerow(["# MediSense AI Report", report["title"]])
        writer.writerow(["# Patient", self.sm.storage.patient_id])
        writer.writerow(["# Classification", report["data_classification"]])
        writer.writerow(["# Generated At", report["generated_at"]])
        writer.writerow(["# Monitoring Period", report["monitoring_period"]])
        if report["report_type"] == "environment":
            s = report["summary"]
            writer.writerow(["# Sensor Availability %", s.get("availability_pct") if s.get("availability_pct") is not None else "N/A"])
            writer.writerow(["# Time Outside Limits (sec)", s.get("time_outside_limits_sec", 0)])
            writer.writerow(["# Valid / Missing Samples", f"{s.get('valid_samples', 0)} / {s.get('missing_or_fault_samples', 0)}"])
            writer.writerow(["# Disclaimer", report["disclaimer"]])
            writer.writerow([])
            writer.writerow(["Date", "Time", "Component", "Slot", "Event Type", "Temperature (C)", "Humidity (%)", "Sensor Status", "Status", "Details", "Data Origin"])
        else:
            writer.writerow(["# Adherence Formula", report["formula"]])
            writer.writerow([])
            writer.writerow(["Date", "Time", "Medicine", "Compartment", "Event Type", "Status", "Details", "Data Origin"])

        def safe_cell(value):
            if isinstance(value, str) and value.lstrip().startswith(("=", "+", "-", "@")) and value != "-":
                return "'" + value
            return value

        for row in report["records"]:
            if report["report_type"] == "environment":
                writer.writerow([
                    row["date"],
                    row["time"],
                    safe_cell(row["medicine"]),
                    row["slot"],
                    row["event_type"],
                    "" if row.get("temperature_c") is None else row["temperature_c"],
                    "" if row.get("humidity_pct") is None else row["humidity_pct"],
                    row.get("sensor_status", ""),
                    safe_cell(row["status"]),
                    safe_cell(row["message"]),
                    row["data_origin"],
                ])
            else:
                writer.writerow([
                    row["date"],
                    row["time"],
                    safe_cell(row["medicine"]),
                    row["slot"],
                    row["event_type"],
                    safe_cell(row["status"]),
                    safe_cell(row["message"]),
                    row["data_origin"],
                ])
        return buf.getvalue()
