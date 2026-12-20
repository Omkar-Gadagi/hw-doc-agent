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
  remove          any value that is wrong or must not be published: left out of every
                  document (the decision and the file value stay in the audit trail)
  ask             a value the hardware team must confirm: held out of every document and
                  listed on the question sheet until someone answers

Engineering checks are answered with decisions too, on the key "check:<id>":
  ok              the engineer confirms the finding is not a problem
  ask             a question for the hardware team; the values it is about are held out
                  of documents until it is answered
"""

from datetime import datetime
from typing import Literal

from pydantic import BaseModel

from app.extractors.fields import value_and_note, value_from_text
from app.profile.catalog import BY_KEY, FieldDef
from app.profile.checks import refresh as refresh_checks
from app.profile.conditions import parse_conditions
from app.profile.reading import mentions
from app.profile.schema import (
    AI_METHODS,
    OPEN_STATUSES,
    FieldStatus,
    HardwareProfile,
    LeftOut,
    Measure,
    Method,
    Observation,
    ProfileField,
    Provenance,
    count_stats,
)
from app.profile.units import CANONICAL

Action = Literal["accept", "choose", "edit", "not_applicable", "reject", "remove", "ask", "ok"]
REJECTED = "Rejected (AI suggestion)"
REMOVED = "Left out of documents"
ASKED = "Waiting for the hardware team"
CHECK_PREFIX = "check:"
_LEFT_OUT = {REJECTED: "rejected", REMOVED: "removed", ASKED: "ask"}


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
        dim = fd.dimension if fd else None
        # "5 A continuous, 10 A peak": the right kind of value, said in words. Keep them.
        if dim and mentions(text, dim):
            return value, display
        what = f"a {dim} (a number in {CANONICAL[dim]})" if dim in CANONICAL else "a number"
        raise DecisionError(f"Could not read {what} from '{text}'")
    return value, display


def validate(profile: HardwareProfile, d: Decision) -> None:
    """Raise DecisionError if the decision can't apply to this profile."""
    if d.field_key.startswith(CHECK_PREFIX):
        if d.action not in ("ok", "ask"):
            raise DecisionError("A check can only be confirmed or sent to the hardware team")
        wid = d.field_key.removeprefix(CHECK_PREFIX)
        if not any(w.id == wid for w in profile.warnings):
            raise DecisionError("That check is no longer in this profile")
        return
    if d.action == "ok":
        raise DecisionError("'ok' is for checks; use accept for a value")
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
    elif d.action in ("remove", "ask") and not f.observations and f.value is None:
        raise DecisionError("There is no value to leave out")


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
        f.measurement_condition = chosen.measurement_condition
        f.status = FieldStatus.APPROVED
        f.note = f"{who} chose {chosen.source.file_name}"
    elif d.action == "edit":
        value, display = parse_manual(f.key, f, d.input or "")
        manual = Observation(
            measurement_condition=parse_conditions(d.input or ""),
            conditions=value_and_note(field_def(f.key), d.input or "", None)[2],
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
        f.conditions = manual.conditions
        f.measurement_condition = manual.measurement_condition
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
    elif d.action == "remove":
        f.value, f.display = None, REMOVED
        f.status = FieldStatus.APPROVED
        f.note = f"Left out of documents by {who}"
    elif d.action == "ask":
        f.value, f.display = None, ASKED
        f.status = FieldStatus.APPROVED
        f.note = f"Sent to the hardware team by {who}"
    if d.note:
        f.note = f"{f.note}: {d.note}"
    return f


def apply_decisions(profile: HardwareProfile, decisions: list[Decision]) -> HardwareProfile:
    """The profile as the engineer has reviewed it so far. Decisions that no longer fit
    (e.g. the chosen observation disappeared) are skipped, leaving the field open."""
    out = profile.model_copy(deep=True)
    checks = [d for d in decisions if d.field_key.startswith(CHECK_PREFIX)]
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
    # Answers to checks apply to the checks as they stand after the value decisions
    # (an edit can change or clear a finding, and with it the answer's id).
    answers = {d.field_key.removeprefix(CHECK_PREFIX): d for d in checks}
    for w in out.warnings:
        d = answers.get(w.id)
        if d is None:
            continue
        w.resolution = "ok" if d.action == "ok" else "ask"
        w.resolved_by = d.decided_by
        if d.action == "ask":
            for key in w.fields:
                f = out.fields.get(key)
                if f is not None and f.value is not None:
                    hold = Decision(field_key=key, action="ask", decided_by=d.decided_by)
                    out.fields[key] = _apply_one(f, hold)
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
    # Rejected, removed and held values are not part of the approved product: no
    # document may print them. The decisions stay in the audit trail.
    left = [f for f in out.fields.values() if f.value is None and f.display in _LEFT_OUT]
    out.left_out = [
        LeftOut(
            key=f.key,
            label=f.label,
            reason=_LEFT_OUT[f.display or ""],  # type: ignore[arg-type]
            was=f.observations[0].display if f.observations else None,
            note=f.note,
        )
        for f in left
    ]
    gone = {f.key for f in left}
    out.fields = {k: f for k, f in out.fields.items() if k not in gone}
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
        if d.field_key.startswith(CHECK_PREFIX):
            # Applied only if the same finding (same id) shows up again.
            carried.append(d.model_copy(update={"carried_from": d.carried_from or old_version}))
            continue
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
