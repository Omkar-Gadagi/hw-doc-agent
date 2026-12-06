"""Change Log: one of the four V1 documents, built only from approved profile versions.

It is a pure function of the data (diffs between consecutive approved versions), so
it is reproducible and never contains anything an LLM wrote.
"""

from datetime import datetime

from pydantic import BaseModel, Field

from app.profile.diff import ProfileDiff, diff_profiles
from app.profile.schema import HardwareProfile


class ApprovedVersion(BaseModel):
    """Input: one approved (or the unreleased draft) version."""

    version: int
    profile: HardwareProfile
    approved_at: datetime | None = None
    approved_by: str | None = None
    note: str | None = None


class ChangeLogEntry(BaseModel):
    version: int
    approved_at: datetime | None
    approved_by: str | None
    note: str | None
    unreleased: bool = False
    initial: bool = False
    previous_version: int | None = None
    summary: str
    diff: ProfileDiff = Field(default_factory=ProfileDiff)


class ChangeLog(BaseModel):
    product: str
    entries: list[ChangeLogEntry]  # newest first
    markdown: str


def _summary(d: ProfileDiff) -> str:
    parts = []
    for n, word in (
        (len(d.fields), "specification"),
        (len(d.pins), "pin"),
        (len(d.bom), "BOM"),
        (len(d.interfaces), "interface"),
    ):
        if n:
            parts.append(f"{n} {word} change{'s' if n != 1 else ''}")
    return ", ".join(parts) if parts else "No changes to the hardware profile"


def _initial_summary(p: HardwareProfile) -> str:
    specs = sum(1 for f in p.fields.values() if f.category != "firmware_config")
    return (
        f"Initial approved profile: {specs} specifications, {len(p.pins)} pins, "
        f"{len(p.bom)} BOM lines, {len(p.interfaces)} interfaces"
    )


def build_changelog(
    product: str, approved: list[ApprovedVersion], unreleased: ApprovedVersion | None = None
) -> ChangeLog:
    ordered = sorted(approved, key=lambda v: v.version)
    entries: list[ChangeLogEntry] = []
    prev: ApprovedVersion | None = None
    for v in ordered:
        if prev is None:
            entries.append(
                ChangeLogEntry(
                    version=v.version,
                    approved_at=v.approved_at,
                    approved_by=v.approved_by,
                    note=v.note,
                    initial=True,
                    summary=_initial_summary(v.profile),
                )
            )
        else:
            d = diff_profiles(prev.profile, v.profile)
            entries.append(
                ChangeLogEntry(
                    version=v.version,
                    approved_at=v.approved_at,
                    approved_by=v.approved_by,
                    note=v.note,
                    previous_version=prev.version,
                    summary=_summary(d),
                    diff=d,
                )
            )
        prev = v
    if unreleased is not None and (prev is None or unreleased.version > prev.version):
        d = diff_profiles(prev.profile, unreleased.profile) if prev else ProfileDiff()
        entries.append(
            ChangeLogEntry(
                version=unreleased.version,
                approved_at=None,
                approved_by=None,
                note=None,
                unreleased=True,
                initial=prev is None,
                previous_version=prev.version if prev else None,
                summary=_summary(d) if prev else _initial_summary(unreleased.profile),
                diff=d,
            )
        )
    entries.reverse()
    return ChangeLog(product=product, entries=entries, markdown=render_markdown(product, entries))


# ------------------------------------------------------------------ markdown


def _md(s: str | None) -> str:
    return (s or "—").replace("|", "\\|")


def _change_line(kind: str, name: str, before: str | None, after: str | None) -> str:
    if kind == "added":
        return f"- Added **{name}**: {_md(after)}"
    if kind == "removed":
        return f"- Removed **{name}** (was {_md(before)})"
    return f"- **{name}**: {_md(before)} → {_md(after)}"


def _section(title: str, lines: list[str]) -> list[str]:
    return [f"### {title}", "", *lines, ""] if lines else []


def render_entry(e: ChangeLogEntry) -> list[str]:
    if e.unreleased:
        head = f"## Unreleased (draft profile v{e.version})"
    else:
        date = e.approved_at.strftime("%Y-%m-%d") if e.approved_at else ""
        head = f"## Profile v{e.version}" + (f" — {date}" if date else "")
    out = [head, ""]
    meta = []
    if e.approved_by:
        meta.append(f"Approved by {e.approved_by}.")
    if e.previous_version:
        meta.append(f"Compared with v{e.previous_version}.")
    if meta:
        out += [" ".join(meta), ""]
    if e.note:
        out += [f"> {e.note}", ""]
    out += [e.summary + ".", ""]
    d = e.diff
    specs = [c for c in d.fields if c.category != "firmware_config"]
    settings = [c for c in d.fields if c.category == "firmware_config"]
    out += _section(
        "Specifications", [_change_line(c.kind, c.label, c.before, c.after) for c in specs]
    )
    out += _section(
        "Firmware settings",
        [
            _change_line(c.kind, c.key.removeprefix("firmware.config."), c.before, c.after)
            for c in settings
        ],
    )
    out += _section(
        "Pins",
        [_change_line(c.kind, f"{c.connector} pin {c.pin}", c.before, c.after) for c in d.pins],
    )
    out += _section(
        "Bill of materials",
        [_change_line(c.kind, ", ".join(c.refs), c.before, c.after) for c in d.bom],
    )
    out += _section(
        "Interfaces",
        [
            _change_line(
                c.kind, c.type + (f" on {c.connector}" if c.connector else ""), c.before, c.after
            )
            for c in d.interfaces
        ],
    )
    return out


def render_markdown(product: str, entries: list[ChangeLogEntry]) -> str:
    lines = [
        f"# {product} — Change Log",
        "",
        "_Generated from approved hardware profile versions. Every entry is computed from "
        "the profile data; nothing here is written by an AI._",
        "",
    ]
    if not entries:
        lines += ["No approved profile versions yet.", ""]
    for e in entries:
        lines += render_entry(e)
    return "\n".join(lines).rstrip() + "\n"
