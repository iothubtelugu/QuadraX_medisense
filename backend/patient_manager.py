"""Patient directory and caregiver projection. Each dispenser owns one complete runtime."""
import asyncio
import re
import json
from urllib.parse import parse_qs
import uuid
import zipfile
import os
from pathlib import Path
from typing import Literal

from fastapi import FastAPI, HTTPException, WebSocket, WebSocketDisconnect
from fastapi.responses import JSONResponse
from pydantic import Field

from backend.auth import DemoAuthManager
from backend.meal_scheduler import (Instructions, Meals, Page, SavedSequence, Sequence,
                                    compile_plan, timeline)
from backend.state_machine import ACTIVE_IN_FLIGHT_STATES
from backend.storage import StorageManager
from backend.websocket_manager import WebSocketManager


class Details(Instructions):
    name: str = Field(min_length=1, max_length=60, pattern="^[^<>]+$")
    active: bool = True
    notes: str = Field(default="", max_length=300)


class Profile(Details):
    patient_id: str = Field(pattern=r"^MED-[0-9]{3,8}$")
    archived: bool = False


class Edit(Instructions):
    name: str | None = Field(default=None, min_length=1, max_length=60, pattern="^[^<>]+$")
    active: bool | None = None
    notes: str | None = Field(default=None, max_length=300)


class Motion(Instructions):
    mode: Literal["full", "reduced", "off"]


class Screen(Instructions):
    page: Page


class Registry(Instructions):
    schema_version: Literal[3] = 3
    profiles: list[Profile]
    animation: Literal["full", "reduced", "off"] = "full"


def busy(state):
    return (state.sm.emergency_active or state.scenarios.status in ("RUNNING", "PAUSED", "WAITING_CAREGIVER")
            or any(s["state"] in ACTIVE_IN_FLIGHT_STATES for s in state.sm.slot_states.values()))


def tft(sm):
    return dict(patient_id=sm.storage.patient_id, page="emergency" if sm.emergency_active else sm.plan.page,
                emergency_active=sm.emergency_active, emergency_started_at=sm.emergency_started_at,
                resolution=[480, 320])


class Directory:
    def __init__(self, root, factory, run):
        self.root = Path(root)
        self.path = self.root / "patients.json"
        backup = self.root / "before-v3.zip"
        if not self.path.exists() and not backup.exists() and any(self.root.glob("*.json")):
            # Snapshot before any normalization. Publish only a complete recovery archive.
            tmp = self.root / ("migration-" + uuid.uuid4().hex + ".tmp")
            with zipfile.ZipFile(tmp, "x", zipfile.ZIP_DEFLATED) as archive:
                for file in self.root.rglob("*.json"):
                    archive.write(file, file.relative_to(self.root))
            os.replace(tmp, backup)
        self.store = StorageManager(self.root)
        self.run = run
        self.factory = factory
        self.auth = DemoAuthManager()
        self.watch = WebSocketManager()
        self.lock = asyncio.Lock()
        self.primary = "MED-001"
        if not self.path.exists():
            defaults = [Profile(name="Patient " + name, patient_id=f"MED-{n:03}")
                        for n, name in enumerate(("Alpha", "Beta", "Gamma"), 1)]
            self.save(Registry(profiles=defaults))
        self.registry = Registry.model_validate(self.store._safe_read(self.path))
        ids = [p.patient_id for p in self.registry.profiles]
        if self.primary not in ids or len(set(ids)) != len(ids) or not any(p.active and not p.archived for p in self.registry.profiles):
            raise ValueError("Invalid patient directory.")
        self.units = {}
        for pid in ids:
            self.units[pid] = self.build(pid)

    def build(self, pid):
        folder = self.root if pid == self.primary else self.root / "profiles" / pid
        return self.factory(folder, self, pid)

    def save(self, registry):
        self.store._atomic_write(self.path, registry.model_dump())
        self.registry = registry

    def find(self, pid):
        profile = next((p for p in self.registry.profiles if p.patient_id == pid and not p.archived), None)
        if not profile:
            raise HTTPException(404, "Unknown patient.")
        return profile

    def projection(self):
        cards, notes = [], []
        for profile in self.registry.profiles:
            if profile.archived:
                continue
            pid = profile.patient_id
            state = self.units[pid].state
            sm = state.sm
            metrics = state.monitoring.compute_metrics()
            alerts = sm.alerts.get_alerts(include_resolved=False)
            pending = [s for s in sm.slot_states.values() if s["state"] in ACTIVE_IN_FLIGHT_STATES]
            low = [n for n in range(1, 5) if sm.inventory(n)["low"]]
            status = ("Inactive" if not profile.active else "Emergency" if sm.emergency_active else
                      "Attention" if alerts or low or metrics["attention_indicator"]["level"] != "NORMAL"
                      else "Pending" if pending else "Normal")
            cards.append(dict(**profile.model_dump(), status=status, pending=bool(pending), sound=sm.settings.get("audio_notifications", True),
                              dose_status=pending[0]["status_label"] if pending else sm.overall_system_status(),
                              adherence=metrics["weekly_adherence"]["adherence_pct"], stock=sm.events.stock,
                              low=low, next=state.next_medication() if profile.active else None,
                              alert_count=len(alerts), emergency=sm.emergency_active,
                              environment=state.environment.compact_snapshot() if hasattr(state, "environment") else None))
            for alert in sm.alerts.get_alerts(include_resolved=True, sort_by="newest"):
                notes.append(dict(alert, patient_id=pid, patient_name=profile.name,
                                  notification_id=pid + "." + alert["id"]))
        notes.sort(key=lambda a: (not a["resolved"], a["type"] == "EMERGENCY_SOS", a["created_at"]), reverse=True)
        return dict(patients=cards, notifications=[a for i,a in enumerate(notes) if i < 60 or not a["resolved"]],
                    animation=self.registry.animation,
                    counts=dict(total=len(cards), active=sum(p["active"] for p in cards),
                                normal=sum(p["status"] == "Normal" for p in cards),
                                attention=sum(p["status"] == "Attention" for p in cards),
                                emergencies=sum(p["emergency"] for p in cards),
                                pending=sum(p["pending"] for p in cards)))

    def watch_packet(self, source=None):
        if self.auth.status()["locked"]:
            return {"type": "LOCKED"}
        packet = {"type": "CARE_UPDATE", "patient_id": source, "data": self.projection()}
        if source and not any(p.archived and p.patient_id == source for p in self.registry.profiles):
            recent = self.units[source].state.sm.events.get_events(limit=1)
            if recent:
                packet["event"] = {k:recent[0].get(k) for k in
                                   ("id","patient_id","event_type","slot","medicine","timestamp","status")}
        return packet

    async def notify(self, source=None):
        if self.watch.client_count:
            async with self.lock:
                await self.watch.broadcast(self.watch_packet(source))

    async def start(self, pid):
        state = self.units[pid].state
        await state.sm.refresh_outputs()
        if self.run and self.find(pid).active:
            state.scheduler.start()

    async def stop(self, pid):
        state = self.units[pid].state
        await state.scenarios.stop()
        await state.scheduler.stop()

    async def update(self, pid, changes):
        current = self.find(pid)
        candidate = self.registry.model_copy(deep=True)
        profile = next(p for p in candidate.profiles if p.patient_id == pid)
        for k, v in changes.items():
            setattr(profile, k, v)
        if not profile.active and current.active:
            if busy(self.units[pid].state):
                raise HTTPException(409, "Finish active doses, scenarios and SOS first.")
            if not any(p.active and not p.archived for p in candidate.profiles):
                raise HTTPException(409, "Keep one patient active.")
        self.save(candidate)
        if current.active != profile.active:
            if profile.active:
                await self.start(pid)
            else:
                await self.stop(pid)
        await self.units[pid].state.publish()
        return profile


class PatientRouting:
    """Bind the patient from the URL once. Never mutate a global current patient."""
    def __init__(self, app, directory):
        self.app, self.directory = app, directory

    async def __call__(self, scope, receive, send):
        path = scope.get("path", "")
        is_ws = scope["type"] == "websocket"
        if not (path.startswith("/api/") or is_ws):
            return await self.app(scope, receive, send)
        directory = self.directory
        if path.startswith("/api/auth/") or path in ("/api/health", "/api/qr", "/ws/care"):
            return await self.app(scope, receive, send)
        match = re.fullmatch(r"/api/patients/([^/]+)(/.*)?", path)
        socket = re.fullmatch(r"/ws/([^/]+)", path)
        try:
            if directory.auth.status()["locked"]:
                raise HTTPException(401, "Unlock caregiver access.")
            if path.startswith("/api/caregiver/") or path == "/api/patients":
                return await self.app(scope, receive, send)
            pid = (socket or match)[1] if socket or match else directory.primary
            profile = directory.find(pid)
            ids = parse_qs(scope.get("query_string", b"").decode()).get("patient_id", [])
            if any(value != pid for value in ids):
                raise HTTPException(409, "Use the matching patient URL.")
            if scope.get("method") in ("POST", "PUT", "PATCH"):
                # Refuse a stale form even when its owner ID is nested in a bulk schedule.
                chunks = []
                while True:
                    msg = await receive()
                    if msg["type"] != "http.request":
                        return
                    chunks.append(msg.get("body", b""))
                    if not msg.get("more_body"):
                        break
                raw = b"".join(chunks)
                if raw:
                    try:
                        body = json.loads(raw)
                    except (ValueError, UnicodeError):
                        raise HTTPException(422, "Invalid JSON.")
                    records = [body]
                    if isinstance(body, dict) and isinstance(body.get("schedules"), list):
                        records.extend(body["schedules"])
                    if any(isinstance(r, dict) and r.get("patient_id", pid) != pid for r in records):
                        raise HTTPException(409, "This request belongs to another patient.")
                original = receive
                async def replay_body():
                    nonlocal raw
                    if raw is None:
                        return await original()
                    data, raw = raw, None
                    return {"type": "http.request", "body": data}
                receive = replay_body
            suffix = match[2] if match else None
            if match and not suffix:
                return await self.app(scope, receive, send)
            if not profile.active and scope.get("method") not in ("GET", "HEAD") and not is_ws:
                raise HTTPException(409, "Reactivate this patient first.")
            if match and suffix.split("/")[1] in ("meals", "sequences", "tft"):
                return await self.app(scope, receive, send)
            if match or socket:
                if suffix and suffix.split("/")[1] in ("patients", "caregiver", "auth"):
                    raise HTTPException(404, "Invalid patient route.")
                target = "/ws" if socket else "/api" + suffix
                bound = dict(scope, path=target, raw_path=target.encode(), scoped_patient=pid)
                unit = directory.units[pid]
                if pid == directory.primary:
                    return await self.app(bound, receive, send)
                return await unit(bound, receive, send)
            return await self.app(scope, receive, send)
        except HTTPException as error:
            if is_ws:
                return await send({"type": "websocket.close", "code": 1008})
            return await JSONResponse({"detail": error.detail}, status_code=error.status_code)(scope, receive, send)


def install(app: FastAPI, directory: Directory):
    app.state.directory = directory
    app.add_middleware(PatientRouting, directory=directory)

    @app.get("/api/patients")
    @app.get("/api/caregiver/watch/state")
    async def overview():
        return directory.projection()

    @app.post("/api/patients", status_code=201)
    async def create_patient(body: Details):
        async with directory.lock:
            registry = directory.registry.model_copy(deep=True)
            n = max(int(p.patient_id[4:]) for p in registry.profiles) + 1
            while (directory.root / "profiles" / f"MED-{n:03}").exists():
                n += 1
            pid = f"MED-{n:03}"
            patient = Profile(patient_id=pid, **body.model_dump())
            registry.profiles.append(patient)
            unit = directory.build(pid)
            # A newly registered person has empty instructions until explicitly enabled.
            sm = unit.state.sm
            await sm.update_schedules([dict(r, enabled=False, medicine=f"Medicine {r['slot']}")
                                       for r in sm.base_schedules])
            directory.save(registry)
            directory.units[pid] = unit
            await directory.start(pid)
        await directory.notify(pid)
        return patient

    @app.get("/api/patients/{patient_id}")
    async def profile(patient_id: str):
        return directory.find(patient_id)

    @app.put("/api/patients/{patient_id}")
    async def edit(patient_id: str, body: Edit):
        return await directory.update(patient_id, body.model_dump(exclude_none=True))

    @app.delete("/api/patients/{patient_id}")
    async def archive(patient_id: str, confirm: str):
        if confirm != patient_id or directory.find(patient_id).active:
            raise HTTPException(409, "Deactivate first, then confirm the patient ID. History will be retained.")
        directory.units[patient_id].state.reliability.create_backup("archive")
        await directory.update(patient_id, {"archived": True})
        return {"patient_id": patient_id, "archived": True}

    @app.put("/api/caregiver/animation")
    async def animation(body: Motion):
        directory.save(directory.registry.model_copy(update={"animation": body.mode}))
        await directory.notify()
        return body

    @app.get("/api/caregiver/watch/notifications")
    async def notifications():
        return {"notifications": directory.projection()["notifications"]}

    @app.post("/api/caregiver/watch/notifications/{notification_id}/ack")
    async def acknowledge(notification_id: str):
        pid, _, alert_id = notification_id.partition(".")
        directory.find(pid)
        unit = directory.units[pid].state
        try:
            alert = unit.alerts.transition_alert(alert_id, "ACKNOWLEDGED")
        except ValueError as exc:
            raise HTTPException(409, str(exc)) from exc
        if not alert:
            raise HTTPException(404, "Unknown notification.")
        await unit.publish()
        return alert

    @app.websocket("/ws/care")
    async def care(ws: WebSocket):
        await directory.watch.connect(ws)
        try:
            await ws.send_json(directory.watch_packet())
            while True:
                command = await ws.receive_text()
                if command == "sync" or directory.auth.status()["locked"]:
                    await ws.send_json(directory.watch_packet())
                else:
                    await ws.send_json({"type": "PONG"})
        except WebSocketDisconnect:
            pass
        finally:
            directory.watch.disconnect(ws)

    def state(pid):
        directory.find(pid)
        return directory.units[pid].state

    def describe(sm, plan):
        rows, steps = compile_plan(plan, sm.base_schedules)
        return dict(plan.model_dump(), timeline=timeline(sm, plan, rows, steps))

    @app.get("/api/patients/{patient_id}/meals")
    async def meals(patient_id: str):
        return dict(patient_id=patient_id, **state(patient_id).sm.plan.meals.model_dump())

    @app.get("/api/patients/{patient_id}/sequences")
    async def sequences(patient_id: str):
        sm = state(patient_id).sm
        return describe(sm, sm.plan)

    async def change(pid, body=None, seq_id=None, preview=False, revision=None):
        unit = state(pid)
        sm = unit.sm
        async with sm._lock:
            if revision is not None and revision != sm.plan.revision:
                raise HTTPException(409, "Plan changed on another screen. Reopen the editor.")
            if not preview and busy(unit):
                raise HTTPException(409, "Finish the current dose, SOS or scenario first.")
            plan = sm.plan.model_copy(deep=True)
            if isinstance(body, Meals):
                plan.meals = body
            else:
                idx = len(plan.sequences)
                if seq_id:
                    idx = next((i for i,s in enumerate(plan.sequences) if s.sequence_id == seq_id), -1)
                    if idx < 0:
                        raise HTTPException(404, "Sequence not found.")
                    plan.sequences.pop(idx)
                if body:
                    if len(plan.sequences) >= 32:
                        raise HTTPException(422, "Up to 32 sequences per patient.")
                    seq_id = seq_id or uuid.uuid4().hex[:12]
                    plan.sequences.insert(idx, SavedSequence(patient_id=pid, sequence_id=seq_id, **body.model_dump()))
            try:
                result = describe(sm, plan)
                if not preview:
                    sm.save_plan(plan)
                    result["revision"] = plan.revision
                    await sm.refresh_outputs()
            except ValueError as exc:
                raise HTTPException(422, str(exc)) from exc
        if not preview:
            await unit.publish()
        return dict(result, sequence_id=seq_id)

    @app.put("/api/patients/{patient_id}/meals")
    async def set_meals(patient_id: str, body: Meals, revision: int | None = None, preview: bool = False):
        return await change(patient_id, body, revision=revision, preview=preview)

    @app.post("/api/patients/{patient_id}/sequences")
    async def add(patient_id: str, body: Sequence, preview: bool = False, revision: int | None = None):
        return await change(patient_id, body, preview=preview, revision=revision)

    @app.put("/api/patients/{patient_id}/sequences/{sequence_id}")
    async def replace(patient_id: str, sequence_id: str, body: Sequence, preview: bool = False, revision: int | None = None):
        return await change(patient_id, body, sequence_id, preview, revision)

    @app.delete("/api/patients/{patient_id}/sequences/{sequence_id}")
    async def remove(patient_id: str, sequence_id: str, revision: int | None = None):
        return await change(patient_id, seq_id=sequence_id, revision=revision)

    @app.get("/api/patients/{patient_id}/tft/state")
    async def display(patient_id: str):
        snapshot = state(patient_id).snapshot()["data"]
        return dict(snapshot["tft"], **{k:snapshot[k] for k in (
            "patient_profile","server_time","system_status","slots","next_medication","plan","alerts","events","environment")})

    @app.post("/api/patients/{patient_id}/tft/page")
    async def switch_page(patient_id: str, body: Screen):
        unit = state(patient_id)
        sm = unit.sm
        async with sm._lock:
            if sm.emergency_active and body.page != "emergency":
                raise HTTPException(409, "Resolve SOS from the dashboard first.")
            if not sm.emergency_active:
                plan = sm.plan.model_copy(update={"page":body.page})
                sm.storage._atomic_write(sm.storage.data_dir / "plan.json", plan.model_dump())
                sm.plan = plan
        await unit.publish()
        return tft(sm)

