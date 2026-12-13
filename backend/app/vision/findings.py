"""Turn vision readings into profile suggestions and checks. Pure: no model, no DB.

Rules (architecture, "How images are used"):
- The vision model never sets an electrical value. From an image it may only suggest
  identity and user-facing items: model, hardware revision, LEDs, buttons, switches.
  Those become readings with method=vision; a field backed only by such readings is
  ai_suggested and must be accepted at Gate 1. A disagreement with a parsed value is a
  conflict, shown at Gate 1 like any other.
- Everything else it sees is checked against the parsed profile: connector labels vs the
  pin map, chip markings vs the BOM. Mismatches become warnings and are marked on the image.
"""

import re

from app.extractors.base import InputFile, RawField
from app.profile.schema import (
    BomLine,
    ExtractionWarning,
    ImageFindings,
    ImageItem,
    Method,
    Pin,
)
from app.vision.schema import VisionAnalysis

CONFIDENCE = 0.5
_REF = re.compile(r"\b((?:J|P|CN|X|U|IC|Q|SW|S|D|LED|K|Y)\d{1,3})\b", re.I)
_REV = re.compile(r"\bREV(?:ISION)?\.?\s*:?\s*([A-Z0-9]{1,3}(?:\.\d{1,2})?)\b", re.I)
_MODEL_TOKEN = re.compile(r"\b([A-Z]{2,}[A-Z0-9]*-?\d{2,}[A-Z0-9-]*)\b")

UI_FIELDS = {  # reading list -> (field key, label, image item kind)
    "leds": ("ui.leds", "LED indicators", "led"),
    "buttons": ("ui.buttons", "Buttons", "button"),
    "switches": ("ui.switches", "Switches", "switch"),
}


def norm(s: str) -> str:
    return re.sub(r"[^A-Z0-9]", "", s.upper())


def ref_of(label: str) -> str | None:
    """'J4 USB-C' -> 'J4'; 'U3' -> 'U3'."""
    m = _REF.search(label or "")
    return m.group(1).upper() if m else None


def same_part(marking: str, bom: BomLine) -> bool:
    """A chip marking is usually a prefix of the orderable part number (MAX3485 vs
    MAX3485ESA+), or the other way round for short BOM values."""
    m = norm(marking)
    if len(m) < 3:
        return True  # nothing legible to compare
    for cand in (bom.mpn, bom.value):
        c = norm(cand or "")
        if len(c) < 3:
            continue
        if c.startswith(m) or m.startswith(c):
            return True
        # Past the shared part the marking may only go on with digits (a date or lot code:
        # MAX3485E 2134 vs MAX3485ESA+). A different letter is a different variant or grade
        # (KSZ8081RNB, industrial, vs KSZ8081RNACA, commercial).
        k = _shared_prefix(m, c)
        if k >= 6 and m[k:].isdigit():
            return True
    return False


def _shared_prefix(a: str, b: str) -> int:
    n = 0
    for x, y in zip(a, b, strict=False):
        if x != y:
            break
        n += 1
    return n


def box_fraction(box: list[float] | None, width: int, height: int) -> list[float] | None:
    """Model boxes -> fractions of the image. Accepts pixels, 0-1 or 0-1000 coordinates."""
    if not box or width <= 0 or height <= 0:
        return None
    x0, y0, x1, y1 = box
    if max(box) <= 1.0:
        sx, sy = 1.0, 1.0
    elif max(x0, x1) > width * 1.05 or max(y0, y1) > height * 1.05:
        sx = sy = 1000.0  # normalized 0-1000 (some models)
    else:
        sx, sy = float(width), float(height)
    fx0, fx1 = sorted((x0 / sx, x1 / sx))
    fy0, fy1 = sorted((y0 / sy, y1 / sy))
    clamp = lambda v: round(min(1.0, max(0.0, v)), 4)  # noqa: E731
    out = [clamp(fx0), clamp(fy0), clamp(fx1), clamp(fy1)]
    return out if out[2] > out[0] and out[3] > out[1] else None


def _bbox_locator(bbox: list[float] | None) -> str:
    return "bbox=" + ",".join(f"{v:.3f}" for v in bbox) if bbox else "image"


def apply_vision(
    analyses: list[tuple[InputFile, VisionAnalysis]],
    pins: list[Pin],
    bom: list[BomLine],
    parsed_fields: list[RawField],
) -> tuple[list[RawField], list[ImageFindings], list[ExtractionWarning]]:
    """Readings, per-image findings and warnings from the analyzed images."""
    fields: list[RawField] = []
    images: list[ImageFindings] = []
    warnings: list[ExtractionWarning] = []

    pin_connectors = {p.connector.upper() for p in pins}
    bom_by_ref = {r.upper(): line for line in bom for r in line.refs}
    known_models = {norm(str(f.value)) for f in parsed_fields if f.key == "product.model"}
    part_tokens = {norm(x) for line in bom for x in (line.mpn, line.value) if x}
    seen_connectors: set[str] = set()
    pcb_images = 0

    for file, a in analyses:
        if a.type != "image" or a.reading is None:
            continue
        r, w, h = a.reading, a.width, a.height
        if file.kind == "pcb_image":
            pcb_images += 1
        items: list[ImageItem] = []

        def reading(key: str, label: str, value: str, raw: str, bbox, *, f: InputFile = file):
            fields.append(
                RawField(
                    key,
                    label,
                    key.split(".", 1)[0] if key.startswith("ui.") else "product",
                    value,
                    value,
                    f.prov(_bbox_locator(bbox), raw, method=Method.VISION, conf=CONFIDENCE),
                )
            )

        # Connectors vs pin map
        for c in r.connectors:
            ref = ref_of(c.label)
            if not ref:
                continue
            seen_connectors.add(ref)
            bbox = box_fraction(c.box, w, h)
            if ref in pin_connectors:
                items.append(
                    ImageItem(kind="connector", label=ref, text=c.type, bbox=bbox, check="match")
                )
            else:
                note = f"{ref} is on {file.name} but not in the pin map"
                items.append(
                    ImageItem(
                        kind="connector",
                        label=ref,
                        text=c.type,
                        bbox=bbox,
                        check="only_image",
                        note=note,
                    )
                )
                warnings.append(
                    ExtractionWarning(code="image_check", message=note, file_name=file.name)
                )

        # Component markings vs BOM
        for comp in r.components:
            ref = ref_of(comp.ref)
            if not ref:
                continue
            bbox = box_fraction(comp.box, w, h)
            line = bom_by_ref.get(ref)
            marking = (comp.marking or "").strip()
            if line is None:
                note = f"{ref} is on {file.name} but not in the BOM"
                items.append(
                    ImageItem(
                        kind="component",
                        label=ref,
                        text=marking,
                        bbox=bbox,
                        check="only_image",
                        note=note,
                    )
                )
                warnings.append(
                    ExtractionWarning(code="image_check", message=note, file_name=file.name)
                )
            elif marking and not same_part(marking, line):
                expected = line.mpn or line.value or "?"
                note = f"{ref} is marked '{marking}' on {file.name}, but the BOM lists {expected}"
                items.append(
                    ImageItem(
                        kind="component",
                        label=ref,
                        text=marking,
                        bbox=bbox,
                        check="mismatch",
                        note=note,
                    )
                )
                warnings.append(
                    ExtractionWarning(
                        code="image_check",
                        message=note,
                        file_name=file.name,
                        locator=_bbox_locator(bbox),
                    )
                )
            else:
                items.append(
                    ImageItem(
                        kind="component", label=ref, text=marking or None, bbox=bbox, check="match"
                    )
                )

        # LEDs, buttons, switches -> ui.* suggestions
        for attr, (key, label, kind) in UI_FIELDS.items():
            found = [x for x in getattr(r, attr) if x.label.strip()]
            for x in found:
                bbox = box_fraction(x.box, w, h)
                items.append(ImageItem(kind=kind, label=x.label.strip(), text=x.color, bbox=bbox))
            if found:
                names = [x.label.strip() + (f" ({x.color})" if x.color else "") for x in found]
                value = ", ".join(dict.fromkeys(names))
                reading(key, label, value, value, None)

        # Printed text: revision and model
        for mk in r.markings:
            text = mk.text.strip()
            if not text:
                continue
            bbox = box_fraction(mk.box, w, h)
            items.append(ImageItem(kind="marking", label=text, bbox=bbox))
            rev = _REV.search(text)
            if rev:
                reading("product.revision", "Hardware revision", rev.group(1).upper(), text, bbox)
            for tok in _MODEL_TOKEN.findall(text.upper()):
                t = norm(tok)
                if t in known_models or (
                    not known_models and t not in part_tokens and not ref_of(tok)
                ):
                    reading("product.model", "Model / part number", tok, text, bbox)
                    break

        images.append(
            ImageFindings(
                file_id=file.file_id,
                file_name=file.name,
                kind=file.kind,
                model=a.model,
                width=w,
                height=h,
                items=items,
                summary=r.summary,
            )
        )

    if pcb_images:
        for ref in sorted(pin_connectors - seen_connectors):
            warnings.append(
                ExtractionWarning(
                    code="image_check",
                    message=f"{ref} is in the pin map but was not found on any PCB image",
                )
            )
    return fields, images, warnings
