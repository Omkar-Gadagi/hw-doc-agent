"""The slot contract: LLM prose refers to values only as {{key}} placeholders.

`check` finds contract violations in the LLM's raw text; `render` swaps placeholders
for the approved values. Tables never pass through here: code renders them.
"""

import re
from dataclasses import dataclass, field
from typing import Literal

from app.docs.facts import Fact
from app.profile.schema import Measure
from app.profile.units import CANONICAL, parse_measure

_DIMENSION_OF = {unit: dim for dim, unit in CANONICAL.items()}

SLOT_RE = re.compile(r"\{\{\s*([A-Za-z0-9_.+\-]+)\s*\}\}")

_UNITS = (
    r"(?:k|M|G|m|µ|u|n)?(?:V|A|W|Hz|bps|Ω|ohm|ohms|F|H)"
    r"|VDC|VAC|V\s?DC|V\s?AC|baud|Baud|kbaud|°\s?[CF]|ºC|℃|%|mm|cm|m|km|g|kg|s|ms|µs|us|ns"
    r"|h|hrs|hours|years|KB|MB|GB|kB|KiB|MiB|bit|bits|AWG|dB|dBm|lux|N|Nm"
)
# A quantity typed by the model: number (or range) + unit. Not part of a word ("RS485").
QUANTITY_RE = re.compile(
    rf"(?<![\w.])[-+±]?\d+(?:[.,]\d+)?(?:\s?(?:-|–|to|…)\s?[-+]?\d+(?:[.,]\d+)?)?\s?(?:{_UNITS})(?![A-Za-z0-9])"
)
# Any other standalone number (not list numbering, not "pin 3", not "J1", not "RS485").
NUMBER_RE = re.compile(r"(?<![\w.\-/])\d+(?:\.\d+)?(?![\w.%°])")
# A placeholder followed by a unit the model typed after it.
_SLOT_UNIT_RE = re.compile(rf"\{{\{{\s*([A-Za-z0-9_.+\-]+)\s*\}}\}}\s?(?:{_UNITS})(?![A-Za-z0-9])")
_LIST_NUM = re.compile(r"^\s*\d+[.)]\s", re.M)
_PIN_NUM = re.compile(r"\b(?:pins?|step|steps|section)\s+\d+(?:\s*(?:and|to|-|–|,)\s*\d+)*", re.I)
_CODE = re.compile(r"`[^`]*`")


@dataclass
class Issue:
    level: Literal["error", "warning"]
    code: str
    message: str


@dataclass
class CheckResult:
    used_keys: list[str] = field(default_factory=list)
    issues: list[Issue] = field(default_factory=list)

    @property
    def errors(self) -> list[Issue]:
        return [i for i in self.issues if i.level == "error"]


def _strip_for_numbers(text: str) -> str:
    text = SLOT_RE.sub(" ", text)
    text = _CODE.sub(" ", text)
    text = _LIST_NUM.sub(" ", text)
    return _PIN_NUM.sub(" ", text)


def check(raw: str, facts: dict[str, Fact], must_mention: tuple[str, ...] = ()) -> CheckResult:
    res = CheckResult()
    if not raw.strip():
        res.issues.append(Issue("error", "empty", "The section is empty"))
        return res
    keys = list(dict.fromkeys(m.group(1) for m in SLOT_RE.finditer(raw)))
    res.used_keys = [k for k in keys if k in facts]
    for k in keys:
        if k not in facts:
            res.issues.append(
                Issue("error", "unknown_key", f"{{{{{k}}}}} is not a key in the FACTS list")
            )

    plain = _strip_for_numbers(raw)
    typed = sorted({m.group(0).strip() for m in QUANTITY_RE.finditer(plain)})
    for q in typed:
        res.issues.append(
            Issue(
                "error",
                "typed_value",
                f"'{q}' is typed as text; use the matching {{{{key}}}} placeholder or leave it out",
            )
        )
    leftover = QUANTITY_RE.sub(" ", plain)
    bare = sorted({m.group(0) for m in NUMBER_RE.finditer(leftover)})
    if bare:
        res.issues.append(
            Issue(
                "warning",
                "bare_number",
                f"Numbers not taken from the profile: {', '.join(bare[:8])}",
            )
        )
    missing = [k for k in must_mention if k in facts and k not in res.used_keys]
    if missing:
        res.issues.append(
            Issue("warning", "not_mentioned", f"Expected but not mentioned: {', '.join(missing)}")
        )
    return res


def _same_shared(typed: Measure, approved: Measure) -> bool:
    """Every component the model typed equals the approved one (it may omit some)."""
    pairs = [(getattr(typed, c), getattr(approved, c)) for c in ("min", "typ", "max")]
    given = [(a, b) for a, b in pairs if a is not None]
    if not given or typed.unit != approved.unit:
        return False
    return all(b is not None and abs(a - b) <= 1e-6 * max(1.0, abs(b)) for a, b in given)


def match_fact(text: str, facts: dict[str, Fact]) -> str | None:
    """The fact key whose approved value equals a typed quantity ('1000 kbps' ->
    'interface.can.bitrate.max'), or None if the number is not in the profile."""
    for key, f in facts.items():  # whole values first: parts are listed after their field
        if f.value is None or f.value.unit not in _DIMENSION_OF:
            continue
        typed = parse_measure(text, dimension=_DIMENSION_OF[f.value.unit])
        if typed is not None and not typed.is_empty() and _same_shared(typed, f.value):
            return key
    return None


def autolink(raw: str, facts: dict[str, Fact]) -> tuple[str, list[tuple[str, str]]]:
    """Replace typed quantities that exactly match an approved value with that value's
    placeholder. Quantities that match nothing are left for check() to reject."""
    linked: list[tuple[str, str]] = []
    parts = re.split(r"(\{\{[^}]*\}\}|`[^`]*`)", raw)  # never touch slots or code
    for i in range(0, len(parts), 2):

        def sub(m: re.Match[str]) -> str:
            key = match_fact(m.group(0), facts)
            if key is None:
                return m.group(0)
            linked.append((m.group(0).strip(), key))
            lead = m.group(0)[: len(m.group(0)) - len(m.group(0).lstrip())]
            return f"{lead}{{{{{key}}}}}"

        parts[i] = QUANTITY_RE.sub(sub, parts[i])
    text = "".join(parts)

    # "{{interface.can.bitrate}} kbps": the value already carries its unit; drop the repeat.
    def drop_unit(m: re.Match[str]) -> str:
        f = facts.get(m.group(1))
        if f is None or f.value is None:
            return m.group(0)
        linked.append((m.group(0).strip(), m.group(1)))
        return "{{" + m.group(1) + "}}"

    return _SLOT_UNIT_RE.sub(drop_unit, text), linked


def render(raw: str, facts: dict[str, Fact]) -> str:
    """Replace every known placeholder with its approved display value."""

    def sub(m: re.Match[str]) -> str:
        f = facts.get(m.group(1))
        return f.display if f else m.group(0)

    return SLOT_RE.sub(sub, raw)
