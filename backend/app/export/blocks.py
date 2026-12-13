"""The one intermediate format every exporter reads: Markdown (as the generator writes it)
parsed into blocks of inline runs. Covers exactly what the app produces: headings,
paragraphs, bullet and numbered lists, pipe tables, block quotes, rules, figures
(``![caption](file:<id>)``), and **bold**, _italic_ and `code` runs.

Keeping this small and shared means HTML, PDF and DOCX can't disagree about structure.
"""

import re
import uuid
from dataclasses import dataclass, field
from typing import Literal


@dataclass
class Run:
    text: str
    bold: bool = False
    italic: bool = False
    code: bool = False


@dataclass
class Block:
    type: Literal["heading", "para", "list", "table", "quote", "rule", "figure"]
    runs: list[Run] = field(default_factory=list)  # heading, para, quote
    level: int = 0  # heading level
    ordered: bool = False  # list
    start: int = 1  # first number of an ordered list ("7." after a bullet list)
    items: list[list[Run]] = field(default_factory=list)  # list items
    head: list[list[Run]] = field(default_factory=list)  # table header cells
    rows: list[list[list[Run]]] = field(default_factory=list)  # table body cells
    file_id: uuid.UUID | None = None  # figure
    caption: str = ""  # figure


# _italic_ only at word edges so signal names like RS485_A stay intact (same as the web view)
_INLINE = re.compile(
    r"(\*\*[^*]+\*\*|`[^`]+`|(?<![A-Za-z0-9])_[^_\n]+_(?![A-Za-z0-9])|\*[^*\s][^*]*\*)"
)
_HEADING = re.compile(r"^(#{1,6})\s+(.*)$")
_RULE = re.compile(r"^---+\s*$")
_TABLE_SEP = re.compile(r"^\s*\|?\s*:?-{2,}")
_BULLET = re.compile(r"^\s*[-*+]\s+")
_NUMBERED = re.compile(r"^\s*\d+[.)]\s+")
_FIGURE = re.compile(r"^!\[([^\]]*)\]\(file:([0-9a-fA-F-]{36})\)\s*$")
_PARA_STOP = re.compile(r"^(#{1,6}\s|>|---+\s*$|\s*[-*+]\s|\s*\d+[.)]\s|\s*\||!\[)")


def inline(text: str) -> list[Run]:
    runs: list[Run] = []
    last = 0
    for m in _INLINE.finditer(text):
        if m.start() > last:
            runs.append(Run(text[last : m.start()]))
        t = m.group(0)
        if t.startswith("**"):
            runs.append(Run(t[2:-2], bold=True))
        elif t.startswith("`"):
            runs.append(Run(t[1:-1], code=True))
        else:
            runs.append(Run(t[1:-1], italic=True))
        last = m.end()
    if last < len(text):
        runs.append(Run(text[last:]))
    return runs


def plain(runs: list[Run]) -> str:
    return "".join(r.text for r in runs)


def _cells(line: str) -> list[str]:
    return [c.strip() for c in re.sub(r"^\||\|$", "", line.strip()).split("|")]


def parse(markdown: str) -> list[Block]:
    lines = markdown.replace("\r", "").split("\n")
    blocks: list[Block] = []
    i = 0
    while i < len(lines):
        line = lines[i]
        if not line.strip():
            i += 1
            continue
        if m := _HEADING.match(line):
            blocks.append(Block("heading", inline(m.group(2)), level=len(m.group(1))))
            i += 1
        elif _RULE.match(line):
            blocks.append(Block("rule"))
            i += 1
        elif m := _FIGURE.match(line.strip()):
            blocks.append(Block("figure", file_id=uuid.UUID(m.group(2)), caption=m.group(1)))
            i += 1
        elif line.strip().startswith("|") and i + 1 < len(lines) and _TABLE_SEP.match(lines[i + 1]):
            head = [inline(c) for c in _cells(line)]
            i += 2
            rows = []
            while i < len(lines) and lines[i].strip().startswith("|"):
                rows.append([inline(c) for c in _cells(lines[i])])
                i += 1
            blocks.append(Block("table", head=head, rows=rows))
        elif line.startswith(">"):
            quote = []
            while i < len(lines) and lines[i].startswith(">"):
                quote.append(re.sub(r"^>\s?", "", lines[i]))
                i += 1
            blocks.append(Block("quote", inline(" ".join(quote))))
        elif _BULLET.match(line) or _NUMBERED.match(line):
            ordered = bool(_NUMBERED.match(line))
            pat = _NUMBERED if ordered else _BULLET
            start = int(re.match(r"\s*(\d+)", line).group(1)) if ordered else 1  # type: ignore[union-attr]
            items = []
            while i < len(lines):
                if pat.match(lines[i]):
                    items.append(inline(pat.sub("", lines[i], count=1)))
                    i += 1
                    continue
                # "1. …\n\n2. …" is one list: a blank line between items doesn't end it.
                j = i
                while j < len(lines) and not lines[j].strip():
                    j += 1
                if j > i and j < len(lines) and pat.match(lines[j]):
                    i = j
                    continue
                break
            blocks.append(Block("list", ordered=ordered, start=start, items=items))
        else:
            para = []
            while i < len(lines) and lines[i].strip() and not _PARA_STOP.match(lines[i]):
                para.append(lines[i].strip())
                i += 1
            if not para:
                para.append(lines[i].strip())
                i += 1
            blocks.append(Block("para", inline(" ".join(para))))
    return blocks


def figure_ids(markdown: str) -> list[uuid.UUID]:
    return [b.file_id for b in parse(markdown) if b.type == "figure" and b.file_id]
