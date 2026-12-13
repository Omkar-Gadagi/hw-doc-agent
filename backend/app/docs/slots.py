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
_CABLE_PORT = re.compile(
    r"\b(?:USB(?:-C)?|Ethernet|RJ-?45)\b|\b(?:USB_D[PMN]|VBUS)\b|\b(?:TX|RX)[+-]", re.I
)
_WIRE_VERB = re.compile(
    r"\b(?:connect(?:ed|ing|s|ions?)?|wire[ds]?|wiring|solder(?:ed)?|attach(?:ed)?|use)\b", re.I
)
# A pin number, or a USB / Ethernet signal name: the cable carries those, nobody wires them.
_PIN_WORD = re.compile(r"\bpins?\s+[A-Z]?\d|\b(?:USB_D[PMN]|VBUS)\b|\b(?:TX|RX)[+-]", re.I)
_PRESS = re.compile(r"\b(?:press(?:ing)?|hold(?:ing)?|push(?:ing)?)\b", re.I)
# Words that name an interface, to catch "sensor connections at J3" when J3 is Ethernet.
_INTERFACE_WORDS = {
    "I2C": r"\b(?:I2C|I²C|sensors?|probe|SDA|SCL)\b",
    "RS485": r"\b(?:RS-?485|Modbus RTU)\b",
    "Ethernet": r"\b(?:Ethernet|RJ-?45|Modbus TCP)\b",
    "USB": r"\bUSB(?:-C)?\b",
    "CAN": r"\bCAN(?:\s?FD)?\b",
}
_CONNECTOR = re.compile(r"\b(J\d{1,3})\b")


_POLARITY_DAMAGE = re.compile(
    r"\b(?:wrong|reverse[d]?|incorrect)\s+polarity\b.*\bdamage|\bpolarity\b.*\bdamage",
    re.I,
)
_SUPPLY_PROTECTED = re.compile(
    r"\b(?:power\s+)?supply\b[^.]*?\b(?:is|are|be)\s+(?:\w+[- ])?(?:polarity\s+)?protected", re.I
)
# "as per the mounting instructions", "the reset procedure outlined in the documentation"
_OTHER_DOCS = re.compile(
    r"\b(?:documentation|user manual|manual|mounting instructions|installation instructions"
    r"|reset procedure)\b",
    re.I,
)
_HARDWARE_WORDS = re.compile(
    r"\b(?:front|rear|side|top)\s+panel|\b(?:LCD|OLED|display|touch\s?screen|keypad|buzzer)\b",
    re.I,
)
_FIREWALL = re.compile(
    r"\b(?:USB|I2C|RS-?485|serial|UART)\b[^.]*\bfirewall|\bfirewall\b[^.]*\b(?:USB|I2C|RS-?485|UART)\b",
    re.I,
)
_PROVIDE_ISOLATION = re.compile(
    r"\b(?:ensure|make sure|verify)\b[^.]*\b(?:is|are|be)\s+(?:properly\s+)?isolated\b", re.I
)
_PROMPT_WORDS = re.compile(r"\b(?:FACTS|PIN LIST|CONTEXT|placeholders?)\b")
_BUTTON_ACTION = re.compile(
    r"\b(?:reset|restart|reboot|factory|default settings|clear|erase|pair(?:ing)?)\b", re.I
)
_LED_PATTERN = re.compile(
    r"\b(?:blink(?:s|ing)?|flash(?:es|ing)?|solid|steady|stable|pulses?|pulsing|pattern"
    r"|activity|traffic|errors?|faults?)\b",
    re.I,
)


def _names(facts: dict[str, Fact], key: str) -> list[str]:
    """Labels from 'PWR (green), LINK (yellow)' or 'BOOT, RESET'."""
    f = facts.get(key)
    if f is None or not f.display:
        return []
    return [n for n in (re.sub(r"\(.*?\)", "", p).strip() for p in f.display.split(",")) if n]


def practice_issues(raw: str, facts: dict[str, Fact]) -> list[Issue]:
    """Engineering advice the approved facts don't support."""
    text = SLOT_RE.sub(" ", raw)
    out = []
    known = " ".join(f.display for f in facts.values()).lower()
    # An environmental limit stated as what the sensor measures ("measures humidity with a
    # range of {{environmental.humidity}}"): the limit is what the unit tolerates.
    for s in re.split(r"(?<=[.!?])\s+|\n+", raw):
        env = re.search(r"\{\{\s*(environmental\.(?:humidity|operating_temperature)[\w.]*)", s)
        name = facts.get("product.name")
        plain = s.replace(name.display, " ") if name and name.display else s  # "...Sensor Hub"
        if env and re.search(r"\b(?:measur\w*|sens(?:es|ing|or)|reads?|accuracy)\b", plain, re.I):
            out.append(
                Issue(
                    "error",
                    "unsupported_practice",
                    f"'{SLOT_RE.sub('…', s).strip()[:80]}': {env.group(1)} is what the unit "
                    "tolerates, not what it measures. Give it in its own sentence as an "
                    "operating condition.",
                )
            )
            break
    m = _PROMPT_WORDS.search(text)
    if m:
        out.append(
            Issue(
                "error",
                "unsupported_practice",
                f"'{m.group(0)}' is a word from the instructions, not for readers. Remove it.",
            )
        )
    sentences = re.split(r"(?<=[.!?])\s+", text)
    # A protection the unit has is not a job for the installer, and not a risk.
    for s in sentences:
        if _POLARITY_DAMAGE.search(s) and re.search(r"\bprotect", s, re.I):
            out.append(
                Issue(
                    "error",
                    "unsupported_practice",
                    f"'{s.strip()[:80]}': says the unit is reverse-polarity protected and that "
                    "wrong polarity can damage it. Say only that it is protected.",
                )
            )
            break
    for pattern, why in (
        (_SUPPLY_PROTECTED, "the protection is the unit's, not the power supply's. Say so."),
        (_FIREWALL, "a firewall has nothing to do with this port. Remove it."),
        (_OTHER_DOCS, "there is no other document to point to. Say it here, or leave it out."),
        (_HARDWARE_WORDS, "no file shows this on the unit. Leave it out."),
    ):
        hit = next(
            (
                s
                for s in sentences
                if (m4 := pattern.search(s)) and m4.group(0).lower() not in known
            ),
            None,
        )
        if hit:
            out.append(Issue("error", "unsupported_practice", f"'{hit.strip()[:80]}': {why}"))
    if re.search(r"\bas per\s+\{\{", raw, re.I):
        out.append(
            Issue(
                "error",
                "unsupported_practice",
                "'as per {{...}}': a value is not a source. Write 'is set to {{...}}'.",
            )
        )
    for s in sentences:
        if _PROVIDE_ISOLATION.search(s):
            out.append(
                Issue(
                    "error",
                    "unsupported_practice",
                    f"'{s.strip()[:80]}': the isolation is built into the unit; don't ask the "
                    "installer to provide it. State the rating only.",
                )
            )
            break
    # What a button does, or how an LED behaves, only when the files say it.
    for kind, key, pattern in (
        ("button", "ui.buttons", _BUTTON_ACTION),
        ("LED", "ui.leds", _LED_PATTERN),
    ):
        names = _names(facts, key)
        described = " ".join(f.display for k, f in facts.items() if not k.startswith("ui.")).lower()
        for sentence in sentences:
            bad = None
            for act in pattern.finditer(sentence):
                # The LED or button the behaviour belongs to: the nearest name before it
                # ("PWR is on and the STAT LED shows slow blinking" -> STAT).
                spots = [
                    (m.start(), n)
                    for n in names
                    for m in re.finditer(rf"\b{re.escape(n)}\b", sentence)
                ]
                before = [x for x in spots if x[0] < act.start()]
                pick = max(before) if before else min(spots, default=None)
                if pick is None:
                    continue
                name = pick[1]
                word = act.group(0).lower()
                stem = re.sub(r"(?:ing|es|ed|s)$", "", word)  # "blinking" -> "blink"
                # What the files say about this one ("STAT LED: Slow blink (1 Hz): ...").
                own = " ".join(
                    f.display
                    for k, f in facts.items()
                    if not k.startswith("ui.")
                    and re.search(rf"\b{re.escape(name.lower())}\b", f"{k} {f.label}".lower())
                ).lower()
                if stem in (own or described):
                    continue
                if name.upper() == "RESET" and word in {"reset", "restart", "reboot"}:
                    continue  # a RESET button restarts the unit: that much is safe to say
                bad = (name, act.group(0))
                break
            if bad:
                out.append(
                    Issue(
                        "error",
                        "unsupported_practice",
                        f"'{sentence.strip()[:80]}': no file says what the {bad[0]} {kind} does "
                        f"('{bad[1]}'). Name it only, or leave this out.",
                    )
                )
                break
    lines = re.split(r"(?<=[.!?])\s+|\n+", text)  # troubleshooting bullets have no full stop
    # A button the board doesn't have ("the reset button (if present)").
    have = {n.lower() for n in _names(facts, "ui.buttons")}
    for s2 in lines:
        for m in re.finditer(
            r"\b(reset|power|mode|factory|user|pairing|config)\s+button", s2, re.I
        ):
            if m.group(1).lower() not in have:
                out.append(
                    Issue(
                        "error",
                        "unsupported_practice",
                        f"'{s2.strip()[:80]}': no file shows a {m.group(1)} button"
                        + (f" (the board has: {', '.join(sorted(have)).upper()})" if have else "")
                        + ". Leave it out.",
                    )
                )
                break
        else:
            continue
        break
    # Pressing a button whose function no file describes (BOOT as a cure-all).
    described = " ".join(f.display for k, f in facts.items() if not k.startswith("ui.")).lower()
    for name in _names(facts, "ui.buttons"):
        if name.upper() == "RESET" or name.lower() in described:
            continue
        if any(f"the {name} button" in i.message for i in out):
            continue  # already reported for what it claims the button does
        hit = next(
            (s for s in lines if re.search(rf"\b{re.escape(name)}\b", s) and _PRESS.search(s)),
            None,
        )
        if hit:
            out.append(
                Issue(
                    "error",
                    "unsupported_practice",
                    f"'{hit.strip()[:80]}': no file says what the {name} button does, so don't "
                    "tell anyone to press it. Name it only, or leave this out.",
                )
            )
    # A connector tied to an interface it doesn't carry ("sensor connections at J3" when
    # J3 is the Ethernet port).
    carries = {
        k.split(".")[1]: f.display
        for k, f in facts.items()
        if k.startswith("connector.") and k.endswith(".interfaces")
    }
    for s in lines:
        refs = set(_CONNECTOR.findall(s))
        if len(refs) != 1:
            continue
        ref = refs.pop()
        if ref not in carries:
            continue
        for kind, pattern in _INTERFACE_WORDS.items():
            elsewhere = any(kind in v for c, v in carries.items() if c != ref)
            if kind not in carries[ref] and elsewhere and re.search(pattern, s, re.I):
                owner = next(c for c, v in carries.items() if kind in v)
                out.append(
                    Issue(
                        "error",
                        "wrong_connector",
                        f"'{s.strip()[:80]}': {ref} carries {carries[ref]}, not {kind}. "
                        f"{kind} is on {owner}.",
                    )
                )
                break
        else:
            continue
        break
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
            hit = _CABLE_PORT.search(sentence).group(0).upper()  # type: ignore[union-attr]
            port = (
                "USB"
                if ("USB" in hit or hit == "VBUS")
                else "Ethernet"
                if hit[:2] in {"TX", "RX"}
                else hit
            )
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


_NAME_SLOT_WORDS = {
    "the",
    "a",
    "an",
    "setting",
    "set",
    "hold",
    "holding",
    "press",
    "pressing",
    "use",
    "using",
    "via",
    "by",
    "switch",
    "turn",
    "turning",
    "enable",
    "enabling",
    "flip",
}


def is_description(value: str) -> bool:
    """A free-text spec that explains something ("On: power applied", "Hold while ...")
    rather than a value or a name."""
    return ": " in value or len(re.findall(r"[A-Za-z]{2,}", value)) >= 6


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
    # A description ("ON: 120 Ω termination enabled (...)") used as the name of a part:
    # "enabled by setting {{spec.sw1_1}} to ON", "holding the {{spec.boot_button}}".
    for m in SLOT_RE.finditer(raw):
        f = facts.get(m.group(1))
        if f is None or not is_description(f.display):
            continue
        before = raw[: m.start()].rstrip().rsplit(None, 1)[-1:] or [""]
        if before[0].lower() in _NAME_SLOT_WORDS:
            res.issues.append(
                Issue(
                    "error",
                    "unsupported_practice",
                    f"'{before[0]} {{{{{m.group(1)}}}}}': this placeholder is a whole description "
                    f"('{f.display[:50]}…'), not a name. Name the part ({f.label}) and give "
                    "the description as its own sentence.",
                )
            )
            break
    for sentence in re.split(r"(?<=[.!?])\s+|\n+", raw):  # "10/100 Mbit/s, matching 10/100 Mbit/s"
        keys = [m.group(1) for m in SLOT_RE.finditer(sentence)]
        twice = sorted({k for k in keys if keys.count(k) > 1})
        if twice:
            res.issues.append(
                Issue(
                    "error",
                    "unsupported_practice",
                    f"'{{{{{twice[0]}}}}}' is used twice in one sentence; say it once.",
                )
            )
            break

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
        if cond and _PROPERTY.search(cond):
            cond = None  # "reverse-polarity protected" describes the unit, not the value
        if cond:  # print only the parts the sentence doesn't already say ("all external ports")
            sentence_end = re.search(r"[.!?\n]|$", raw[pos:])
            rest = raw[max(0, m.start() - 120) : m.start()] + raw[pos : pos + sentence_end.start()]
            kept = [
                p for p in (x.strip() for x in cond.split(",")) if p.lower() not in rest.lower()
            ]
            cond = ", ".join(kept) or None
        if cond and base not in conditioned and cond.lower() not in raw.lower():
            conditioned.add(base)
            if cond[:1].isupper() and cond[1:2].islower():
                cond = cond[0].lower() + cond[1:]  # "Reverse-polarity protected" mid-sentence
            text = f"{text[:-1]}; {cond})" if text.endswith(")") else f"{text} ({cond})"
        # "the {{usb}} service port" with usb = "USB-C service port": don't say it twice.
        tail = text.split()
        for n in range(min(3, len(tail)), 0, -1):
            words = r"\s+".join(re.escape(w) for w in tail[-n:])
            m2 = re.match(rf"\s+{words}\b", raw[pos:], re.I)
            if m2:
                pos += m2.end()
                break
        # ...and the same before it: "IP{{ip}}" -> "IPIP54", "the USB-C {{usb}}".
        prev = out[-1]
        glued = re.search(r"([A-Za-z][\w-]*)$", prev)
        if glued and text.lower().startswith(glued.group(1).lower()):
            out[-1] = prev[: glued.start()]
        else:
            head = text.split()
            for n in range(min(3, len(head)), 0, -1):
                words = r"\s+".join(re.escape(w) for w in head[:n])
                m3 = re.search(rf"(?<![\w-]){words}\s+$", prev, re.I)
                if m3:
                    out[-1] = prev[: m3.start()]
                    break
        out.append(text)
    out.append(raw[pos:])
    return "".join(out)


# Conditions that state a property of the unit rather than when a value applies.
_PROPERTY = re.compile(r"\b(?:protected|isolated|certified|compliant)\b", re.I)
