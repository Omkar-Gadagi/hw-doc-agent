"""Run the vision model on one file: an image, or the pages of a scanned PDF."""

import json
import re
from collections.abc import Callable
from pathlib import Path

import pymupdf

from app.extractors.pdf_layout import classify_pdf_pages
from app.vision import prompts
from app.vision.schema import PageText, VisionReading

MAX_SIDE = 1280  # px sent for the whole board (VLM_MAX_SIDE overrides it)
MAX_PAGES = 6
ZOOM_MAX = 16  # close-ups per image (components first, then connectors)
ZOOM_SIDE = 640  # px: longest side of a close-up sent to the model
ZOOM_MARGIN = 0.25  # extra border around the box, as a fraction of its size

# (prompt, png bytes) -> model text. The job passes the real client; tests pass a fake.
VisionCall = Callable[[str, bytes], str]


class VisionParseError(ValueError):
    pass


def _fit(width: int, height: int, max_side: int = MAX_SIDE) -> float:
    return min(1.0, max_side / max(width, height, 1))


def image_png(path: Path, max_side: int = MAX_SIDE) -> tuple[bytes, int, int]:
    """The image as PNG, scaled down so its longest side is at most max_side."""
    pix = pymupdf.Pixmap(str(path))
    if pix.alpha or pix.n > 3:
        pix = pymupdf.Pixmap(pymupdf.csRGB, pix)  # drop alpha / CMYK
    scale = _fit(pix.width, pix.height, max_side)
    if scale < 1.0:
        pix = pymupdf.Pixmap(pix, int(pix.width * scale), int(pix.height * scale), None)
    return pix.tobytes("png"), pix.width, pix.height


def pdf_pages_png(
    path: Path, max_pages: int = MAX_PAGES, page_numbers: set[int] | None = None
) -> list[tuple[int, bytes]]:
    out = []
    with pymupdf.open(path) as doc:
        for i, page in enumerate(doc):
            if page_numbers is not None and i + 1 not in page_numbers:
                continue
            if len(out) >= max_pages:
                break
            zoom = min(2.0, MAX_SIDE / max(page.rect.width, page.rect.height))
            pix = page.get_pixmap(matrix=pymupdf.Matrix(zoom, zoom))
            out.append((i + 1, pix.tobytes("png")))
    return out


def has_text_layer(path: Path) -> bool:
    with pymupdf.open(path) as doc:
        return any(page.get_text().strip() for page in doc)


_FENCE = re.compile(r"^```[a-zA-Z]*\s*|\s*```$")


def parse_reading(text: str) -> VisionReading:
    """The JSON object in a model reply, tolerating code fences and chatter around it."""
    return VisionReading.model_validate(parse_object(text))


def parse_object(text: str) -> dict:
    body = _FENCE.sub("", text.strip())
    start, end = body.find("{"), body.rfind("}")
    if start < 0 or end <= start:
        raise VisionParseError(f"No JSON object in the model reply: {text[:200]!r}")
    try:
        data = json.loads(body[start : end + 1])
    except json.JSONDecodeError as exc:
        raise VisionParseError(f"Invalid JSON from the model: {exc}") from exc
    if not isinstance(data, dict):
        raise VisionParseError("The model reply is not a JSON object")
    return data


def read_image(
    path: Path, call: VisionCall, max_side: int = MAX_SIDE, zoom: bool = True
) -> tuple[VisionReading, int, int]:
    """Read the whole board, then (zoom) look again at every part it found, close up and
    at full resolution, the way an engineer checks chip markings with a loupe."""
    png, w, h = image_png(path, max_side)
    reading = parse_reading(call(prompts.IMAGE.format(width=w, height=h), png))
    if zoom:
        zoom_in(path, reading, w, h, call)
    return reading, w, h


def crop_png(path: Path, box: list[float], w: int, h: int) -> bytes | None:
    """A close-up of box (in the w x h image the model saw), cut from the original file
    at full resolution and enlarged so the longest side is about ZOOM_SIDE."""
    x0, y0, x1, y1 = box
    if x1 <= x0 or y1 <= y0:
        return None
    with pymupdf.open(str(path)) as src:
        pdf = pymupdf.open("pdf", src.convert_to_pdf())
    page = pdf[0]
    # Box -> page coordinates; add a margin so the edges of the part are in view.
    sx, sy = page.rect.width / w, page.rect.height / h
    mx, my = (x1 - x0) * ZOOM_MARGIN, (y1 - y0) * ZOOM_MARGIN
    clip = pymupdf.Rect((x0 - mx) * sx, (y0 - my) * sy, (x1 + mx) * sx, (y1 + my) * sy)
    clip &= page.rect
    if clip.is_empty or clip.width < 2 or clip.height < 2:
        return None
    z = ZOOM_SIDE / max(clip.width, clip.height)
    return page.get_pixmap(clip=clip, matrix=pymupdf.Matrix(z, z)).tobytes("png")


def _norm(s: str) -> str:
    return re.sub(r"[^A-Z0-9]", "", s.upper())


def zoom_in(path: Path, reading: VisionReading, w: int, h: int, call: VisionCall) -> int:
    """Re-read component markings and connector labels from close-ups. A close-up that
    reads clearly replaces the first reading; the first one is kept as first_marking.
    Returns how many close-ups were read."""
    n = 0
    for item in [*reading.components, *reading.connectors][:ZOOM_MAX]:
        if item.box is None:
            continue
        png = crop_png(path, item.box, w, h)
        if png is None:
            continue
        given = getattr(item, "ref", "") or getattr(item, "label", "")
        name = given or "this part"
        try:
            data = parse_object(call(prompts.ZOOM.format(name=name), png))
        except VisionParseError:
            continue
        n += 1
        item.zoomed = True
        text = str(data.get("text") or "").strip()
        label = str(data.get("label") or "").strip()
        # A close-up that only read the silkscreen label ("U5", "T1") is not a marking.
        if _norm(text) and _norm(text) in {_norm(given), _norm(label)}:
            text = ""
        if hasattr(item, "marking") and text:
            if item.marking and item.marking.strip() != text:
                item.first_marking = item.marking
            item.marking = text
        if label and not given.strip():
            if hasattr(item, "ref"):
                item.ref = label
            else:
                item.label = label
    return n


def read_pages(
    path: Path,
    call: VisionCall,
    max_pages: int = MAX_PAGES,
    min_text_chars: int = 40,
    pdf_max_pages: int = 200,
) -> list[PageText]:
    pages = []
    candidates = {
        p["page"]
        for p in classify_pdf_pages(path, min_text_chars, pdf_max_pages)
        if p["status"] == "pending_ai"
    }
    for n, png in pdf_pages_png(path, max_pages, candidates):
        text = _FENCE.sub("", call(prompts.PAGE.format(page=n), png).strip()).strip()
        pages.append(PageText(page=n, text=text))
    return pages
