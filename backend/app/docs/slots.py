"""The slot contract: LLM prose refers to values only as {{key}} placeholders.

`check` finds contract violations in the LLM's raw text; `render` swaps placeholders
for the approved values. Tables never pass through here: code renders them.
"""

import difflib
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
    r"|sec|secs|seconds?|minutes?|mins"  # "hold BOOT for 5 seconds" is a value too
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
# "pin 3", "pins 1 and 2", "pins 1 (RS485_A) and 2 (RS485_B)", "steps 2-4"
_PIN_NUM = re.compile(
    r"\b(?:pins?|step|steps|section)\s+\d+(?:\s*\([^)\n]{0,30}\))?"
    r"(?:\s*(?:and|or|to|-|–|,)\s*\d+(?:\s*\([^)\n]{0,30}\))?)*",
    re.I,
)
_CODE = re.compile(r"`[^`]*`")
# Standard names are not values: "IEC 61000-4-2", "ISO 11898-2", "EN 55032".
_STANDARD = re.compile(
    r"\b(?:IEC|EN|ISO|IEEE|UL|ANSI|EIA|TIA|DIN|CISPR)[ /-]?\d+(?:[-.:]\d+)*", re.I
)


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
    text = _STANDARD.sub(" ", text)
    text = _LIST_NUM.sub(" ", text)
    return _PIN_NUM.sub(" ", text)


# Words that mention a topic even without its value. A field left out at Gate 1 must not
# come back in prose ("isolated RS485" after the isolation rating was removed).
TOPIC_TERMS = {
    "protection.isolation": r"\b(?:isolat\w*|galvanic\w*)",
    "protection.esd": r"\b(?:ESD|electrostatic)\b",
    "compliance.certifications": r"\b(?:CE|FCC|UL|RoHS|REACH|ATEX|IECEx|certif\w*)\b",
    "reliability.mtbf": r"\b(?:MTBF|mean time between failures?)\b",
}


def _left_out_key(key: str, left_out: dict[str, str]) -> str | None:
    """The left-out field a placeholder belongs to ({{x.max}} belongs to x)."""
    for k in (key, key.rsplit(".", 1)[0]):
        if k in left_out:
            return k
    return None


def left_out_issues(raw: str, left_out: dict[str, str]) -> list[Issue]:
    """Mentions of a field the reviewer left out of the documents at Gate 1."""
    text = SLOT_RE.sub(" ", raw)
    out = []
    for key, label in left_out.items():
        pattern = TOPIC_TERMS.get(key, rf"\b{re.escape(label)}\b")
        m = re.search(pattern, text, re.I)
        if m:
            out.append(
                Issue(
                    "error",
                    "left_out_claim",
                    f"'{m.group(0)}' mentions {label}, which the reviewer left out of the "
                    "documents at Gate 1. Remove every mention of it.",
                )
            )
    return out


# Installation advice the files never give. A model writes it from habit ("connect to earth
# ground", "shielded and grounded at both ends"); on a board whose GND is the supply return
# it is wrong, and it reads as an engineering requirement.
_EARTH = re.compile(
    r"\b(?:earth(?:ed|ing)?(?:\s+ground)?|protective\s+(?:earth|ground)|chassis\s+ground|"
    r"grounded\s+at\s+both\s+ends|shield(?:ed|ing|s)?)\b",
    re.I,
)
_CABLE_PORT = re.compile(r"\b(?:USB(?:-C)?|Ethernet|RJ-?45)\b", re.I)
_WIRE_VERB = re.compile(
    r"\b(?:connect(?:ed|ing|s)?|wire[ds]?|wiring|solder(?:ed)?|attach(?:ed)?|use)\b", re.I
)
_PIN_WORD = re.compile(r"\bpins?\s+[A-Z]?\d", re.I)


def practice_issues(raw: str, facts: dict[str, Fact]) -> list[Issue]:
    """Engineering advice the approved facts don't support."""
    text = SLOT_RE.sub(" ", raw)
    out = []
    known = " ".join(f.display for f in facts.values()).lower()
    m = _EARTH.search(text)
    if m and "earth" not in known and "shield" not in known:
        out.append(
            Issue(
                "error",
                "unsupported_practice",
                f"'{m.group(0)}': no file asks for an earth or shield connection, and GND on the "
                "connectors is the supply or signal return. Remove this advice.",
            )
        )
    for sentence in re.split(r"(?<=[.!?])\s+", text):
        if (
            _CABLE_PORT.search(sentence)
            and _WIRE_VERB.search(sentence)
            and _PIN_WORD.search(sentence)
        ):
            port = _CABLE_PORT.search(sentence).group(0)  # type: ignore[union-attr]
            out.append(
                Issue(
                    "error",
                    "unsupported_practice",
                    f"'{sentence.strip()[:80]}': a {port} port takes a ready-made cable. "
                    "Say to plug the cable in; don't tell anyone to connect or wire its pins.",
                )
            )
            break
    return out


def unknown_key_message(key: str, facts: dict[str, Fact]) -> str:
    """Say what is wrong with an invented key and which real keys are close, so the retry
    can fix it. A group name ({{interface.rs485}}) is a name, not a value: plain text."""
    msg = f"{{{{{key}}}}} is not a key in the FACTS list."
    children = sorted(k for k in facts if k.startswith(key + "."))
    if children:
        shown = ", ".join(f"{{{{{k}}}}}" for k in children[:4])
        return (
            f"{msg} It is a group, not a value: for a value use one of {shown}; to name the "
            "interface or part (RS485, CAN, USB...), write the name as plain text."
        )
    close = difflib.get_close_matches(key, list(facts), n=3, cutoff=0.6)
    if close:
        return f"{msg} Did you mean {', '.join(f'{{{{{k}}}}}' for k in close)}?"
    return f"{msg} Remove it, or use a key that is listed."


def check(
    raw: str,
    facts: dict[str, Fact],
    must_mention: tuple[str, ...] = (),
    evidence: str | None = None,
    left_out: dict[str, str] | None = None,
) -> CheckResult:
    res = CheckResult()
    if not raw.strip():
        res.issues.append(Issue("error", "empty", "The section is empty"))
        return res
    keys = list(dict.fromkeys(m.group(1) for m in SLOT_RE.finditer(raw)))
    res.used_keys = [k for k in keys if k in facts]
    left_out = left_out or {}
    for k in keys:
        if k in facts:
            continue
        gone = _left_out_key(k, left_out)
        if gone is not None:
            msg = (
                f"{{{{{k}}}}}: {left_out[gone]} was left out of the documents at Gate 1. "
                "Do not mention it at all."
            )
            res.issues.append(Issue("error", "left_out_claim", msg))
        else:
            res.issues.append(Issue("error", "unknown_key", unknown_key_message(k, facts)))
    res.issues += [
        i
        for i in left_out_issues(raw, left_out)
        if i.message not in {x.message for x in res.issues}
    ]
    res.issues += practice_issues(raw, facts)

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
    if evidence is not None:
        res.issues += claim_issues(raw, evidence)
    missing = [k for k in must_mention if k in facts and k not in res.used_keys]
    if missing:
        res.issues.append(
            Issue("warning", "not_mentioned", f"Expected but not mentioned: {', '.join(missing)}")
        )
    return res


# Claims a writer likes to add that need support in the approved profile. A term whose
# evidence pattern is "!" (accessories, warranties) is never backed by a spec sheet; with
# None, the term itself must appear in the profile.
CLAIMS: tuple[tuple[str, str | None, str], ...] = (
    (
        r"\b(?:provided|included|supplied|comes? with|in the box)\b[^.\n]{0,40}?"
        r"\b(?:brackets?|screws?|cables?|adapters?|clips?|kits?|accessor\w+|power suppl\w+)",
        "!",
        "says an accessory is included",
    ),
    (r"\bmounting brackets?\b", r"bracket", "mentions mounting brackets"),
    (r"\b(?:warranty|guarantee\w*)\b", "!", "mentions a warranty"),
    (r"\b(?:galvanic\w*|isolat\w+)\b", r"isolat|galvanic", "claims isolation"),
    (r"\bCAN[ -]?FD\b", r"CAN[ -]?FD", "claims CAN FD"),
    (r"\bModbus(?:[ -]?(?:RTU|TCP))?\b", None, "claims a protocol"),
    (r"\b(?:CE|FCC|UL|RoHS|REACH|ATEX|IECEx)\b", None, "claims a certification"),
    (
        r"\b(?:certified|compliant|approved to)\b",
        r"compliance\.|certif|complian",
        "claims compliance",
    ),
    (r"\b(?:waterproof|water[- ]resistant|dust[- ]?proof|IP\d\d)\b", None, "claims protection"),
    (r"\b(?:surge|EFT|burst|lightning)\b", None, "claims surge protection"),
    (r"\breverse[- ]polarity\b", r"reverse[- ]polarity", "claims reverse-polarity protection"),
    (
        r"\b(?:short[- ]circuit|over-?current|over-?voltage|thermal shutdown)\b",
        None,
        "claims a protection feature",
    ),
    (
        r"\b(?:hot[- ]?swap\w*|redundan\w+|bootloader|OTA|over[- ]the[- ]air|encrypt\w*|TLS|"
        r"Wi-?Fi|Bluetooth|Ethernet|PoE|LTE|GPS|PROFINET|EtherCAT)\b",
        None,
        "claims a feature",
    ),
)


def claim_issues(raw: str, evidence: str) -> list[Issue]:
    """Product claims in the text that nothing in the approved profile backs up."""
    text = SLOT_RE.sub(" ", raw)
    found: dict[str, str] = {}
    for pattern, need, what in CLAIMS:
        for m in re.finditer(pattern, text, re.I):
            term = m.group(0)
            if need == "!":
                ok = False
            elif need is None:
                ok = re.search(rf"\b{re.escape(term)}\b", evidence, re.I) is not None
            else:
                ok = re.search(need, evidence, re.I) is not None
            if not ok:
                found.setdefault(term.lower(), f"'{term}' ({what})")
    if not found:
        return []
    return [
        Issue(
            "warning",
            "unsupported_claim",
            "Not backed by the approved profile: "
            + "; ".join(list(found.values())[:6])
            + ". Remove it or check the source files.",
        )
    ]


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
        # A part's datasheet value (component.*) is never a product value: "3.3 V" for a
        # probe supply must not become the Ethernet chip's 3.135-3.465 V supply range.
        if f.value is None or f.value.unit not in _DIMENSION_OF or key.startswith("component."):
            continue
        typed = parse_measure(text, dimension=_DIMENSION_OF[f.value.unit])
        if typed is None or typed.is_empty() or not _same_shared(typed, f.value):
            continue
        # One typed number stands for the whole value only when that is a single number
        # too; otherwise it can only be a part ({{x.typ}}, {{x.max}}), listed after it.
        if _count(typed) == 1 and _count(f.value) > 1:
            continue
        return key
    return None


def _count(m: Measure) -> int:
    return sum(x is not None for x in (m.min, m.typ, m.max))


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


# Words around a placeholder that already say "maximum" / "minimum": the value is then
# printed bare, so "a maximum of {{power.consumption}}" never reads "maximum of 2 W maximum".
_MAX_BEFORE = re.compile(
    r"(?:\bmax(?:imum)?\.?|\bup to|\bat most|\bno more than|\bnot (?:to )?exceed(?:ing)?|"
    r"\blimited to|\bpeak|\bmax(?:imum)? of)\s*(?:of\s*)?$",
    re.I,
)
_MIN_BEFORE = re.compile(r"(?:\bmin(?:imum)?\.?|\bat least|\bno less than)\s*(?:of\s*)?$", re.I)
_LIMIT_AFTER = re.compile(r"^\s*\(?\s*(?:max(?:imum)?|min(?:imum)?)\b\.?\)?", re.I)


def render(raw: str, facts: dict[str, Fact]) -> str:
    """Replace every known placeholder with its approved display value.

    The first time a section uses a value that has conditions ("IEC 61000-4-2 contact,
    RS485 lines"), they are printed with it, so a limit is never stated more broadly
    than the source states it."""
    out: list[str] = []
    pos = 0
    conditioned: set[str] = set()
    for m in SLOT_RE.finditer(raw):
        out.append(raw[pos : m.start()])
        pos = m.end()
        key = m.group(1)
        f = facts.get(key)
        if f is None:
            out.append(m.group(0))
            continue
        text = f.display
        before = "".join(out)[-40:]
        after = raw[pos : pos + 20]
        if f.bare and (
            _MAX_BEFORE.search(before) or _MIN_BEFORE.search(before) or _LIMIT_AFTER.match(after)
        ):
            text = f.bare  # "up to {{x}}" -> "up to 2 W"; "{{x}} max" -> "2 W max"
        base = key.rsplit(".", 1)[0] if key.endswith((".min", ".typ", ".max")) else key
        cond = f.conditions or (facts[base].conditions if base in facts else None)
        if cond and base not in conditioned and cond.lower() not in raw.lower():
            conditioned.add(base)
            if cond[:1].isupper() and cond[1:2].islower():
                cond = cond[0].lower() + cond[1:]  # "Reverse-polarity protected" mid-sentence
            text = f"{text[:-1]}; {cond})" if text.endswith(")") else f"{text} ({cond})"
        out.append(text)
    out.append(raw[pos:])
    return "".join(out)
