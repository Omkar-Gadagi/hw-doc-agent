"""Turn uploaded files into text passages for retrieval.

Only prose-like sources are chunked (PDF, Word, HTML, Markdown, plain text). Spreadsheets and
configs are already fully structured in the profile, so they add nothing here.
"""

import re
from pathlib import Path

import pymupdf

from app.extractors.wordhtml import HTML_EXT, WORD_EXT, blocks_text, read_blocks

TEXT_EXT = {".md", ".txt", ".rst"}
TARGET = 900  # characters per chunk (a few paragraphs)
OVERLAP = 150


def file_passages(path: Path) -> list[tuple[str, str]]:
    """(locator, text) per page or whole file."""
    ext = path.suffix.lower()
    if ext == ".pdf":
        with pymupdf.open(path) as doc:
            return [
                (f"page={i + 1}", page.get_text("text"))
                for i, page in enumerate(doc)
                if page.get_text("text").strip()
            ]
    if ext in WORD_EXT | HTML_EXT:
        text = blocks_text(read_blocks(path))
        return [("file", text)] if text.strip() else []
    if ext in TEXT_EXT:
        return [("file", path.read_text(encoding="utf-8", errors="replace"))]
    return []


def split(text: str, target: int = TARGET, overlap: int = OVERLAP) -> list[str]:
    """Split on blank lines into ~target-sized chunks; long paragraphs are cut with overlap."""
    paras = [p.strip() for p in re.split(r"\n\s*\n", text) if p.strip()]
    chunks: list[str] = []
    cur = ""
    for p in paras:
        while len(p) > target:
            if cur:
                chunks.append(cur)
                cur = ""
            chunks.append(p[:target])
            p = p[target - overlap :]
        if cur and len(cur) + len(p) + 2 > target:
            chunks.append(cur)
            cur = ""
        cur = f"{cur}\n\n{p}" if cur else p
    if cur:
        chunks.append(cur)
    return [re.sub(r"[ \t]+", " ", c).strip() for c in chunks if len(c.strip()) > 20]


def chunk_file(path: Path) -> list[tuple[str, str]]:
    """(locator, chunk text) for a file, e.g. ('page=2#1', '...')."""
    out = []
    for locator, text in file_passages(path):
        for i, c in enumerate(split(text)):
            out.append((f"{locator}#{i + 1}", c))
    return out
