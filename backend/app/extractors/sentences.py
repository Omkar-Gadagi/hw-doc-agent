"""Known values stated in a requirement sentence: "The unit shall accept a supply voltage of
18 V to 60 V DC." Only used for a known field named right before its value. A sentence can
always mean something narrower than it looks, so these readings never win over a table and
an engineer confirms them at Gate 1 (Method.SENTENCE)."""

import re

from app.extractors.base import ExtractionResult, InputFile, RawField
from app.profile.catalog import BY_KEY, CATALOG, words_of
from app.profile.reading import read_value
from app.profile.schema import Method
from app.profile.units import format_measure

_SPLIT = re.compile(r"(?<=[.;!?])\s+(?=[A-Z0-9])|\n+")
# Sentences about something other than the product's normal rating.
_NARROWER = re.compile(
    r"\b(?:withstand|surge|transient|dump|for \d+ ?(?:ms|s|sec|min)|exceeds?|below|above|falls?|"
    r"drops?|trip|alarm|fault|fail|shut ?down|cut-?off|threshold|test(?:ed)?|sensors?|relays?|"
    r"motor|outputs?|simulat\w+|not)\b",
    re.I,
)
_LINK = (
    r"(?:\s+(?:range|rating))?\s*(?:shall be|should be|must be|will be|is|are|of|from|between|"
    r"range of|[:=]|[-–](?=\s))?\s*(?:from|between|of|up to|a)?\s*"
)


def _names() -> list[tuple[re.Pattern[str], object]]:
    out = []
    for fd in CATALOG:
        if not fd.dimension or fd.kind != "measure":
            continue
        for alias in sorted(fd.aliases, key=len, reverse=True):
            if len(words_of(alias)) >= 2:
                name = r"[\s-]+".join(re.escape(w) for w in alias.split())
                value = r"(?P<v>(?:up to\s+)?[-+±−]?\s?\d[^;]*)"
                out.append((re.compile(rf"(?P<pre>\w+\s+)?\b{name}{_LINK}{value}", re.I), fd))
    return out


_NAMES = _names()


_FIRMWARE = re.compile(
    r"\b(?:firmware|fw)\s+(?:version|ver\.?|release)\s*(?:is|:|=)?\s*(v?\d+(?:\.\d+){1,3}\w*)", re.I
)
_OPERATING_SUPPLY = re.compile(
    r"\b(?:unit|device|product|controller)\s+shall\s+operate\s+from\s+"
    r"(?P<value>[-+\d][^;]{0,90})",
    re.I,
)


def extract_sentences(file: InputFile, text: str, res: ExtractionResult, locator: str) -> None:
    if len(found := set(_FIRMWARE.findall(text))) == 1:  # two versions named: which one?
        fd, v = BY_KEY["firmware.version"], found.pop()
        src = file.prov(locator, f"firmware version {v}", method=Method.SENTENCE, conf=0.6)
        res.fields.append(RawField(fd.key, fd.label, fd.category, v, v, src, fd.required))
    for s in _SPLIT.split(text):
        s = " ".join(s.split())
        if not 15 <= len(s) <= 300 or _NARROWER.search(s):
            continue
        supply = _OPERATING_SUPPLY.search(s)
        if supply:
            r = read_value(supply.group("value").rstrip(" ."), dimension="voltage")
            if r.measure is not None and r.measure.unit == "V":
                fd = BY_KEY["power.input_voltage"]
                res.fields.append(
                    RawField(
                        fd.key,
                        fd.label,
                        fd.category,
                        r.measure,
                        format_measure(r.measure),
                        file.prov(locator, s, method=Method.SENTENCE, conf=0.6),
                        fd.required,
                        r.note,
                    )
                )
                continue
        for pattern, fd in _NAMES:
            m = pattern.search(s)
            if not m:
                continue
            r = read_value(m.group("v").rstrip(" ."), dimension=fd.dimension)
            if r.measure is None or (r.note and len(r.note) > 40):
                break
            res.fields.append(
                RawField(
                    fd.key, fd.label, fd.category, r.measure, format_measure(r.measure),
                    file.prov(locator, s, method=Method.SENTENCE, conf=0.6), fd.required, r.note,
                )
            )  # fmt: skip
            break
