"""Background Software RTC Scheduler Engine integrated with VirtualClock."""

from __future__ import annotations

import asyncio
import logging
from datetime import datetime, timedelta
from typing import Awaitable, Callable, Optional

from backend.state_machine import DoseStateMachine

logger = logging.getLogger(__name__)


class RTCScheduler:
    """Checks enabled medication schedules and state timeouts against VirtualClock."""

    def __init__(
        self,
        state_machine: DoseStateMachine,
        on_state_change: Callable[[], Awaitable[None]],
        tick_interval: float = 0.5,
    ) -> None:
        self.sm = state_machine
        self._on_state_change = on_state_change
        self.tick_interval = tick_interval
        self._task: Optional[asyncio.Task[None]] = None
        self._running = False
        self._last_checked_dt: Optional[datetime] = None

    def start(self) -> None:
        if self._task is not None and not self._task.done():
            return
        self._running = True
        self._last_checked_dt = self.sm.clock.now()
        self._task = asyncio.create_task(self._run_loop(), name="medisense-rtc-scheduler")
        logger.info("RTC scheduler started (interval=%.1fs).", self.tick_interval)

    async def stop(self) -> None:
        self._running = False
        if self._task is not None:
            self._task.cancel()
            try:
                await self._task
            except asyncio.CancelledError:
                pass
            self._task = None
        logger.info("RTC scheduler stopped.")

    async def check_once(self, now: Optional[datetime] = None) -> bool:
        """Evaluates due schedules and active timeouts once at `now` (or VirtualClock.now())."""
        current = now or self.sm.clock.now()
        changed = False

        if await self.sm.process_timeouts(current.timestamp()):
            changed = True

        hhmm = current.strftime("%H:%M")
        date_key = current.strftime("%Y-%m-%d")

        for sched in list(self.sm.schedules):
            if not sched.get("enabled"):
                continue
            if hhmm not in sched["times"]:
                continue
            slot = int(sched["slot"])
            dedupe_key = f"{date_key}_{hhmm}"
            if (slot, dedupe_key) in self.sm.occurrences:
                continue
            res = await self.sm.trigger_dose(
                slot=slot,
                source="SCHEDULE",
                schedule_key=dedupe_key,
                timestamp=current,
            )
            self.sm.sync_stock_alert(slot)
            if res.get("ok") or res.get("changed"):
                changed = True

        self._last_checked_dt = current
        return changed

    async def advance_and_evaluate(self, before: datetime, after: datetime) -> bool:
        """Evaluates timeouts and crossed schedules cleanly when virtual time jumps forward."""
        changed = False
        # Find due schedules crossed in (before, after] without duplicating any slot/minute
        delta_sec = (after - before).total_seconds()
        if delta_sec <= 0:
            return changed

        days_span = (after.date() - before.date()).days
        candidates: list[tuple[datetime, dict]] = []
        base_day = before.replace(hour=0, minute=0, second=0, microsecond=0)

        for day_offset in range(0, days_span + 1):
            day_dt = base_day + timedelta(days=day_offset)
            for sched in list(self.sm.schedules):
                if not sched.get("enabled"):
                    continue
                for time in sched["times"]:
                    hh, mm = map(int, time.split(":"))
                    fire_dt = day_dt.replace(hour=hh, minute=mm)
                    if before < fire_dt <= after:
                        candidates.append((fire_dt, sched))

        candidates.sort(key=lambda item: (item[0], int(item[1]["slot"])))
        for fire_dt, sched in candidates:
            # Resolve prior timeouts before triggering the next slot
            if await self.sm.process_timeouts(fire_dt.timestamp()):
                changed = True
            slot = int(sched["slot"])
            dedupe_key = fire_dt.strftime("%Y-%m-%d_%H:%M")
            if (slot, dedupe_key) in self.sm.occurrences:
                continue
            res = await self.sm.trigger_dose(
                slot=slot,
                source="SCHEDULE",
                schedule_key=dedupe_key,
                timestamp=fire_dt,
            )
            self.sm.sync_stock_alert(slot)
            if res.get("ok") or res.get("changed"):
                changed = True

        if await self.sm.process_timeouts(after.timestamp()):
            changed = True

        self._last_checked_dt = after
        return changed

    def rebase(self) -> None:
        self._last_checked_dt = self.sm.clock.now()

    async def _run_loop(self) -> None:
        while self._running:
            try:
                changed = False
                if not self.sm.clock.paused:
                    current = self.sm.clock.now()
                    prev = self._last_checked_dt or current
                    if (current - prev).total_seconds() > 55:
                        changed = await self.advance_and_evaluate(prev, current)
                    else:
                        changed = await self.check_once(current)
                env = getattr(self.sm, "environment", None)
                if env is not None and env.maybe_sample():
                    changed = True
                if changed:
                    await self._on_state_change()
            except asyncio.CancelledError:
                raise
            except Exception:
                logger.exception("Error inside RTC scheduler tick.")
            await asyncio.sleep(self.tick_interval)
