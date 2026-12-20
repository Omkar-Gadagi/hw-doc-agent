"""Word (.docx) and HTML documents as one ordered list of blocks: headings, paragraphs and
tables, in reading order. Requirement specs, operation manuals and functional specs mostly
arrive in this form.

Read from the XML itself, so text in tracked insertions, hyperlinks, content controls
(template fields) and text boxes is included, and tracked deletions are not.
"""

import re
from dataclasses import dataclass, field
from pathlib import Path

from app.extractors.base import ExtractionResult, InputFile
from app.extractors.requirements import (
    INACTIVE_SECTION,
    extract_document_revision,
    extract_requirement_id,
)
from app.extractors.sentences import extract_sentences
from app.extractors.table_parsers import parse_tables
from app.extractors.tabular import Table
from app.extractors.text_patterns import extract_kv_lines

WORD_EXT = {".docx", ".docm"}
HTML_EXT = {".html", ".htm"}
_W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
_MC = "{http://schemas.openxmlformats.org/markup-compatibility/2006}"


@dataclass
class Block:
    kind: str  # heading | para | table
    text: str = ""
    level: int = 0
    rows: list[list[str]] = field(default_factory=list)


def _text(el) -> str:
    """Visible text of an element: not deleted text, not the fallback copy of a shape."""
    out: list[str] = []

    def walk(e) -> None:
        tag = e.tag
        if not isinstance(tag, str) or tag in {
            f"{_W}del", f"{_W}moveFrom", f"{_MC}Fallback", f"{_W}instrText", f"{_W}delText"
        }:  # fmt: skip
            return
        if tag == f"{_W}t":
            out.append(e.text or "")
        elif tag in {f"{_W}tab", f"{_W}br", f"{_W}cr"}:
            out.append("\n" if tag == f"{_W}br" else " ")
        elif tag == f"{_W}noBreakHyphen":
            out.append("-")
        elif tag == f"{_W}sym":
            out.append(_symbol(e.get(f"{_W}char")))
        for c in e:
            walk(c)

    walk(el)
    return "".join(out).strip()


def _symbol(code: str | None) -> str:
    """Characters typed with Word's Symbol font (Insert > Symbol)."""
    known = {"F0B1": "±", "F0B0": "°", "F057": "Ω", "F06D": "µ", "F0A3": "≤", "F0B3": "≥",
             "F0B4": "×", "F044": "Δ", "F0B7": "•"}  # fmt: skip
    return known.get((code or "").upper(), " ")


def _join_lines(parts: list[str]) -> str:
    """Lines of one cell. A list of separate items stays separated: "Over voltage: 32 V" /
    "Over current: 20 A"; a value merely wrapped over two lines is joined."""
    out = ""
    for line in (" ".join(x.split()) for p in parts for x in p.splitlines()):
        if not line:
            continue
        item = re.search(r"[\d:]", out) and line[0].isupper() and len(line.split()) > 1
        out = f"{out}{'; ' if item and out[-1] not in ',;:' else ' '}{line}" if out else line
    return out


def _rows(tbl) -> list[list[str]]:
    rows = []
    for tr in tbl.iter(f"{_W}tr"):
        if next(a for a in tr.iterancestors(f"{_W}tbl")) is not tbl:
            continue  # a row of a nested table
        row: list[str] = []
        for tc in tr.iter(f"{_W}tc"):
            if next(a for a in tc.iterancestors(f"{_W}tr")) is not tr:
                continue
            paras = [_text(p) for p in tc.iter(f"{_W}p")]
            span = tc.find(f"{_W}tcPr/{_W}gridSpan")
            merge = tc.find(f"{_W}tcPr/{_W}vMerge")
            text = _join_lines(paras)
            if merge is not None and merge.get(f"{_W}val") != "restart":
                text = ""  # continuation of a cell merged downwards
            row.append(text)
            row += [""] * (int(span.get(f"{_W}val") or 1) - 1 if span is not None else 0)
        rows.append(row)
    width = max((len(r) for r in rows), default=0)
    return [r + [""] * (width - len(r)) for r in rows]


def _heading_level(p, styles: dict[str, str]) -> int:
    outline = p.find(f"{_W}pPr/{_W}outlineLvl")
    if outline is not None:
        return int(outline.get(f"{_W}val") or 0) + 1
    style = p.find(f"{_W}pPr/{_W}pStyle")
    name = styles.get(style.get(f"{_W}val") or "", "") if style is not None else ""
    if name.lower() == "title":
        return 1
    m = re.match(r"heading (\d)", name, re.I)
    return int(m.group(1)) if m else 0


def read_docx(path: Path) -> list[Block]:
    from docx import Document

    doc = Document(str(path))
    styles = {s.style_id: s.name or "" for s in doc.styles}
    blocks: list[Block] = []

    def walk(parent) -> None:
        for el in parent:
            if el.tag == f"{_W}p":
                text = _text(el)
                if text:
                    level = _heading_level(el, styles)
                    blocks.append(Block("heading" if level else "para", text, level))
            elif el.tag == f"{_W}tbl":
                blocks.append(Block("table", rows=_rows(el)))
            elif el.tag in {f"{_W}sdt", f"{_W}sdtContent", f"{_W}ins", f"{_W}customXml"}:
                walk(el)

    walk(doc.element.body)
    return blocks


def read_html(path: Path) -> list[Block]:
    from lxml import html

    root = html.fromstring(path.read_bytes())
    blocks: list[Block] = []
    for el in root.iter("h1", "h2", "h3", "h4", "p", "li", "table", "pre"):
        if any(a.tag == "table" for a in el.iterancestors()):
            continue
        if el.tag == "table":
            rows = [
                [" ".join(c.text_content().split()) for c in tr.iter("td", "th")]
                for tr in el.iter("tr")
            ]
            width = max((len(r) for r in rows), default=0)
            blocks.append(Block("table", rows=[r + [""] * (width - len(r)) for r in rows]))
            continue
        text = " ".join(el.text_content().split())
        if text:
            level = int(el.tag[1]) if re.fullmatch(r"h\d", el.tag) else 0
            blocks.append(Block("heading" if level else "para", text, level))
    return blocks


def read_blocks(path: Path) -> list[Block]:
    return read_docx(path) if path.suffix.lower() in WORD_EXT else read_html(path)


def blocks_text(blocks: list[Block]) -> str:
    """Plain text of the document, tables as rows, for the writer's source passages."""
    parts = []
    for b in blocks:
        if b.kind == "table":
            if is_document_control(b.rows):
                continue
            parts.append("\n".join(" | ".join(c for c in r if c) for r in b.rows if any(r)))
        else:
            parts.append(b.text)
    return "\n\n".join(parts)


_CONTROL = re.compile(
    r"^(?:doc(?:ument)?\.?\s*(?:no|number|id|title|rev\w*|version)\b.*|prepared by|checked by|"
    r"approved by|reviewed by|author|change description|description of change.*|page no.*|"
    r"distribution.*|effective date|released? date)\s*[:.]?$",
    re.I,
)


def is_document_control(rows: list[list[str]]) -> bool:
    """Cover-page and revision-history tables describe the document, not the product: their
    'Revision', 'Name' and old values must never become product facts."""
    cells = [c.strip() for r in rows[:8] for c in r if c.strip()]
    if any(_CONTROL.match(c) for c in cells):
        return True
    head = {re.sub(r"[^a-z]", "", c.lower()) for c in (rows[0] if rows else [])}
    has_rev = head & {"rev", "revno", "revision", "version", "ver", "issue", "revisionno"}
    return bool(has_rev and "date" in head)


def extract_document(file: InputFile) -> ExtractionResult:
    res = ExtractionResult()
    try:
        blocks = read_blocks(file.path)
    except Exception as exc:
        res.warn(
            "unreadable_file",
            "Could not open it: the file is damaged, password-protected or not a real "
            f"{file.path.suffix} file ({type(exc).__name__}).",
            file,
        )
        return res
    title, n_table = "", 0
    revision = extract_document_revision("\n".join(b.text for b in blocks[:15]))
    section: list[tuple[int, str]] = []
    inactive_level: int | None = None
    for index, b in enumerate(blocks, start=1):
        if b.kind == "heading":
            if inactive_level is not None and b.level <= inactive_level:
                inactive_level = None
            if INACTIVE_SECTION.search(b.text):
                inactive_level = b.level or 1
            section = [(level, text) for level, text in section if level < b.level]
            section.append((b.level, b.text))
        if inactive_level is not None:
            continue
        start = len(res.fields)
        prior_pins, prior_bom, prior_tables = len(res.pins), len(res.bom), len(res.tables)
        if b.kind != "table":
            title = b.text
            if b.kind == "para":
                locator = f"block={index};paragraph={index}"
                extract_kv_lines(
                    file, b.text.splitlines(), res, locator_prefix=locator + ";", keep_unknown=True
                )
                extract_sentences(file, b.text, res, locator)
        else:
            n_table += 1
            if is_document_control(b.rows):
                continue
            t = Table(
                f"table {n_table}", b.rows, f"block={index};table={n_table}", title=title[:160]
            )
            parse_tables(file, t, res, kv_catalog_only=False)
        for extracted in res.fields[start:]:
            extracted.source.section = " / ".join(text for _, text in section) or None
            extracted.source.requirement_id = extract_requirement_id(
                extracted.source.raw_text or b.text
            )
            extracted.source.source_revision = revision
        for item in [*res.pins[prior_pins:], *res.bom[prior_bom:], *res.tables[prior_tables:]]:
            item.source.section = " / ".join(text for _, text in section) or None
            item.source.requirement_id = extract_requirement_id(item.source.raw_text)
            item.source.source_revision = revision
    return res
