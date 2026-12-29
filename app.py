"""MediSense AI 3.0 — FastAPI Backend, Reliability Centre, Demo Access & Digital Twin Server."""

from __future__ import annotations

import asyncio
import io
import logging
import re
from contextlib import asynccontextmanager
from datetime import date
from typing import Any, Dict, List, Optional

import qrcode
import qrcode.image.svg
from fastapi import FastAPI, Request, HTTPException, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field, field_validator

from backend.alert_manager import AlertManager
from backend.auth import DemoAuthManager
from backend.patient_manager import Directory, install, tft
from backend.meal_scheduler import timeline
from backend.demo_scenarios import DemoScenarioEngine
from backend.diagnostics import DiagnosticsEngine
from backend.environment import SimulationRequestModel, VirtualDHT11Engine
from backend.event_manager import EventManager
from backend.hardware_adapter import HardwareAdapter
from backend.monitoring import MonitoringEngine
from backend.reliability import ReliabilityManager
from backend.replay import EventReplayEngine
from backend.reports import REPORT_TYPES, ReportGenerator
from backend.scheduler import RTCScheduler
from backend.state_machine import ACTIVE_IN_FLIGHT_STATES, DoseStateMachine
from backend.storage import StorageManager
from backend.virtual_clock import VirtualClock
from backend.websocket_manager import WebSocketManager
from config import CAPACITY, DATA_DIR, SERVER_PORT, STATIC_DIR, get_local_ip

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
logger = logging.getLogger("medisense")

TIME_RE = re.compile(r"^([01][0-9]|2[0-3]):[0-5][0-9]$")


# ---------------------------------------------------------------------------
# Pydantic Request Models
# ---------------------------------------------------------------------------
class ScheduleItemModel(BaseModel):
    slot: int = Field(..., ge=1, le=4)
    medicine: str = Field(..., min_length=1, max_length=40)
    time: str | None = None
    times: List[str] | None = Field(default=None, min_length=1, max_length=1440)
    quantities: Dict[str, Any] | None = None
    tablets_per_dose: int | None = Field(default=None, strict=True, ge=1, le=CAPACITY)
    enabled: bool = True

    @field_validator("times", "tablets_per_dose", "quantities")
    @classmethod
    def reject_null(cls, value):
        if value is None:
            raise ValueError("Supply valid times and tablets per dose.")
        return value

    @field_validator("medicine")
    @classmethod
    def validate_name(cls, value: str) -> str:
        if not value.strip() or not value.isprintable():
            raise ValueError("Enter a medicine name without control characters.")
        return value.strip()

    @field_validator("time")
    @classmethod
    def validate_time(cls, value: str) -> str:
        val = (value or "").strip()
        if not TIME_RE.match(val):
            raise ValueError("Time must be in 24-hour HH:MM format (e.g. 09:00).")
        return val


class BulkScheduleRequest(BaseModel):
    schedules: List[ScheduleItemModel] = Field(min_length=1, max_length=4)

    @field_validator("schedules")
    @classmethod
    def unique_slots(cls, items):
        if len({item.slot for item in items}) != len(items):
            raise ValueError("Each compartment can only be edited once per request.")
        return items


class SlotRequest(BaseModel):
    slot: Optional[int] = Field(default=None, ge=1, le=4)
    source: Optional[str] = None


class TriggerRequest(BaseModel):
    slot: int = Field(..., ge=1, le=4)


class ThresholdRequest(BaseModel):
    slot: int = Field(strict=True, ge=1, le=4)
    threshold: int = Field(strict=True, ge=0, lt=CAPACITY)
    expected: int = Field(strict=True, ge=0, lt=CAPACITY)


class RefillRequest(BaseModel):
    slot: int = Field(strict=True, ge=1, le=4)
    quantity: int = Field(strict=True, ge=1)
    expected: int = Field(strict=True, ge=0)
    medicine: str = Field(min_length=1, max_length=40)


class ResolveRequest(BaseModel):
    alert_id: Optional[str] = None
    type: Optional[str] = None
    slot: Optional[int] = Field(default=None, ge=1, le=4)
    notes: str = ""


class AlertTransitionRequest(BaseModel):
    status: str  # VIEWED, ACKNOWLEDGED, RESOLVED
    notes: str = ""


class SettingsUpdateRequest(BaseModel):
    reminder_timeout_sec: Optional[int] = Field(default=None, ge=5, le=300)
    dispensing_timeout_sec: Optional[int] = Field(default=None, ge=3, le=120)
    buzzer_enabled: Optional[bool] = None
    led_enabled: Optional[bool] = None
    demo_mode: Optional[bool] = None
    operating_mode: Optional[str] = None
    esp32_base_url: Optional[str] = None
    language: Optional[str] = None
    large_font: Optional[bool] = None
    high_contrast: Optional[bool] = None
    audio_notifications: Optional[bool] = None
    visual_notifications: Optional[bool] = None

    @field_validator("operating_mode")
    @classmethod
    def validate_mode(cls, value: Optional[str]) -> Optional[str]:
        if value is None:
            return None
        val = value.upper()
        if val != "SIMULATION":
            raise ValueError("This application runs in software simulation mode.")
        return val

    @field_validator("language")
    @classmethod
    def validate_lang(cls, value: Optional[str]) -> Optional[str]:
        if value is None:
            return None
        val = value.lower()
        if val not in ("en", "te"):
            raise ValueError("language must be 'en' or 'te'.")
        return val


class HardwareEventRequest(BaseModel):
    event: str
    slot: Optional[int] = Field(default=None, ge=1, le=4)
    rtc_time: Optional[str] = None
    message: Optional[str] = None


class ClockControlRequest(BaseModel):
    action: str  # speed, pause, resume, advance, next_dose, reset
    speed: Optional[int] = None
    seconds: Optional[float] = Field(default=None, ge=0, le=604800)


class ScenarioActionRequest(BaseModel):
    action: str  # start, pause, resume, reset
    scenario_id: Optional[str] = None
    fast: bool = False


class FaultInjectionRequest(BaseModel):
    action: str  # inject, clear, clear_all
    fault_type: Optional[str] = None
    slot: Optional[int] = Field(default=None, ge=1, le=4)


class LoginRequest(BaseModel):
    username: str = Field(..., min_length=1, max_length=40)
    pin: str = Field(..., min_length=4, max_length=4)


class BackupCreateRequest(BaseModel):
    label: str = "manual"


class BackupRestoreRequest(BaseModel):
    backup_id: str = Field(..., min_length=3, max_length=80)


def _compute_next_medication(sm: DoseStateMachine, clock_snap: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    timeline = [item for item in clock_snap.get("upcoming_timeline", []) if item.get("enabled")]
    # Prefer any currently active in-flight slot first
    for sched in sm.schedules:
        slot = int(sched["slot"])
        st = sm.slot_states[slot]
        if st["state"] in ("REMINDER_ACTIVE", "DISPENSED", "PASSAGE_DETECTED"):
            return {
                "slot": slot,
                "medicine": sched["medicine"],
                "time": st.get("dose_time") or sched["time"],
                "tablets_per_dose": st["dose_quantity"],
                "in_minutes": 0,
                "countdown_label": "Due Now",
                "state": st["state"],
                "status_label": st["status_label"],
                "reminder_status": "ACTIVE",
            }
    if not timeline:
        return None
    nxt = timeline[0]
    slot = int(nxt["slot"])
    st = sm.slot_states[slot]
    insufficient = sm.inventory(slot)["insufficient"]
    mins = int(nxt["in_minutes"])
    hrs, rem = divmod(mins, 60)
    countdown = f"In {hrs}h {rem}m" if hrs > 0 else f"In {rem}m"
    if nxt.get("is_tomorrow"):
        countdown = f"Tomorrow · {countdown}"
    return {
        "slot": slot,
        "medicine": nxt["medicine"],
        "time": nxt["time"],
        "tablets_per_dose": nxt["tablets_per_dose"],
        "in_minutes": mins,
        "countdown_label": countdown,
        "state": st["state"],
        "status_label": "Fault – review required" if st["retry_blocked"] else "Refill required" if insufficient else "Scheduled",
        "reminder_status": "HALTED" if st["retry_blocked"] or insufficient else "ARMED",
    }


def build_state_payload(
    sm: DoseStateMachine,
    monitoring: MonitoringEngine,
    ws_manager: WebSocketManager,
    scenarios: DemoScenarioEngine,
    replay_engine: EventReplayEngine,
    reliability: ReliabilityManager,
    scheduler: RTCScheduler,
    auth_manager: DemoAuthManager,
) -> Dict[str, Any]:
    local_ip = get_local_ip()
    dashboard_url = f"http://{local_ip}:{SERVER_PORT}/dashboard"
    device_url = f"http://{local_ip}:{SERVER_PORT}/device"

    clock_snap = sm.clock.snapshot(sm.schedules, sm.occurrences)
    upcoming = {}
    for row in clock_snap["upcoming_timeline"]:
        upcoming.setdefault(row["slot"], row)
    slots_list = []
    for sched in sm.schedules:
        slot = sched["slot"]
        live = sm.slot_states[slot]
        inventory, forecast = sm.supply_plan(upcoming[slot], clock_snap["simulated_date"])
        quantity = (live["dose_quantity"] if live["state"] in ACTIVE_IN_FLIGHT_STATES
                    else inventory["next_quantity"])
        slots_list.append({**sched, **live, "tablets_per_dose": quantity,
                           "inventory": inventory, "forecast": forecast})

    hw_snap = sm.hardware.snapshot()
    hw_snap["lcd_unavailable"] = sm.diagnostics.has_fault("LCD_UNAVAILABLE")
    hw_snap["buzzer_failed"] = sm.diagnostics.has_fault("BUZZER_FAILURE")
    hw_snap["controller_offline"] = sm.diagnostics.has_fault("CONTROLLER_OFFLINE")
    hw_snap["ws_simulated_disconnected"] = sm.diagnostics.ws_simulated_disconnected

    diag = sm.diagnostics.build_snapshot(sm, ws_manager)
    reliability.mark_sync()

    return {
        "ok": True,
        "version": "2.1",
        "server_time": clock_snap["simulated_iso"],
        "server_clock_hm": clock_snap["simulated_time"],
        "server_date": clock_snap["simulated_date"],
        "virtual_clock": clock_snap,
        "local_ip": local_ip,
        "port": SERVER_PORT,
        "device_url": device_url,
        "dashboard_url": dashboard_url,
        "connected_clients": ws_manager.client_count,
        "system_status": sm.overall_system_status(),
        "emergency_active": sm.emergency_active,
        "emergency_started_at": sm.emergency_started_at,
        "patient_profile": {
            "name": "Demo Patient (Simulated)",
            "patient_id": "DEMO-PT-2026",
            "monitoring_status": "ACTIVE",
            "connection_status": "SIMULATED DISCONNECT" if hw_snap["ws_simulated_disconnected"] else "LOCAL WI-FI SYNCED",
            "synthetic_notice": "Synthetic demonstration profile — no personal patient data stored.",
        },
        "next_medication": _compute_next_medication(sm, clock_snap),
        "schedules": sm.schedules,
        "slots": slots_list,
        "hardware": hw_snap,
        "settings": sm.get_settings(),
        "alerts": sm.alerts.get_alerts(include_resolved=False, sort_by="priority"),
        "alert_history": sm.alerts.get_alerts(include_resolved=True, sort_by="newest")[:80],
        "alert_stats": sm.alerts.stats(),
        "metrics": monitoring.compute_metrics(),
        "diagnostics": diag,
        "environment": sm.environment.snapshot() if getattr(sm, "environment", None) is not None else None,
        "demo_scenarios": scenarios.snapshot(),
        "replay_episodes": replay_engine.list_episodes(limit=25),
        "events": sm.events.get_events(limit=150),
        "system_health": reliability.health_snapshot(sm, scheduler, ws_manager, diag),
        "auth_session": auth_manager.status(),
    }


def create_unit(data_dir, directory, patient_id) -> FastAPI:
    storage = StorageManager(data_dir=data_dir, patient_id=patient_id)
    clock = VirtualClock()
    events = EventManager(storage=storage, clock=clock)
    alert_manager = AlertManager(storage=storage, clock=clock)
    diagnostics = DiagnosticsEngine(clock=clock)
    reliability = ReliabilityManager(storage=storage)
    auth_manager = directory.auth

    sm_ref: Dict[str, DoseStateMachine] = {}

    def get_settings_safe() -> Dict[str, Any]:
        if "sm" in sm_ref:
            return sm_ref["sm"].get_settings()
        return storage.load_settings()

    hardware = HardwareAdapter(settings_getter=get_settings_safe)
    sm = DoseStateMachine(
        storage=storage,
        events=events,
        hardware=hardware,
        clock=clock,
        alert_manager=alert_manager,
        diagnostics=diagnostics,
    )
    sm.settings["operating_mode"] = "SIMULATION"
    sm_ref["sm"] = sm
    environment = VirtualDHT11Engine(storage=storage, clock=clock, alert_manager=alert_manager, events=events)
    sm.environment = environment
    monitoring = MonitoringEngine(state_machine=sm)
    ws_manager = WebSocketManager()
    replay_engine = EventReplayEngine(event_manager=events)
    reports_engine = ReportGenerator(state_machine=sm, monitoring=monitoring)

    def snapshot():
        if auth_manager.status()["locked"]:
            return {"type": "LOCKED"}
        if any(p.patient_id == patient_id and p.archived for p in directory.registry.profiles):
            return {"type": "ARCHIVED"}
        packet = {
            "patient_id": patient_id,
            "type": "STATE_UPDATE",
            "data": build_state_payload(
                sm, monitoring, ws_manager, scenarios, replay_engine,
                reliability, scheduler, auth_manager,
            ),
        }

        data = packet["data"]
        profile = directory.find(patient_id)
        data.update(patient_id=patient_id, version="3.0", tft=tft(sm), animation=directory.registry.animation,
                    plan=dict(sm.plan.model_dump(), timeline=timeline(sm, sm.plan, sm.schedules, sm.steps)),
                    schedules=sm.base_schedules)
        data["patient_profile"].update(profile.model_dump(), monitoring_status="ACTIVE" if profile.active else "INACTIVE")
        for field in ("device_url", "dashboard_url"):
            data[field] += "?patient_id=" + patient_id
        for field in ("metrics", "diagnostics", "hardware", "virtual_clock", "system_health", "next_medication"):
            if data[field] is not None:
                data[field]["patient_id"] = patient_id
        latest = data["events"][0] if data["events"] else None
        if latest:
            packet["event"] = {k: latest.get(k) for k in (
                "id", "event_type", "patient_id", "slot", "medicine", "timestamp", "status", "episode_id", "stock_delta")}
        return packet

    broadcast_lock = asyncio.Lock()

    async def broadcast_state() -> None:
        if ws_manager.client_count:
            async with broadcast_lock:
                await ws_manager.broadcast(snapshot())
        await directory.notify(patient_id)

    scenarios = DemoScenarioEngine(state_machine=sm, on_broadcast=broadcast_state)
    scheduler = RTCScheduler(state_machine=sm, on_state_change=broadcast_state)

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        for profile in directory.registry.profiles:
            if not profile.archived:
                await directory.start(profile.patient_id)
        try:
            yield
        finally:
            for pid in list(directory.units):
                await directory.stop(pid)

    app = FastAPI(
        title="MediSense AI 3.0",
        description="Professional offline software-only smart medication dispenser & emergency digital twin.",
        version="3.0.0",
        lifespan=lifespan,
    )

    @app.exception_handler(OSError)
    async def storage_error(_request, exc):
        logger.error("Storage operation failed", exc_info=exc)
        return JSONResponse(status_code=503, content={"ok": False, "error": "Storage unavailable. Check the server log."})

    app.state.snapshot = snapshot
    app.state.publish = broadcast_state
    app.state.next_medication = lambda: _compute_next_medication(sm, clock.snapshot(sm.schedules, sm.occurrences))
    storage.extension = lambda: dict(profile=directory.find(patient_id).model_dump(),
                                     animation=directory.registry.animation)
    app.state.sm = sm
    app.state.clock = clock
    app.state.scheduler = scheduler
    app.state.monitoring = monitoring
    app.state.ws_manager = ws_manager
    app.state.storage = storage
    app.state.alerts = alert_manager
    app.state.diagnostics = diagnostics
    app.state.environment = environment
    app.state.scenarios = scenarios
    app.state.replay = replay_engine
    app.state.reports = reports_engine
    app.state.reliability = reliability
    app.state.auth = auth_manager

    if STATIC_DIR.exists():
        app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")

    # -----------------------------------------------------------------------
    # Pages (Landing Page at /, Dispenser at /device, Dashboard at /dashboard, Demo Login at /login)
    # -----------------------------------------------------------------------
    @app.get("/", include_in_schema=False)
    async def landing_page():
        return FileResponse(str(STATIC_DIR / "index.html"))

    @app.get("/device", include_in_schema=False)
    async def device_page():
        return FileResponse(str(STATIC_DIR / "device.html"))

    @app.get("/dashboard", include_in_schema=False)
    async def dashboard_page():
        return FileResponse(str(STATIC_DIR / "dashboard.html"))

    @app.get("/login", include_in_schema=False)
    async def login_page():
        return FileResponse(str(STATIC_DIR / "login.html"))

    @app.get("/favicon.ico", include_in_schema=False)
    async def favicon():
        return FileResponse(str(STATIC_DIR / "img" / "favicon.svg"), media_type="image/svg+xml")

    @app.get("/api/qr")
    async def get_qr_svg(target: str = "dashboard"):
        local_ip = get_local_ip()
        page = "device" if target == "device" else "dashboard"
        url = f"http://{local_ip}:{SERVER_PORT}/{page}?patient_id={patient_id}"
        factory = qrcode.image.svg.SvgPathImage
        img = qrcode.make(url, image_factory=factory, box_size=8, border=2)
        buf = io.BytesIO()
        img.save(buf)
        return Response(content=buf.getvalue(), media_type="image/svg+xml")

    # -----------------------------------------------------------------------
    # Preserved Core REST Endpoints
    # -----------------------------------------------------------------------
    @app.get("/api/state")
    async def api_state(request: Request):
        data = snapshot()["data"]
        if not request.scope.get("scoped_patient"):
            # Keep the v2 wire alias only on the original unscoped endpoint.
            data["version"] = "2.1"
            data["patient_profile"]["patient_id"] = "DEMO-PT-2026"
        return data

    @app.get("/api/schedule")
    async def api_get_schedule():
        return {"patient_id": patient_id, "ok": True, "schedules": sm.base_schedules}

    @app.post("/api/schedule")
    async def api_update_schedule(payload: Dict[str, Any], request: Request):
        try:
            if "schedules" in payload:
                parsed = BulkScheduleRequest(**payload)
                items = [item.model_dump() for item in parsed.schedules]
            else:
                parsed_item = ScheduleItemModel(**payload)
                items = [parsed_item.model_dump()]
            updated = await sm.update_schedules(items, strict=bool(request.scope.get("scoped_patient")))
        except ValueError as exc:
            detail = exc.errors()[0]["msg"] if hasattr(exc, "errors") else str(exc)
            raise HTTPException(status_code=422, detail=detail.removeprefix("Value error, ")) from exc

        await broadcast_state()
        return {"patient_id": patient_id, "ok": True, "schedules": updated}

    @app.post("/api/inventory/threshold")
    async def update_threshold(req: ThresholdRequest):
        try:
            inventory = await sm.set_threshold(**req.model_dump())
        except ValueError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        await broadcast_state()
        return {"patient_id": patient_id, "ok": True, "inventory": inventory}

    @app.post("/api/inventory/refill")
    async def refill(req: RefillRequest):
        try:
            result = await sm.refill(**req.model_dump())
        except ValueError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        await broadcast_state()
        return result

    @app.post("/api/demo/trigger")
    async def api_demo_trigger(req: TriggerRequest):
        result = await sm.trigger_dose(slot=req.slot, source="DEMO")
        await broadcast_state()
        if not result.get("ok"):
            return JSONResponse(status_code=409, content=result)
        return result

    @app.post("/api/demo/ir-passage")
    async def api_demo_ir_passage(req: Optional[SlotRequest] = None):
        slot = req.slot if req else None
        result = await sm.detect_ir_passage(slot=slot, source="SIMULATED_IR")
        await broadcast_state()
        if not result.get("ok"):
            return JSONResponse(status_code=409, content=result)
        return result

    @app.post("/api/demo/jam")
    async def api_demo_jam(req: Optional[SlotRequest] = None):
        slot = req.slot if req else None
        result = await sm.trigger_dispense_fault(
            slot=slot,
            reason="Simulated dispenser jam — IR beam was not interrupted.",
        )
        await broadcast_state()
        if not result.get("ok"):
            return JSONResponse(status_code=409, content=result)
        return result

    @app.post("/api/device/ack")
    async def api_device_ack(req: Optional[SlotRequest] = None):
        slot = req.slot if req else None
        source = req.source if req and req.source else "BUTTON_ACK"
        result = await sm.acknowledge(slot=slot, source=source)
        await broadcast_state()
        if not result.get("ok"):
            return JSONResponse(status_code=409, content=result)
        return result

    @app.post("/api/device/emergency")
    async def api_device_emergency(req: Optional[SlotRequest] = None):
        source = req.source if req and req.source else "SOS_BUTTON"
        result = await sm.trigger_emergency(source=source)
        await broadcast_state()
        return result

    @app.post("/api/device/resolve")
    async def api_device_resolve(req: Optional[ResolveRequest] = None):
        alert_id = req.alert_id if req else None
        alert_type = req.type if req else None
        slot = req.slot if req else None
        notes = req.notes if req else ""
        if not (alert_id or alert_type or slot):
            raise HTTPException(status_code=422, detail="Select an alert to resolve.")
        result = await sm.resolve_alert(alert_id=alert_id, alert_type=alert_type, slot=slot, notes=notes)
        if not result["resolved_count"]:
            raise HTTPException(status_code=404, detail="No matching active alert.")
        if not sm.emergency_active and scenarios.status == "WAITING_CAREGIVER":
            scenarios.status = "COMPLETED"
        await broadcast_state()
        return result

    @app.get("/api/events")
    async def api_get_events(limit: int = 200):
        return {"patient_id": patient_id, "ok": True, "events": sm.events.get_events(limit=limit)}

    @app.post("/api/demo/reset")
    async def api_demo_reset():
        await scenarios.stop()
        scenarios.status = "IDLE"
        scenarios.active_scenario_id = None
        scenarios.current_step = 0
        scenarios.total_steps = 0
        scenarios.completion_summary = ""
        result = await sm.reset_demo()
        await broadcast_state()
        return result

    @app.get("/api/settings")
    async def api_get_settings():
        return {"patient_id": patient_id, "ok": True, "settings": sm.get_settings()}

    @app.post("/api/settings")
    async def api_update_settings(req: SettingsUpdateRequest):
        updates = {k: v for k, v in req.model_dump().items() if v is not None}
        updates["operating_mode"] = "SIMULATION"
        updated = await sm.update_settings(updates)
        await broadcast_state()
        return {"patient_id": patient_id, "ok": True, "settings": updated}

    @app.post("/api/hardware/event")
    async def api_hardware_event(req: HardwareEventRequest):
        hardware.record_esp32_heartbeat(rtc_time=req.rtc_time)
        ev = req.event.upper()
        result: Dict[str, Any] = {"ok": True, "event": ev}
        if ev == "HEARTBEAT":
            result["status"] = "heartbeat_recorded"
        elif ev == "IR_PASSAGE":
            result = await sm.detect_ir_passage(slot=req.slot, source="ESP32_IR_SENSOR")
        elif ev == "ACK":
            result = await sm.acknowledge(slot=req.slot, source="ESP32_ACK_BUTTON")
        elif ev == "SOS":
            result = await sm.trigger_emergency(source="ESP32_SOS_BUTTON")
        elif ev == "JAM":
            result = await sm.trigger_dispense_fault(slot=req.slot, reason=req.message or "Dispenser jam.")
        else:
            raise HTTPException(status_code=400, detail=f"Unknown hardware event: {req.event}")
        await broadcast_state()
        return result

    # -----------------------------------------------------------------------
    # MediSense AI 2.0 & 2.1 Endpoints
    # -----------------------------------------------------------------------
    @app.get("/api/demo/scenarios")
    async def api_demo_scenarios():
        return {"patient_id": patient_id, "ok": True, "demo_scenarios": scenarios.snapshot()}

    @app.post("/api/demo/scenarios")
    async def api_demo_scenario_action(req: ScenarioActionRequest):
        act = req.action.lower()
        if act == "start":
            if not req.scenario_id:
                raise HTTPException(status_code=422, detail="scenario_id is required.")
            res = await scenarios.start(req.scenario_id, fast=req.fast)
            if not res.get("ok"):
                return JSONResponse(status_code=400, content=res)
            return res
        if act == "pause":
            return await scenarios.pause()
        if act == "resume":
            return await scenarios.resume()
        if act == "reset":
            return await scenarios.reset()
        raise HTTPException(status_code=422, detail=f"Unsupported scenario action: {req.action}")

    @app.get("/api/clock")
    async def api_get_clock():
        return {"patient_id": patient_id, "ok": True, "virtual_clock": clock.snapshot(sm.schedules, sm.occurrences)}

    @app.post("/api/clock")
    async def api_control_clock(req: ClockControlRequest):
        act = req.action.lower()
        if act == "speed":
            if req.speed not in VirtualClock.VALID_SPEEDS:
                raise HTTPException(status_code=422, detail="speed must be 1, 10, or 60.")
            clock.set_speed(req.speed)
        elif act == "pause":
            clock.pause()
        elif act == "resume":
            clock.resume()
        elif act == "advance":
            secs = float(req.seconds or 0)
            before, after = clock.advance(secs)
            await scheduler.advance_and_evaluate(before, after)
        elif act == "next_dose":
            nxt = clock.find_next_schedule_target(sm.schedules, sm.occurrences)
            if not nxt:
                return JSONResponse(status_code=409, content={"ok": False, "error": "No enabled schedule available."})
            _sched, target_dt = nxt
            if any(st["state"] in ACTIVE_IN_FLIGHT_STATES for st in sm.slot_states.values()):
                raise HTTPException(status_code=409, detail="Finish the active dose or advance the clock first.")
            if sm.slot_states[_sched["slot"]]["retry_blocked"]:
                raise HTTPException(status_code=409, detail="Resolve the next compartment’s fault in Alerts first.")
            before, after = clock.set_datetime(target_dt)
            await scheduler.advance_and_evaluate(before, after)
        elif act == "reset":
            before = clock.now()
            clock.reset()
            scheduler.rebase()
            shift = (clock.now() - before).total_seconds()
            for state in sm.slot_states.values():
                if state["deadline_ts"] is not None:
                    state["deadline_ts"] += shift
            for slot in sm.slot_states:
                sm.sync_stock_alert(slot)
            await sm.refresh_outputs()
        else:
            raise HTTPException(status_code=422, detail=f"Unsupported clock action: {req.action}")
        await broadcast_state()
        return {"patient_id": patient_id, "ok": True, "virtual_clock": clock.snapshot(sm.schedules, sm.occurrences)}

    @app.get("/api/analytics")
    async def api_analytics():
        return {"patient_id": patient_id, "ok": True, "metrics": monitoring.compute_metrics()}

    @app.get("/api/diagnostics")
    async def api_diagnostics():
        return {"patient_id": patient_id, "ok": True, "diagnostics": diagnostics.build_snapshot(sm, ws_manager)}

    @app.post("/api/diagnostics/fault")
    async def api_diagnostics_fault(req: FaultInjectionRequest):
        act = req.action.lower()
        try:
            if act == "inject":
                if not req.fault_type:
                    raise HTTPException(status_code=422, detail="fault_type is required.")
                res = await sm.inject_diagnostic_fault(req.fault_type, slot=req.slot)
            elif act == "clear":
                res = await sm.clear_diagnostic_fault(req.fault_type, slot=req.slot)
            elif act == "clear_all":
                res = await sm.clear_diagnostic_fault()
            else:
                raise HTTPException(status_code=422, detail=f"Unsupported fault action: {req.action}")
        except ValueError as exc:
            reliability.log_error("diagnostics", "Invalid fault request", str(exc))
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        await broadcast_state()
        return {**res, "diagnostics": diagnostics.build_snapshot(sm, ws_manager)}

    @app.get("/api/alerts")
    async def api_list_alerts(
        include_resolved: bool = True,
        status: Optional[str] = None,
        priority: Optional[str] = None,
        alert_type: Optional[str] = None,
        sort_by: str = "newest",
    ):
        return {
            "ok": True,
            "alerts": alert_manager.get_alerts(
                include_resolved=include_resolved,
                status=status,
                priority=priority,
                alert_type=alert_type,
                sort_by=sort_by,
            ),
            "stats": alert_manager.stats(),
        }

    @app.post("/api/alerts/{alert_id}/transition")
    async def api_transition_alert(alert_id: str, req: AlertTransitionRequest):
        st = req.status.upper()
        if st == "RESOLVED":
            res = await sm.resolve_alert(alert_id=alert_id, notes=req.notes)
            if not res["resolved_count"]:
                raise HTTPException(status_code=404, detail="No matching active alert.")
            if not sm.emergency_active and scenarios.status == "WAITING_CAREGIVER":
                scenarios.status = "COMPLETED"
            await broadcast_state()
            return res
        try:
            updated = alert_manager.transition_alert(alert_id=alert_id, new_status=st, notes=req.notes)
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        if not updated:
            raise HTTPException(status_code=404, detail="Alert not found.")
        await broadcast_state()
        return {"patient_id": patient_id, "ok": True, "alert": updated}

    def validate_report(start, end, slot, report_type):
        try:
            first = date.fromisoformat(start) if start else None
            last = date.fromisoformat(end) if end else clock.now().date()
        except ValueError as exc:
            raise HTTPException(status_code=422, detail="Use YYYY-MM-DD dates.") from exc
        if first and first > last:
            raise HTTPException(status_code=422, detail="Start date must be on or before the end date.")
        if slot is not None and slot not in range(1, 5):
            raise HTTPException(status_code=422, detail="Choose a compartment from 1 to 4.")
        if report_type.lower() not in REPORT_TYPES:
            raise HTTPException(status_code=422, detail="Unknown report type.")

    @app.get("/api/reports")
    async def api_get_report(
        report_type: str = "daily",
        date_from: Optional[str] = None,
        date_to: Optional[str] = None,
        slot: Optional[int] = None,
        event_type: Optional[str] = None,
    ):
        validate_report(date_from, date_to, slot, report_type)
        return reports_engine.generate(
            report_type=report_type,
            date_from=date_from,
            date_to=date_to,
            slot=slot,
            event_type=event_type,
        )

    @app.get("/api/reports/export.csv")
    async def api_export_report_csv(
        report_type: str = "daily",
        date_from: Optional[str] = None,
        date_to: Optional[str] = None,
        slot: Optional[int] = None,
        event_type: Optional[str] = None,
    ):
        validate_report(date_from, date_to, slot, report_type)
        csv_text = reports_engine.to_csv(
            report_type=report_type,
            date_from=date_from,
            date_to=date_to,
            slot=slot,
            event_type=event_type,
        )
        fname = f"medisense_{report_type}_report.csv"
        return Response(
            content=csv_text,
            media_type="text/csv; charset=utf-8",
            headers={"Content-Disposition": f'attachment; filename="{fname}"'},
        )

    @app.get("/api/replay")
    async def api_event_replay(limit: int = 25):
        return {"patient_id": patient_id, "ok": True, "read_only": True, "episodes": replay_engine.list_episodes(limit=limit)}

    # -----------------------------------------------------------------------
    # MediSense AI 3.0 Virtual DHT11 Environmental Monitoring Endpoints
    # -----------------------------------------------------------------------
    @app.get("/api/environment")
    async def api_get_environment(history_limit: int = 40):
        return {"ok": True, **environment.snapshot(history_limit=max(1, min(300, history_limit)))}

    @app.get("/api/environment/history")
    async def api_get_environment_history(
        limit: int = 120,
        date_from: Optional[str] = None,
        date_to: Optional[str] = None,
    ):
        try:
            first = date.fromisoformat(date_from) if date_from else None
            last = date.fromisoformat(date_to) if date_to else None
        except ValueError as exc:
            raise HTTPException(status_code=422, detail="Use YYYY-MM-DD dates.") from exc
        if first and last and first > last:
            raise HTTPException(status_code=422, detail="Start date must be on or before the end date.")
        return {
            "patient_id": patient_id,
            "ok": True,
            "is_simulated": True,
            "measurement_origin": "SIMULATED_SENSOR",
            "history": environment.get_history(limit=max(0, min(1500, limit)), date_from=date_from, date_to=date_to),
            "summary": environment.compute_summary(date_from=date_from, date_to=date_to),
        }

    @app.get("/api/environment/settings")
    async def api_get_environment_settings():
        return {"patient_id": patient_id, "ok": True, "settings": dict(environment.settings)}

    @app.put("/api/environment/settings")
    async def api_update_environment_settings(payload: Dict[str, Any]):
        try:
            updated = environment.update_settings(payload)
        except ValueError as exc:
            detail = exc.errors()[0]["msg"] if hasattr(exc, "errors") else str(exc)
            raise HTTPException(status_code=422, detail=detail.removeprefix("Value error, ")) from exc
        await broadcast_state()
        return {"patient_id": patient_id, "ok": True, "settings": updated, "environment": environment.snapshot()}

    @app.post("/api/environment/simulation")
    async def api_environment_simulation(req: SimulationRequestModel):
        try:
            snap = environment.set_simulation(
                preset=req.preset,
                deterministic=req.deterministic,
                steps=req.steps,
            )
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        await broadcast_state()
        return {"ok": True, **snap}

    # Upgrade 9: System Health, Backup & Restore
    @app.get("/api/health")
    async def api_health():
        return dict(reliability.health_snapshot(sm, scheduler, ws_manager), patient_id=patient_id,
                    platform_version="3.0", registry_schema=3)

    @app.get("/api/system/backups")
    async def api_list_backups():
        return {"patient_id": patient_id, "ok": True, "backups": reliability.list_backups()}

    @app.post("/api/system/backup")
    async def api_create_backup(req: Optional[BackupCreateRequest] = None):
        label = req.label if req else "manual"
        res = reliability.create_backup(label=label)
        sm.events.log_event(
            event_type="SYSTEM_BACKUP_CREATED",
            status="Backed Up",
            message=f"Created validated JSON backup {res['backup_id']} ({res['event_count']} events).",
            mode=sm.hardware.mode,
        )
        await broadcast_state()
        return res

    @app.post("/api/system/restore")
    async def api_restore_backup(req: BackupRestoreRequest):
        if sm.emergency_active or any(st["state"] in ACTIVE_IN_FLIGHT_STATES for st in sm.slot_states.values()):
            raise HTTPException(status_code=409, detail="Resolve SOS and active doses before restoring.")
        if scenarios.status in ("PAUSED", "RUNNING"):
            raise HTTPException(status_code=409, detail="Finish the current scenario before restoring.")
        res = reliability.restore_backup(req.backup_id, sm)
        if not res.get("ok"):
            return JSONResponse(status_code=400, content=res)
        extra = res.pop("extension", None)
        if extra:
            profile = extra["profile"]
            directory.save(directory.registry.model_copy(update={"animation":extra["animation"]}))
            await directory.update(patient_id, {"name": profile["name"], "notes": profile["notes"]})
        sm.settings["operating_mode"] = "SIMULATION"
        await hardware.reset_virtual()
        diagnostics.clear_fault()
        sm.recover_persisted_state()
        await sm.refresh_outputs()
        await broadcast_state()
        return res

    # Upgrade 8: Local Caregiver Demo Access
    @app.get("/api/auth/session")
    async def api_auth_session():
        return {"ok": True, "session": auth_manager.status()}

    @app.post("/api/auth/login")
    async def api_auth_login(req: LoginRequest):
        res = auth_manager.login(req.username, req.pin)
        if not res.get("ok"):
            return JSONResponse(status_code=401, content=res)
        await broadcast_state()
        return res

    @app.post("/api/auth/quick-login")
    async def api_auth_quick_login():
        res = auth_manager.judge_quick_login()
        await broadcast_state()
        return res

    @app.post("/api/auth/lock")
    async def api_auth_lock():
        res = auth_manager.lock()
        await broadcast_state()
        return res

    @app.post("/api/auth/logout")
    async def api_auth_logout():
        res = auth_manager.logout()
        await broadcast_state()
        return res

    # -----------------------------------------------------------------------
    # Real-Time WebSocket Sync Hub
    # -----------------------------------------------------------------------
    @app.websocket("/ws")
    async def websocket_endpoint(websocket: WebSocket):
        await ws_manager.connect(websocket)
        try:
            await websocket.send_json(snapshot())
            while True:
                msg = (await websocket.receive_text()).strip().lower()
                if auth_manager.status()["locked"]:
                    await websocket.send_json({"type": "LOCKED"})
                    continue
                if msg == "ping":
                    await websocket.send_json({"type": "PONG"})
                elif msg == "sync":
                    await websocket.send_json(snapshot())
                elif msg == "clock":
                    now = clock.now()
                    await websocket.send_json({"type": "CLOCK", "patient_id": patient_id, "data": {
                        "time": now.strftime("%H:%M:%S"),
                        "minute": now.isoformat(timespec="minutes"),
                        "clients": ws_manager.client_count,
                    }})
        except WebSocketDisconnect:
            pass
        except Exception:
            logger.exception("WebSocket session failed")
        finally:
            ws_manager.disconnect(websocket)

    return app


def create_app(data_dir=None, enable_scheduler: bool = True) -> FastAPI:
    directory = Directory(data_dir or DATA_DIR, create_unit, enable_scheduler)
    primary = directory.units[directory.primary]
    install(primary, directory)
    return primary


app = create_app()
