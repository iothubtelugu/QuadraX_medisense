"""Explainable Rule-Based Adherence Intelligence Engine for MediSense AI 2.0.

No pre-trained ML model is claimed. Every insight cites supporting logged events,
monitoring period, plain-English explanation, and a non-clinical caregiver review action.
"""

from __future__ import annotations

import re
from datetime import datetime, timedelta
from typing import Any, Dict, List, Optional

from backend.state_machine import (
    STATE_ACKNOWLEDGED,
    STATE_DISPENSE_FAULT,
    STATE_MISSED_DOSE,
    DoseStateMachine,
)

ACK_DELAY_RE = re.compile(r"ack delay:\s*(\d+)s", re.IGNORECASE)


class MonitoringEngine:
    """Deterministic, explainable adherence analytics derived strictly from stored events."""

    FORMULA_TEXT = "Adherence % = (Acknowledged eligible doses / Eligible due doses) × 100"
    ELIGIBILITY_RULE = (
        "Eligible due doses = Completed outcomes (Acknowledged + Missed). "
        "Pending and future scheduled doses are excluded. Acknowledgement never verifies ingestion."
    )

    def __init__(self, state_machine: DoseStateMachine) -> None:
        self.sm = state_machine

    def _extract_ack_delay(self, event: Dict[str, Any]) -> Optional[int]:
        msg = str(event.get("message", ""))
        m = ACK_DELAY_RE.search(msg)
        return int(m.group(1)) if m else None

    def compute_metrics(self) -> Dict[str, Any]:
        now = self.sm.clock.now()
        today_str = now.strftime("%Y-%m-%d")
        events = self.sm.events.all_events()
        rem_timeout = int(self.sm.settings.get("reminder_timeout_sec", 15))
        delay_threshold_sec = max(8, int(rem_timeout * 0.5))

        enabled_slots = [s for s in self.sm.schedules if s.get("enabled")]
        # Associate a scheduled occurrence with its outcome, even after a later dose.
        by_episode = {}
        outcomes = {}
        for ev in events:
            key = ev.get("schedule_key", "")
            episode = ev.get("episode_id")
            if key.startswith(today_str + "_"):
                pair = (ev["slot"], key[-5:])
                outcomes[pair] = ev["event_type"]
                if episode:
                    by_episode[episode] = pair
            if episode in by_episode and ev["event_type"] in (
                "DISPENSED", "PASSAGE_DETECTED", STATE_ACKNOWLEDGED,
                STATE_MISSED_DOSE, STATE_DISPENSE_FAULT
            ):
                outcomes[by_episode[episode]] = ev["event_type"]
        daily_plan = []
        for sched in self.sm.schedules:
            slot = sched["slot"]
            for time in sched["times"]:
                state = outcomes.get((slot, time), "SCHEDULED")
                if state == "SCHEDULED" and (slot, f"{today_str}_{time}") in self.sm.occurrences:
                    state = "BLOCKED"
                daily_plan.append({"slot": slot, "time": time, "medicine": sched["medicine"],
                                   "tablets_per_dose": sched["quantities"][time],
                                   "state": state if sched["enabled"] else "DISABLED"})
        daily_plan.sort(key=lambda item: (item["time"], item["slot"]))
        total_scheduled = sum(len(s["times"]) for s in enabled_slots)

        ack_live = sum(1 for s in self.sm.slot_states.values() if s["state"] == STATE_ACKNOWLEDGED)
        missed_live = sum(1 for s in self.sm.slot_states.values() if s["state"] == STATE_MISSED_DOSE)
        fault_live = sum(1 for s in self.sm.slot_states.values() if s["state"] == STATE_DISPENSE_FAULT)
        pending_live = sum(row["state"] in ("SCHEDULED", "REMINDER_ACTIVE", "DISPENSED", "PASSAGE_DETECTED")
                           for row in daily_plan)

        # Window statistics relative to VirtualClock.now()
        today_stats = self._window_stats(events, start_dt=now.replace(hour=0, minute=0, second=0, microsecond=0), end_dt=now, days=1)
        week_start = (now - timedelta(days=6)).replace(hour=0, minute=0, second=0, microsecond=0)
        week_stats = self._window_stats(events, start_dt=week_start, end_dt=now, days=7)
        prev_week_start = (now - timedelta(days=13)).replace(hour=0, minute=0, second=0, microsecond=0)
        prev_week_end = week_start - timedelta(seconds=1)
        prev_week_stats = self._window_stats(events, start_dt=prev_week_start, end_dt=prev_week_end, days=7)
        month_start = (now - timedelta(days=29)).replace(hour=0, minute=0, second=0, microsecond=0)
        month_stats = self._window_stats(events, start_dt=month_start, end_dt=now, days=30)

        # 7-day series & 14-day interactive adherence calendar
        daily_series = self._build_daily_series(events, now, days=7)
        calendar_14d = self._build_daily_series(events, now, days=14)
        weekly_trend = self._build_weekly_trend(events, now, weeks=4)

        # Compartment-wise statistics (last 30 days)
        compartment_stats: List[Dict[str, Any]] = []
        month_cutoff = month_start.strftime("%Y-%m-%d")
        month_events = [e for e in events if month_cutoff <= str(e.get("date", "")) <= today_str]
        delayed_ack_events: List[Dict[str, Any]] = []

        for sched in self.sm.schedules:
            slot = int(sched["slot"])
            s_evs = [e for e in month_events if e.get("slot") == slot]
            s_ack = [e for e in s_evs if e.get("event_type") == STATE_ACKNOWLEDGED]
            s_miss = [e for e in s_evs if e.get("event_type") == STATE_MISSED_DOSE]
            s_fault = [e for e in s_evs if e.get("event_type") == STATE_DISPENSE_FAULT]
            delays = [d for e in s_ack if (d := self._extract_ack_delay(e)) is not None]
            for e in s_ack:
                d = self._extract_ack_delay(e)
                if d is not None and d >= delay_threshold_sec:
                    delayed_ack_events.append({**e, "ack_delay_sec": d})
            denom = len(s_ack) + len(s_miss)
            compartment_stats.append(
                {
                    "slot": slot,
                    "medicine": sched["medicine"],
                    "time": ", ".join(sched["times"]),
                    "acknowledged": len(s_ack),
                    "missed": len(s_miss),
                    "faults": len(s_fault),
                    "eligible_due": denom,
                    "adherence_pct": round((len(s_ack) / denom) * 100) if denom > 0 else None,
                    "avg_ack_delay_sec": round(sum(delays) / len(delays), 1) if delays else None,
                }
            )

        # Schedule completion today
        completed_today_slots = sum(
            1 for s in daily_plan if s["state"] in (STATE_ACKNOWLEDGED, STATE_MISSED_DOSE)
        )
        schedule_completion_pct = round((completed_today_slots / total_scheduled) * 100) if total_scheduled > 0 else 0

        # Week-over-week adherence comparison
        week_delta_pct = None
        if week_stats["adherence_pct"] is not None and prev_week_stats["adherence_pct"] is not None:
            week_delta_pct = week_stats["adherence_pct"] - prev_week_stats["adherence_pct"]

        # Explainable Rule-Based Insights (structured objects + plain-string backwards compatibility)
        explainable_insights: List[Dict[str, Any]] = []

        if week_stats["missed"] >= 2:
            explainable_insights.append(
                {
                    "condition": "Repeated missed-dose events detected",
                    "severity": "high",
                    "period": f"Last 7 days ({week_start.strftime('%Y-%m-%d')} to {today_str})",
                    "supporting_events": f"{week_stats['missed']} missed-dose event(s) logged out of {week_stats['total_outcomes']} eligible dose(s).",
                    "explanation": "Multiple doses were not acknowledged within the configured timeout window.",
                    "suggested_review_action": "Review reminder volume/timing with the patient and check schedule convenience. Do not double-dose.",
                }
            )
        elif today_stats["missed"] == 1:
            explainable_insights.append(
                {
                    "condition": "Missed-dose event recorded today",
                    "severity": "medium",
                    "period": f"Today ({today_str})",
                    "supporting_events": f"1 missed-dose event logged on {today_str}.",
                    "explanation": "A scheduled dose passed into the tray but was not acknowledged before timeout.",
                    "suggested_review_action": "Check in with the patient. Never recommend an automatic replacement dose.",
                }
            )

        if len(delayed_ack_events) >= 2:
            explainable_insights.append(
                {
                    "condition": "Frequent acknowledgement delays observed",
                    "severity": "medium",
                    "period": f"Last 30 days ({month_cutoff} to {today_str})",
                    "supporting_events": f"{len(delayed_ack_events)} dose(s) took ≥ {delay_threshold_sec}s to acknowledge after IR passage.",
                    "explanation": "Patient consistently acknowledged doses close to the timeout limit.",
                    "suggested_review_action": "Consider extending Reminder/ACK Timeout or enabling Large Font & Audio alerts.",
                }
            )

        if week_stats["faults"] >= 2:
            explainable_insights.append(
                {
                    "condition": "Repeated dispensing faults recorded",
                    "severity": "high",
                    "period": f"Last 7 days ({week_start.strftime('%Y-%m-%d')} to {today_str})",
                    "supporting_events": f"{week_stats['faults']} dispensing fault(s) recorded in the last 7 days.",
                    "explanation": "Multiple dispense attempts failed IR passage verification or experienced simulated jams.",
                    "suggested_review_action": "Inspect the affected compartment gate and IR sensor status in the Diagnostics Centre.",
                }
            )
        elif week_stats["faults"] == 1:
            explainable_insights.append(
                {
                    "condition": "Dispensing fault recorded",
                    "severity": "medium",
                    "period": f"Last 7 days ({week_start.strftime('%Y-%m-%d')} to {today_str})",
                    "supporting_events": "1 dispensing fault logged in the last 7 days.",
                    "explanation": "An automated dispense did not confirm tablet passage before timeout.",
                    "suggested_review_action": "Verify slot readiness in Diagnostics before resuming normal schedule.",
                }
            )

        if week_delta_pct is not None and week_delta_pct <= -10:
            explainable_insights.append(
                {
                    "condition": "Adherence decreased compared with the previous week",
                    "severity": "medium",
                    "period": f"7-day comparison vs prior 7 days",
                    "supporting_events": f"Current week {week_stats['adherence_pct']}% vs previous week {prev_week_stats['adherence_pct']}% ({week_delta_pct:+d}%).",
                    "explanation": "Acknowledged dose ratio dropped by at least 10 percentage points week-over-week.",
                    "suggested_review_action": "Review daily adherence calendar with the patient to spot difficult time windows.",
                }
            )

        # Patient Attention Indicator (documented deterministic rules)
        attention_level = "NORMAL"
        attention_reason = "No concerning patterns detected in logged events."
        if (
            self.sm.emergency_active
            or week_stats["missed"] >= 2
            or week_stats["faults"] >= 2
            or (week_stats["adherence_pct"] is not None and week_stats["adherence_pct"] < 70)
        ):
            attention_level = "ATTENTION_RECOMMENDED"
            reasons = []
            if self.sm.emergency_active:
                reasons.append("Active SOS")
            if week_stats["missed"] >= 2:
                reasons.append(f"{week_stats['missed']} missed doses")
            if week_stats["faults"] >= 2:
                reasons.append(f"{week_stats['faults']} dispensing faults")
            if week_stats["adherence_pct"] is not None and week_stats["adherence_pct"] < 70:
                reasons.append(f"{week_stats['adherence_pct']}% adherence")
            attention_reason = " · ".join(reasons) + " · Last 7 days"
            explainable_insights.append(
                {
                    "condition": "Caregiver attention recommended",
                    "severity": "high",
                    "period": f"Last 7 days ({week_start.strftime('%Y-%m-%d')} to {today_str})",
                    "supporting_events": f"Missed: {week_stats['missed']}, Faults: {week_stats['faults']}, Weekly Adherence: {week_stats['adherence_pct'] if week_stats['adherence_pct'] is not None else 'N/A'}%.",
                    "explanation": "One or more deterministic safety thresholds were crossed (non-clinical rule indicator).",
                    "suggested_review_action": "Review Alert Centre and Event History; contact patient to confirm routine support.",
                }
            )
        elif today_stats["missed"] == 1 or week_stats["faults"] == 1 or len(delayed_ack_events) >= 2:
            attention_level = "WATCH"
            attention_reason = " · ".join(filter(None, [
                "One missed dose today" if today_stats["missed"] == 1 else "",
                "One dispensing fault in 7 days" if week_stats["faults"] == 1 else "",
                "Repeated delays in 30 days" if len(delayed_ack_events) >= 2 else "",
            ]))

        if not explainable_insights:
            if today_stats["acknowledged"] > 0:
                explainable_insights.append(
                    {
                        "condition": "Medication routine on track",
                        "severity": "info",
                        "period": f"Today ({today_str})",
                        "supporting_events": f"{today_stats['acknowledged']} eligible dose(s) acknowledged today (ingestion unverified).",
                        "explanation": "All completed doses today were acknowledged within timeout with zero faults.",
                        "suggested_review_action": "Continue regular monitoring.",
                    }
                )
            else:
                explainable_insights.append(
                    {
                        "condition": "Monitoring ready — awaiting dose outcomes",
                        "severity": "info",
                        "period": f"Today ({today_str})",
                        "supporting_events": "0 completed dose outcomes logged today.",
                        "explanation": "Pending and future scheduled doses are excluded until dispensed and resolved.",
                        "suggested_review_action": "Run a Judge Demo Scenario or dispense a compartment to generate live analytics.",
                    }
                )

        # Backwards-compatible simple insight strings
        simple_insights = [f"{item['condition']}: {item['explanation']}" for item in explainable_insights]

        missed_history = [
            e for e in reversed(events) if e.get("event_type") in (STATE_MISSED_DOSE, STATE_DISPENSE_FAULT)
        ][:25]

        return {
            "date": today_str,
            "engine_type": "Explainable Rule-Based Engine (No Pre-Trained ML)",
            "formula": self.FORMULA_TEXT,
            "eligibility_rule": self.ELIGIBILITY_RULE,
            "daily_plan": daily_plan,
            "total_scheduled": total_scheduled,
            "acknowledged": max(ack_live, today_stats["acknowledged"]),
            "acknowledged_live": ack_live,
            "pending": pending_live,
            "missed": max(missed_live, today_stats["missed"]),
            "faults": max(fault_live, today_stats["faults"]),
            "schedule_completion_pct": schedule_completion_pct,
            "today_adherence_pct": today_stats["adherence_pct"],
            "daily_adherence": today_stats,
            "weekly_adherence": week_stats,
            "previous_week_adherence": prev_week_stats,
            "week_delta_pct": week_delta_pct,
            "monthly_adherence": month_stats,
            "delayed_ack_count": len(delayed_ack_events),
            "delay_threshold_sec": delay_threshold_sec,
            "compartment_stats": compartment_stats,
            "daily_series": daily_series,
            "calendar_14d": calendar_14d,
            "weekly_trend": weekly_trend,
            "missed_history": missed_history,
            "insights": simple_insights,
            "explainable_insights": explainable_insights,
            "attention_indicator": {
                "level": attention_level,
                "reason": attention_reason,
                "rules_doc": "ATTENTION_RECOMMENDED if SOS active, ≥2 missed/faults in 7d, or 7d adherence <70%; WATCH if 1 missed/fault or ≥2 delayed ACKs; otherwise NORMAL.",
            },
        }

    def _window_stats(self, events: List[Dict[str, Any]], start_dt: datetime, end_dt: datetime, days: int) -> Dict[str, Any]:
        start_str = start_dt.strftime("%Y-%m-%d")
        end_str = end_dt.strftime("%Y-%m-%d")
        subset = [e for e in events if start_str <= str(e.get("date", "")) <= end_str]
        ack = sum(1 for e in subset if e.get("event_type") == STATE_ACKNOWLEDGED)
        miss = sum(1 for e in subset if e.get("event_type") == STATE_MISSED_DOSE)
        fault = sum(1 for e in subset if e.get("event_type") == STATE_DISPENSE_FAULT)
        denom = ack + miss
        pct = round((ack / denom) * 100) if denom > 0 else None
        return {
            "days": days,
            "period": f"{start_str} to {end_str}",
            "acknowledged": ack,
            "missed": miss,
            "faults": fault,
            "total_outcomes": denom,
            "adherence_pct": pct,
        }

    def _build_daily_series(self, events: List[Dict[str, Any]], now: datetime, days: int) -> List[Dict[str, Any]]:
        series: List[Dict[str, Any]] = []
        for offset in range(days - 1, -1, -1):
            dt = now - timedelta(days=offset)
            d = dt.strftime("%Y-%m-%d")
            d_events = [e for e in events if e.get("date") == d]
            d_ack = sum(1 for e in d_events if e.get("event_type") == STATE_ACKNOWLEDGED)
            d_miss = sum(1 for e in d_events if e.get("event_type") == STATE_MISSED_DOSE)
            d_fault = sum(1 for e in d_events if e.get("event_type") == STATE_DISPENSE_FAULT)
            denom = d_ack + d_miss
            pct = round((d_ack / denom) * 100) if denom > 0 else None
            series.append(
                {
                    "date": d,
                    "day_num": dt.strftime("%d"),
                    "label": dt.strftime("%a"),
                    "acknowledged": d_ack,
                    "missed": d_miss,
                    "faults": d_fault,
                    "eligible_due": denom,
                    "adherence_pct": pct,
                }
            )
        return series

    def _build_weekly_trend(self, events: List[Dict[str, Any]], now: datetime, weeks: int = 4) -> List[Dict[str, Any]]:
        trend: List[Dict[str, Any]] = []
        for w in range(weeks - 1, -1, -1):
            end_dt = now - timedelta(days=w * 7)
            start_dt = end_dt - timedelta(days=6)
            st = self._window_stats(events, start_dt=start_dt, end_dt=end_dt, days=7)
            trend.append(
                {
                    "label": f"W-{w}" if w > 0 else "This Wk",
                    "period": st["period"],
                    "acknowledged": st["acknowledged"],
                    "missed": st["missed"],
                    "adherence_pct": st["adherence_pct"],
                }
            )
        return trend
