"""Exporters: Markdown, standalone HTML, PDF (PyMuPDF Story, no browser) and DOCX
(python-docx), all from the same blocks. Images come from a resolver so exporters never
touch storage or the database."""

import base64
import html
import io
import re
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from typing import Literal

import pymupdf

from app.export.blocks import Block, Run, parse, plain

Format = Literal["md", "html", "pdf", "docx"]
FORMATS: dict[str, tuple[str, str]] = {  # format -> (media type, extension)
    "md": ("text/markdown; charset=utf-8", "md"),
    "html": ("text/html; charset=utf-8", "html"),
    "pdf": ("application/pdf", "pdf"),
    "docx": ("application/vnd.openxmlformats-officedocument.wordprocessingml.document", "docx"),
}


@dataclass
class Image:
    name: str
    data: bytes
    mime: str = "image/png"


ImageResolver = Callable[[uuid.UUID], Image | None]


@dataclass
class ExportMeta:
    title: str
    draft: bool  # not approved at Gate 2: every format says so
    footer: str = ""  # e.g. "IGW-485C · Datasheet v3 · approved 2026-12-10 by admin"


DRAFT_NOTE = "DRAFT: not approved at Gate 2"


# --- Markdown --------------------------------------------------------------------------


def to_markdown(markdown: str, resolve: ImageResolver, meta: ExportMeta) -> bytes:
    """file:<id> figure links become the image's file name, so the .md stands alone."""

    def name(m: re.Match) -> str:
        img = resolve(uuid.UUID(m.group(2)))
        return f"![{m.group(1)}]({img.name if img else 'image-not-available'})"

    out = re.sub(r"!\[([^\]]*)\]\(file:([0-9a-fA-F-]{36})\)", name, markdown)
    if meta.draft:
        out = f"> **{DRAFT_NOTE}**\n\n{out}"
    return out.encode("utf-8")


# --- HTML (also the input for PDF) -----------------------------------------------------

CSS = """
body { font-family: Helvetica, Arial, sans-serif; font-size: 10.5pt; color: #1e293b;
  line-height: 1.45; }
h1 { font-size: 20pt; margin: 0 0 4pt 0; color: #0f172a; }
h2 { font-size: 13.5pt; margin: 16pt 0 5pt 0; color: #0f766e; border-bottom: 1px solid #cbd5e1; }
h3 { font-size: 11.5pt; margin: 10pt 0 4pt 0; }
p, li { margin: 3pt 0; }
table { border-collapse: collapse; width: 100%; margin: 4pt 0 8pt 0; }
th { background-color: #f1f5f9; text-align: left; font-size: 9pt; }
th, td { border: 1px solid #cbd5e1; padding: 3pt 5pt; vertical-align: top; font-size: 9.5pt; }
code { font-family: Courier, monospace; font-size: 9pt; }
blockquote { margin: 6pt 0; padding: 4pt 8pt; background-color: #fffbeb;
  border-left: 3px solid #f59e0b; }
.draft { color: #b91c1c; font-weight: bold; border: 1px solid #b91c1c; padding: 4pt; }
.caption { font-size: 9pt; color: #475569; margin-top: 2pt; }
hr { border: 0; border-top: 1px solid #cbd5e1; margin: 10pt 0; }
"""


def _runs_html(runs: list[Run]) -> str:
    out = []
    for r in runs:
        t = html.escape(r.text)
        if r.code:
            t = f"<code>{t}</code>"
        if r.bold:
            t = f"<b>{t}</b>"
        if r.italic:
            t = f"<i>{t}</i>"
        out.append(t)
    return "".join(out)


def _blocks_html(blocks: list[Block], img_src: Callable[[uuid.UUID], str | None]) -> str:
    out: list[str] = []
    for b in blocks:
        if b.type == "heading":
            lv = min(b.level, 3)
            out.append(f"<h{lv}>{_runs_html(b.runs)}</h{lv}>")
        elif b.type == "para":
            out.append(f"<p>{_runs_html(b.runs)}</p>")
        elif b.type == "quote":
            out.append(f"<blockquote>{_runs_html(b.runs)}</blockquote>")
        elif b.type == "rule":
            out.append("<hr/>")
        elif b.type == "list":
            tag = "ol" if b.ordered else "ul"
            items = "".join(f"<li>{_runs_html(it)}</li>" for it in b.items)
            start = f' start="{b.start}"' if b.ordered and b.start != 1 else ""
            out.append(f"<{tag}{start}>{items}</{tag}>")
        elif b.type == "table":
            head = "".join(f"<th>{_runs_html(c)}</th>" for c in b.head)
            rows = "".join(
                "<tr>" + "".join(f"<td>{_runs_html(c)}</td>" for c in r) + "</tr>" for r in b.rows
            )
            out.append(f"<table><tr>{head}</tr>{rows}</table>")
        elif b.type == "figure" and b.file_id:
            src = img_src(b.file_id)
            if src:
                out.append(
                    f'<p><img src="{html.escape(src)}" width="440"/></p>'
                    f'<p class="caption">{html.escape(b.caption)}</p>'
                )
    return "\n".join(out)


def _body(markdown: str, meta: ExportMeta, img_src: Callable[[uuid.UUID], str | None]) -> str:
    draft = f'<p class="draft">{DRAFT_NOTE}</p>' if meta.draft else ""
    return draft + _blocks_html(parse(markdown), img_src)


def to_html(markdown: str, resolve: ImageResolver, meta: ExportMeta) -> bytes:
    def data_uri(fid: uuid.UUID) -> str | None:
        img = resolve(fid)
        return f"data:{img.mime};base64,{base64.b64encode(img.data).decode()}" if img else None

    doc = (
        '<!DOCTYPE html>\n<html lang="en"><head><meta charset="utf-8">'
        f"<title>{html.escape(meta.title)}</title><style>{CSS}"
        "body { max-width: 820px; margin: 32px auto; padding: 0 16px; }</style></head><body>\n"
        f"{_body(markdown, meta, data_uri)}\n</body></html>\n"
    )
    return doc.encode("utf-8")


# --- PDF ---------------------------------------------------------------------------------

PAGE = pymupdf.paper_rect("a4")
MARGIN = 50


def to_pdf(markdown: str, resolve: ImageResolver, meta: ExportMeta) -> bytes:
    archive = pymupdf.Archive()

    def archived(fid: uuid.UUID) -> str | None:
        img = resolve(fid)
        if img is None:
            return None
        name = f"img-{fid.hex}.{'jpg' if 'jpeg' in img.mime else 'png'}"
        archive.add(img.data, name)
        return name

    body = _body(markdown, meta, archived)

    def lay_out(bottom: float) -> pymupdf.Document:
        story = pymupdf.Story(html=body, user_css=CSS, archive=archive)
        buf = io.BytesIO()
        writer = pymupdf.DocumentWriter(buf)
        where = pymupdf.Rect(MARGIN, MARGIN, PAGE.width - MARGIN, PAGE.height - bottom)
        more = True
        while more:
            dev = writer.begin_page(PAGE)
            more, _ = story.place(where)
            story.draw(dev)
            writer.end_page()
        writer.close()
        return pymupdf.open("pdf", buf.getvalue())

    pdf = lay_out(MARGIN + 10)
    # A last page holding only a line or two that spilled over ("2.") wastes a page:
    # use some of the bottom margin instead, still clear of the footer line.
    if pdf.page_count > 1 and len(pdf[-1].get_text().strip()) < 120:
        tighter = lay_out(MARGIN - 12)
        if tighter.page_count < pdf.page_count:
            pdf = tighter
    pdf.set_metadata({"title": meta.title, "creator": "hw-doc-agent"})
    n = pdf.page_count
    for i, page in enumerate(pdf):
        foot = f"{meta.footer}   ·   page {i + 1} of {n}" if meta.footer else f"page {i + 1} of {n}"
        page.insert_text((MARGIN, PAGE.height - 28), foot, fontsize=7.5, color=(0.4, 0.45, 0.5))
        if meta.draft:
            page.insert_text(
                (PAGE.width - MARGIN - 150, 30), DRAFT_NOTE, fontsize=8, color=(0.72, 0.1, 0.1)
            )
    return pdf.tobytes(garbage=3, deflate=True)


# --- DOCX --------------------------------------------------------------------------------


def to_docx(markdown: str, resolve: ImageResolver, meta: ExportMeta) -> bytes:
    from docx import Document as Docx
    from docx.enum.text import WD_ALIGN_PARAGRAPH
    from docx.shared import Inches, Pt, RGBColor

    d = Docx()
    d.core_properties.title = meta.title
    d.core_properties.author = "hw-doc-agent"
    normal = d.styles["Normal"]
    normal.font.name = "Calibri"
    normal.font.size = Pt(10.5)

    section = d.sections[0]
    if meta.footer:
        section.footer.paragraphs[0].text = meta.footer
    if meta.draft:
        hp = section.header.paragraphs[0]
        r = hp.add_run(DRAFT_NOTE)
        r.bold = True
        r.font.color.rgb = RGBColor(0xB9, 0x1C, 0x1C)

    def add_runs(par, runs: list[Run]) -> None:
        for r in runs:
            run = par.add_run(r.text)
            run.bold = r.bold or None
            run.italic = r.italic or None
            if r.code:
                run.font.name = "Consolas"
                run.font.size = Pt(9.5)

    for b in parse(markdown):
        if b.type == "heading":
            add_runs(d.add_heading(level=min(b.level, 3)), b.runs)
        elif b.type == "para":
            add_runs(d.add_paragraph(), b.runs)
        elif b.type == "quote":
            add_runs(d.add_paragraph(style="Intense Quote"), b.runs)
        elif b.type == "rule":
            d.add_paragraph("")
        elif b.type == "list":
            # Word's "List Number" counts on across the whole document, so a second list
            # would start at 10: write the step numbers ourselves.
            for n, it in enumerate(b.items, start=b.start):
                if b.ordered:
                    par = d.add_paragraph(style="List Paragraph")
                    par.add_run(f"{n}. ")
                    add_runs(par, it)
                else:
                    add_runs(d.add_paragraph(style="List Bullet"), it)
        elif b.type == "table":
            cols = max([len(b.head), *(len(r) for r in b.rows)])
            t = d.add_table(rows=1 + len(b.rows), cols=cols)
            t.style = "Table Grid"
            for r_i, row in enumerate([b.head, *b.rows]):
                for c_i in range(cols):
                    cell = t.cell(r_i, c_i)
                    par = cell.paragraphs[0]
                    add_runs(par, row[c_i] if c_i < len(row) else [])
                    if r_i == 0:
                        for run in par.runs:
                            run.bold = True
            d.add_paragraph("")
        elif b.type == "figure" and b.file_id:
            img = resolve(b.file_id)
            if img is None:
                continue
            d.add_picture(io.BytesIO(img.data), width=Inches(5.5))
            d.paragraphs[-1].alignment = WD_ALIGN_PARAGRAPH.CENTER
            cap = d.add_paragraph(b.caption)
            cap.alignment = WD_ALIGN_PARAGRAPH.CENTER
            cap.runs[0].italic = True
            cap.runs[0].font.size = Pt(9)

    buf = io.BytesIO()
    d.save(buf)
    return buf.getvalue()


RENDERERS: dict[str, Callable[[str, ImageResolver, ExportMeta], bytes]] = {
    "md": to_markdown,
    "html": to_html,
    "pdf": to_pdf,
    "docx": to_docx,
}


def export(markdown: str, fmt: str, resolve: ImageResolver, meta: ExportMeta) -> bytes:
    if fmt not in RENDERERS:
        raise ValueError(f"Unknown export format: {fmt}")
    return RENDERERS[fmt](markdown, resolve, meta)


__all__ = ["FORMATS", "ExportMeta", "Image", "ImageResolver", "export", "plain"]
