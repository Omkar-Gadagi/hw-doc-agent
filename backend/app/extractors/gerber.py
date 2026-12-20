"""Gerber and drill files (single files or the zip sent to the PCB maker).

They are fabrication data, not product specs, so only what a document can use is read:
the board outline size, the number of copper layers, and what the set contains. Sizes come
from the outline's coordinates; nothing is guessed when the outline isn't clearly marked.
"""

import re
import zipfile
from pathlib import Path, PurePosixPath

from app.extractors.base import ExtractionResult, InputFile, RawField
from app.profile.schema import Measure

OUTLINE_EXT = {".gko", ".gm1", ".gml", ".gm", ".oln"}
GERBER_EXT = {
    ".gbr", ".ger", ".gtl", ".gbl", ".gts", ".gbs", ".gto", ".gbo", ".gtp", ".gbp", ".pho",
    ".art", ".g1", ".g2", ".g3", ".g4", ".g5", ".g6", ".gp1", ".gp2", *OUTLINE_EXT,
}  # fmt: skip
DRILL_EXT = {".drl", ".xln", ".exc", ".nc", ".drd"}
FAB_EXT = GERBER_EXT | DRILL_EXT
MAX_FILES, MAX_BYTES = 200, 60_000_000

_FS = re.compile(r"%FS[LT]?[AI]X(\d)(\d)Y\d\d\*%")
_FUNC = re.compile(r"TF\.FileFunction,([^*]+)\*")
_XY = re.compile(
    r"^(?:G0?[123])?(?:X(-?\d+))?(?:Y(-?\d+))?(?:I-?\d+)?(?:J-?\d+)?D0?([123])\*", re.M
)
_INNER = re.compile(r"\.(?:g[1-9]\d?|gp[1-9])$|(?:^|[^a-z])in(?:ner)?[_-]?\d+", re.I)


def is_gerber_zip(path: Path) -> bool:
    try:
        with zipfile.ZipFile(path) as z:
            return any(PurePosixPath(n).suffix.lower() in FAB_EXT for n in z.namelist())
    except (zipfile.BadZipFile, OSError):
        return False


def _read(path: Path) -> list[tuple[str, str]]:
    if path.suffix.lower() != ".zip":
        return [(path.name, path.read_text("latin-1"))]
    out, total = [], 0
    with zipfile.ZipFile(path) as z:  # read in memory only: nothing is unpacked to disk
        for info in z.infolist():
            name = PurePosixPath(info.filename).name
            if info.is_dir() or PurePosixPath(name).suffix.lower() not in FAB_EXT | {".txt"}:
                continue
            total += info.file_size
            if len(out) >= MAX_FILES or total > MAX_BYTES:
                break
            out.append((name, z.read(info).decode("latin-1")))
    return out


def _function(name: str, text: str) -> str:
    """'outline' | 'copper' | 'drill' | 'other', from the file's own X2 attribute when it
    has one, else from its name."""
    ext = PurePosixPath(name).suffix.lower()
    m = _FUNC.search(text[:4000])
    if m:
        word = m.group(1).split(",")[0].lower()
        return {"profile": "outline", "copper": "copper"}.get(
            word, "drill" if word in {"plated", "nonplated"} else "other"
        )
    if ext in DRILL_EXT or text.lstrip().startswith("M48"):
        return "drill"
    if ext in OUTLINE_EXT - {".gm", ".gm1"} or re.search(r"outline|edge|profile", name, re.I):
        return "outline"
    if ext in {".gtl", ".gbl"} or _INNER.search(name) or re.search(r"[_-](?:F|B)[_.]?Cu", name):
        return "copper"
    return "other"


def _size_mm(text: str) -> tuple[float, float] | None:
    fs = _FS.search(text)
    inch, mm = "%MOIN*%" in text, "%MOMM*%" in text
    if not fs or inch == mm:
        return None
    scale = 10 ** -int(fs.group(2)) * (25.4 if inch else 1.0)
    x = y = 0.0
    xs, ys = [], []
    for m in _XY.finditer(text):
        nx = int(m.group(1)) * scale if m.group(1) else x
        ny = int(m.group(2)) * scale if m.group(2) else y
        if m.group(3) == "1":  # a drawn line: both ends count
            xs += [x, nx]
            ys += [y, ny]
        x, y = nx, ny
    if not xs or max(xs) - min(xs) < 1 or max(ys) - min(ys) < 1:
        return None
    return round(max(xs) - min(xs), 1), round(max(ys) - min(ys), 1)


def extract_gerber(file: InputFile) -> tuple[ExtractionResult, str]:
    """(facts, one-line summary of the set)."""
    res = ExtractionResult()
    try:
        files = [(n, t, _function(n, t)) for n, t in _read(file.path)]
    except (zipfile.BadZipFile, OSError, RuntimeError) as exc:
        res.warn("unreadable_file", f"Could not read the Gerber files: {exc}", file)
        return res, "Could not be read"
    copper = [n for n, _, f in files if f == "copper"]
    drills = [n for n, _, f in files if f == "drill"]
    outlines = [(n, _size_mm(t)) for n, t, f in files if f == "outline"]

    def add(key: str, label: str, value, display: str, where: str, raw: str) -> None:
        res.fields.append(RawField(key, label, "mechanical", value, display, file.prov(where, raw)))

    sizes = {s for _, s in outlines if s}
    if len(sizes) == 1:
        w, h = sizes.pop()
        name = next(n for n, s in outlines if s)
        text = f"{w:g} × {h:g} mm"
        add("pcb.size", "PCB size", text, text, f"file={name}", f"board outline in {name}")
    if len(copper) > 1:
        add(
            "pcb.layers", "PCB copper layers", Measure(typ=len(copper), unit="layers"),
            f"{len(copper)} layers", "copper files", ", ".join(sorted(copper)),
        )  # fmt: skip
    summary = (
        f"Gerber set: {len(files)} file(s), {len(copper)} copper, {len(drills)} drill"
        if files
        else "No Gerber files inside"
    )
    if files and not sizes and not any(f.key == "pcb.size" for f in res.fields):
        summary += "; board size not read (no clearly marked outline)"
    return res, summary
