"""Pictures pasted inside Word and Excel files. A wiring diagram often lives there, and its
text can't be read, so it must be reported instead of skipped."""

import re
import zipfile
from pathlib import Path

import pymupdf

MIN_W, MIN_H = 200, 120  # smaller ones are logos and icons
_VECTOR = {".emf", ".wmf", ".svg"}


def count_pictures(path: Path) -> int:
    try:
        with zipfile.ZipFile(path) as z:
            names = z.namelist()
            if "word/document.xml" in names:
                # Only the body's own pictures: those of headers and footers are logos.
                rels = "word/_rels/document.xml.rels"
                text = z.read(rels).decode("utf-8", "replace") if rels in names else ""
                media = {f"word/{t}" for t in re.findall(r'Target="(media/[^"]+)"', text)}
            else:
                media = {n for n in names if n.startswith("xl/media/")}
            return sum(_is_drawing(z, n) for n in media if n in names)
    except (zipfile.BadZipFile, OSError):
        return 0


def _is_drawing(z: zipfile.ZipFile, name: str) -> bool:
    if Path(name).suffix.lower() in _VECTOR:
        return True
    try:
        p = pymupdf.Pixmap(z.read(name))
    except Exception:
        return True  # can't tell: report it
    return p.width >= MIN_W and p.height >= MIN_H


def large_pdf_pictures(doc: pymupdf.Document, max_pages: int = 200) -> list[int]:
    """Page numbers holding a picture that covers a good part of the page."""
    pages = []
    for i in range(min(doc.page_count, max_pages)):
        area = abs(doc[i].rect)
        if any(abs(pymupdf.Rect(p["bbox"])) > 0.12 * area for p in doc[i].get_image_info()):
            pages.append(i + 1)
    return pages
