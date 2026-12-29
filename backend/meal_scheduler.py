"""Compile caregiver instructions to the same four schedule rows used by the RTC."""
from copy import deepcopy
from typing import Annotated, Literal
from pydantic import BaseModel, ConfigDict, Field, model_validator

ClockTime = Annotated[str, Field(pattern=r"^([01][0-9]|2[0-3]):[0-5][0-9]$")]
Minute = Annotated[int, Field(strict=True, ge=0, le=1439)]
Page = Literal["home", "medication", "meals", "inventory", "environment", "notifications", "emergency"]


def minutes(value):
    h, m = map(int, value.split(":"))
    return h * 60 + m


class Instructions(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class Meals(Instructions):
    breakfast: ClockTime
    lunch: ClockTime
    dinner: ClockTime

    @model_validator(mode="after")
    def ordered(self):
        if not self.breakfast < self.lunch < self.dinner:
            raise ValueError("Breakfast, lunch and dinner must be in chronological order.")
        return self


class Step(Instructions):
    medicine: str = Field(min_length=1, max_length=40)
    slot: int = Field(strict=True, ge=1, le=4)
    quantity: int = Field(strict=True, ge=1, le=36)
    anchor: Literal["breakfast", "lunch", "dinner", "previous", "fixed"]
    relation: Literal["before", "after"] = "after"
    offset: Minute = 0
    time: ClockTime | None = None
    enabled: bool = True
    requires_ack: bool = False
    notes: str = Field(default="", max_length=300)


class Sequence(Instructions):
    name: str = Field(min_length=1, max_length=60)
    steps: list[Step] = Field(min_length=1, max_length=24)


class SavedSequence(Sequence):
    sequence_id: str = Field(pattern=r"^[a-z0-9]{12}$")
    patient_id: str


class Plan(Instructions):
    patient_id: str
    meals: Meals = Meals(breakfast="08:00", lunch="13:00", dinner="20:00")
    sequences: list[SavedSequence] = Field(default_factory=list, max_length=32)
    page: Page = "home"
    revision: int = Field(default=0, ge=0)


def compile_plan(plan, base):
    rows = deepcopy(base)
    occupied = {t for row in rows if row["enabled"] for t in row["times"]}
    lookup = {}
    if len({s.sequence_id for s in plan.sequences}) != len(plan.sequences):
        raise ValueError("Duplicate sequence ID.")
    for seq in plan.sequences:
        if seq.patient_id != plan.patient_id:
            raise ValueError("Incorrect patient for sequence.")
        previous = None
        for i, step in enumerate(seq.steps, 1):
            row = rows[step.slot - 1]
            if row["medicine"] != step.medicine:
                raise ValueError(f"Step {i} must match the medicine loaded in slot {step.slot}.")
            if step.anchor == "fixed":
                if not step.time or step.offset:
                    raise ValueError("Fixed steps need an exact time and no offset.")
                value = minutes(step.time)
            else:
                if step.time is not None:
                    raise ValueError("Use an exact time only with a fixed step.")
                if step.anchor == "previous":
                    if previous is None or step.relation != "after":
                        raise ValueError("A relative step needs a previous step and an after interval.")
                    anchor = previous["time"]
                else:
                    anchor = getattr(plan.meals, step.anchor)
                value = minutes(anchor) + (1 if step.relation == "after" else -1) * step.offset
            if not 0 <= value < 1440:
                raise ValueError("A step crosses midnight. Enter a same-day plan.")
            time = f"{value // 60:02}:{value % 60:02}"
            if previous and time <= previous["time"]:
                raise ValueError(f"Step {i} must follow the previous step in time.")
            if step.requires_ack or step.anchor == "previous":
                if previous is None or (step.enabled and not previous["enabled"]):
                    raise ValueError("This dependency requires an enabled preceding step.")
            dep = (previous["slot"], previous["time"]) if step.requires_ack else None
            previous = dict(step.model_dump(), time=time, sequence=seq.name, order=i,
                            sequence_id=seq.sequence_id, dependency=dep, patient_id=plan.patient_id)
            if not step.enabled:
                continue
            if time in occupied:
                raise ValueError(f"{time} conflicts with another dose. Check fixed times and sequences.")
            occupied.add(time)
            lookup[step.slot, time] = previous
            if not row["enabled"]:
                row.update(times=[], quantities={}, enabled=True)
            row["times"].append(time)
            row["times"].sort()
            row["quantities"][time] = step.quantity
            row["time"] = row["times"][0]
            row["tablets_per_dose"] = row["quantities"][row["time"]]
    return rows, lookup


def outcome(events, day, slot, time):
    key = day + "_" + time
    first = next((e for e in events if e.get("schedule_key") == key and e["slot"] == slot), None)
    if not first or not first.get("episode_id"):
        return first
    return next((e for e in reversed(events) if e.get("episode_id") == first["episode_id"]
                 and e["event_type"] in {"REMINDER_ACTIVE", "DISPENSED", "PASSAGE_DETECTED",
                                         "ACKNOWLEDGED", "MISSED_DOSE", "DISPENSE_FAULT"}), first)


def timeline(sm, plan, rows, lookup):
    day = sm.clock.now().date().isoformat()
    events = sm.events.all_events()
    items = [dict(kind="meal", name=k.title(), time=t, patient_id=plan.patient_id)
             for k, t in plan.meals.model_dump().items()]
    stock = sm.events.stock
    for row in rows:
        if not row["enabled"]:
            continue
        for time in row["times"]:
            slot = row["slot"]
            step = lookup.get((slot, time), {})
            event = outcome(events, day, slot, time)
            items.append(dict(step, kind="dose", slot=slot, time=time, patient_id=plan.patient_id,
                              name=row["medicine"], quantity=row["quantities"][time],
                              status=event["event_type"] if event else "SCHEDULED",
                              reason=event["message"] if event and event["event_type"] in
                              {"SEQUENCE_REVIEW", "BLOCKED", "STOCK_EMPTY"} else ""))
    items.sort(key=lambda x: x["time"])
    for item in items:
        if item.get("status") == "SCHEDULED":
            stock[item["slot"] - 1] -= item["quantity"]
            item["warning"] = stock[item["slot"] - 1] < 0
    return items


def load_plan(storage):
    path = storage.data_dir / "plan.json"
    if not path.exists():
        storage._atomic_write(path, Plan(patient_id=storage.patient_id).model_dump())
    plan = Plan.model_validate(storage._safe_read(path))
    if plan.patient_id != storage.patient_id:
        raise ValueError("Plan belongs to another patient.")
    return plan
