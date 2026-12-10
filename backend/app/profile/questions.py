"""The question sheet for the hardware team: every check and value a reviewer sent to
them at Gate 1, in plain words, with where each value came from."""

from pydantic import BaseModel

from app.profile.review import ASKED
from app.profile.schema import HardwareProfile


class QuestionValue(BaseModel):
    label: str
    value: str | None
    source: str | None


class Question(BaseModel):
    number: int
    text: str
    values: list[QuestionValue]


def _value(profile: HardwareProfile, key: str) -> QuestionValue | None:
    f = profile.fields.get(key)
    if f is not None:
        first = f.observations[0] if f.observations else None
        src = f"{first.source.file_name} · {first.source.locator}" if first else None
        return QuestionValue(label=f.label, value=first.display if first else None, source=src)
    gone = next((x for x in profile.left_out if x.key == key), None)
    if gone is not None:
        return QuestionValue(label=gone.label, value=gone.was, source=None)
    return None


def questions(profile: HardwareProfile) -> list[Question]:
    out: list[Question] = []
    covered: set[str] = set()
    for w in profile.warnings:
        if w.resolution != "ask":
            continue
        values = [v for k in w.fields if (v := _value(profile, k)) is not None]
        covered.update(w.fields)
        out.append(Question(number=len(out) + 1, text=w.message, values=values))
    # Single values sent on their own (not as part of a check).
    held = [f.key for f in profile.fields.values() if f.value is None and f.display == ASKED]
    held += [x.key for x in profile.left_out if x.reason == "ask"]
    for key in dict.fromkeys(held):
        if key in covered:
            continue
        v = _value(profile, key)
        if v is None:
            continue
        text = f"Please confirm {v.label}: the files say {v.value or 'nothing'}. Is that right?"
        out.append(Question(number=len(out) + 1, text=text, values=[v]))
    return out
