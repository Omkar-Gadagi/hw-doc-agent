"""Gate 1: an engineer's decisions on top of an extracted profile.

The extracted profile is never modified. Decisions are stored separately and applied
by `apply_decisions`, a pure function, so the reviewed profile can always be rebuilt
and tested. On approval the result is frozen (`finalize`).

Actions:
  accept          keep the value the precedence rules picked
  choose          use another observation (pick a source in a conflict)
  edit            type a value; it is parsed like a source value and becomes a
                  "manual" observation that outranks every file
  not_applicable  a required field that does not apply to this product
  reject          an AI suggestion (only model readings) that is wrong: the field is
                  left out of the approved profile
"""

from datetime import datetime
from typing import Literal

from pydantic import BaseModel

from app.extractors.fields import value_from_text
from app.profile.catalog import BY_KEY, FieldDef
from app.profile.checks import refresh as refresh_checks
from app.profile.schema import (
    AI_METHODS,
    OPEN_STATUSES,
    FieldStatus,
    HardwareProfile,
    Measure,
    Method,
    Observation,
    ProfileField,
    Provenance,
    count_stats,
)
from app.profile.units import CANONICAL

Action = Literal["accept", "choose", "edit", "not_applicable", "reject"]
REJECTED = "Rejected (AI suggestion)"


class DecisionError(ValueError):
    """A decision that can't apply to the field (shown to the user as a 422)."""


class Decision(BaseModel):
    field_key: str
    action: Action
    choice: dict | None = None  # {"file_id", "locator", "display"} of the chosen observation
    input: str | None = None
    note: str | None = None
    decided_by: str
    decided_at: datetime | None = None
    carried_from: int | None = None


# ------------------------------------------------------------------ helpers


def field_def(key: str) -> FieldDef | None:
    """Catalog entry for a key, including component-namespaced keys
    ('component.MAX3485.power.input_voltage' -> 'power.input_voltage')."""
    if key in BY_KEY:
        return BY_KEY[key]
    if key.startswith("component."):
        rest = key.split(".", 2)
        if len(rest) == 3:
            return BY_KEY.get(rest[2])
    return None


def observation_ref(obs: Observation) -> dict:
    s = obs.source
    return {
        "file_id": str(s.file_id) if s.file_id else None,
        "locator": s.locator,
        "display": obs.display,
    }


def _matches(obs: Observation, ref: dict) -> bool:
    return observation_ref(obs) == ref


def parse_manual(key: str, field: ProfileField | None, text: str) -> tuple[object, str]:
    """Parse a typed value exactly like a source value. Measures must have a number and a
    unit of the right dimension ('mA' for a voltage is rejected)."""
    text = (text or "").strip()
    if not text:
        raise DecisionError("Enter a value")
    fd = field_def(key)
    value, display = value_from_text(fd, text, None)
    if value is None:
        raise DecisionError("Enter a value")
    wants_measure = (fd is not None and fd.kind == "measure" and fd.dimension) or (
        fd is None and field is not None and isinstance(field.value, Measure)
    )
    if wants_measure and not isinstance(value, Measure):
        hint = f" in {CANONICAL[fd.dimension]}" if fd and fd.dimension in CANONICAL else ""
        raise DecisionError(f"Could not read a number{hint} from '{text}'")
    if (
        isinstance(value, Measure)
        and fd is not None
        and fd.dimension in CANONICAL
        and value.unit != CANONICAL[fd.dimension]
    ):
        raise DecisionError(
            f"'{text}' is not a {fd.dimension} (expected a unit convertible to "
            f"{CANONICAL[fd.dimension]})"
        )
    return value, display


def validate(profile: HardwareProfile, d: Decision) -> None:
    """Raise DecisionError if the decision can't apply to this profile."""
    f = profile.fields.get(d.field_key)
    if f is None:
        raise DecisionError(f"No field '{d.field_key}' in this profile")
    if d.action == "accept":
        if f.status == FieldStatus.MISSING or f.value is None:
            raise DecisionError("Nothing to accept: enter a value or mark it not applicable")
    elif d.action == "choose":
        if not d.choice or not any(_matches(o, d.choice) for o in f.observations):
            raise DecisionError("That source reading is not part of this field")
    elif d.action == "edit":
        parse_manual(d.field_key, f, d.input or "")
    elif d.action == "not_applicable" and not f.required:
        raise DecisionError("Only required fields can be marked not applicable")
    elif d.action == "reject" and (
        not f.observations or any(o.source.method not in AI_METHODS for o in f.observations)
    ):
        raise DecisionError("Only AI suggestions can be rejected; edit the value instead")


# ------------------------------------------------------------------ apply


def _apply_one(f: ProfileField, d: Decision) -> ProfileField:
    f = f.model_copy(deep=True)
    who = f"{d.decided_by}" + (f" (carried from v{d.carried_from})" if d.carried_from else "")
    if d.action == "accept":
        f.status = FieldStatus.APPROVED
        f.note = f"Accepted by {who}"
    elif d.action == "choose":
        chosen = next(o for o in f.observations if _matches(o, d.choice or {}))
        f.observations = [chosen] + [o for o in f.observations if o is not chosen]
        f.value, f.display = chosen.value, chosen.display
        f.conditions = chosen.conditions
        f.status = FieldStatus.APPROVED
        f.note = f"{who} chose {chosen.source.file_name}"
    elif d.action == "edit":
        value, display = parse_manual(f.key, f, d.input or "")
        manual = Observation(
            value=value,
            display=display,
            source=Provenance(
                file_id=None,
                file_name=f"Gate 1 edit by {d.decided_by}",
                file_kind="manual",
                locator=f"field={f.key}",
                raw_text=d.input or "",
                method=Method.MANUAL,
            ),
        )
        f.observations = [manual, *f.observations]
        f.value, f.display = value, display
        f.status = FieldStatus.EDITED
        f.note = f"Edited by {who}"
    elif d.action == "not_applicable":
        f.value, f.display = None, "Not applicable"
        f.status = FieldStatus.APPROVED
        f.note = f"Marked not applicable by {who}"
    elif d.action == "reject":
        f.value, f.display = None, REJECTED
        f.status = FieldStatus.APPROVED
        f.note = f"AI suggestion rejected by {who}"
    if d.note:
        f.note = f"{f.note}: {d.note}"
    return f


def apply_decisions(profile: HardwareProfile, decisions: list[Decision]) -> HardwareProfile:
    """The profile as the engineer has reviewed it so far. Decisions that no longer fit
    (e.g. the chosen observation disappeared) are skipped, leaving the field open."""
    out = profile.model_copy(deep=True)
    for d in decisions:
        f = out.fields.get(d.field_key)
        if f is None:
            continue
        try:
            validate(out, d)
        except DecisionError:
            continue
        out.fields[d.field_key] = _apply_one(f, d)
    refresh_checks(out)
    out.stats = count_stats(out)
    return out


def open_items(profile: HardwareProfile) -> list[str]:
    """Field keys that block approval."""
    return [k for k, f in profile.fields.items() if f.status in OPEN_STATUSES]


def finalize(reviewed: HardwareProfile) -> HardwareProfile:
    """Freeze a reviewed profile at approval: everything not decided individually was
    approved as extracted."""
    if open_items(reviewed):
        raise DecisionError("Profile still has open items")
    out = reviewed.model_copy(deep=True)
    # Rejected AI suggestions are not part of the approved product (the decision is
    # still in the audit trail).
    out.fields = {k: f for k, f in out.fields.items() if f.display != REJECTED}
    for f in out.fields.values():
        if f.status == FieldStatus.EXTRACTED:
            f.status = FieldStatus.APPROVED
    out.stats = count_stats(out)
    return out


# ------------------------------------------------------------------ carry forward


def _fingerprint(f: ProfileField) -> tuple:
    return tuple(
        sorted((str(o.source.file_id), o.source.locator, o.display) for o in f.observations)
    )


def carry_forward(
    old: HardwareProfile, old_decisions: list[Decision], new: HardwareProfile, old_version: int
) -> list[Decision]:
    """Decisions from the previous version that still apply: same field, same readings
    from the same files. Anything that changed has to be reviewed again."""
    carried = []
    for d in old_decisions:
        a, b = old.fields.get(d.field_key), new.fields.get(d.field_key)
        if a is None or b is None or _fingerprint(a) != _fingerprint(b):
            continue
        c = d.model_copy(update={"carried_from": d.carried_from or old_version})
        try:
            validate(new, c)
        except DecisionError:
            continue
        carried.append(c)
    return carried
