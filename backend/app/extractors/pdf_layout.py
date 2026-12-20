"""Page accounting for native, scanned, mixed and blank PDF pages."""

import pymupdf


def classify_pdf_pages(path, min_text_chars: int = 40, max_pages: int = 200) -> list[dict]:
    pages = []
    with pymupdf.open(path) as doc:
        for index, page in enumerate(doc):
            text = page.get_text().strip()
            images = page.get_images(full=True)
            kind = "native" if text else "blank"
            if images:
                kind = "mixed" if text else "scanned"
            needs_vision = kind == "scanned" or (kind == "mixed" and len(text) < min_text_chars)
            pages.append(
                {
                    "page": index + 1,
                    "kind": kind,
                    "status": "skipped"
                    if index >= max_pages
                    else "pending_ai"
                    if needs_vision
                    else "parsed",
                    "reason": "page_limit" if index >= max_pages else None,
                }
            )
    return pages
