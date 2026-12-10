"""Gate 2: an engineer reviews a generated document before it is exported as final.

Pure functions over the stored sections, so the rules are testable without a database:
- edit a prose section: the reviewer's text goes through the SAME slot contract as the
  model's (typed values are auto-linked when they equal an approved value, anything else
  with a unit is rejected), so a human edit can't sneak an unchecked number in either;
- replace a section with a regenerated one (the original is kept for the edit metric);
- omit / include a section;
- approval is blocked while any included section failed the check.
Tables and figures come from the profile and the uploaded images: to change them, fix the
profile (Gate 1) or the files, and regenerate.
"""

from difflib import SequenceMatcher
from typing import Any

from app.docs.facts import Fact
from app.docs.generator import SectionOut, issues_out, section_status
from app.docs.slots import Issue, autolink, check, render
from app.docs.templates import SectionSpec

MAX_TEXT = 6000


class ReviewError(ValueError):
    def __init__(self, message: str, issues: list[Issue] | None = None) -> None:
        super().__init__(message)
        self.issues = issues or []


def edit_section(
    section: SectionOut, text: str, facts: dict[str, Fact], spec: SectionSpec | None
) -> SectionOut:
    if section.kind != "prose":
        raise ReviewError(
            "Tables and figures come from the approved profile and the uploaded files: "
            "fix those and regenerate"
        )
    text = text.strip()
    if not text:
        raise ReviewError("The section text is empty. Omit the section instead.")
    if len(text) > MAX_TEXT:
        raise ReviewError(f"The section is too long (over {MAX_TEXT} characters)")
    linked_text, linked = autolink(text, facts)
    result = check(linked_text, facts, spec.must_mention if spec else ())
    if result.errors:
        raise ReviewError(
            "The edit breaks the value rules: "
            + "; ".join(i.message for i in result.errors)
            + ". If the value is real, add it to the source files and approve a new profile.",
            result.issues,
        )
    issues = list(result.issues)
    if linked:
        shown = ", ".join(f"'{t}' → {{{{{k}}}}}" for t, k in linked[:6])
        msg = f"Typed values matched to the profile: {shown}"
        issues.append(Issue("warning", "auto_linked", msg))
    return section.model_copy(
        update={
            "draft": linked_text,
            "markdown": render(linked_text, facts),
            "used_keys": result.used_keys,
            "issues": issues_out(issues),
            "status": section_status(issues),
            "revisions": section.revisions + 1,
        }
    )


def replace_section(old: SectionOut, new: SectionOut) -> SectionOut:
    """A regenerated section takes the old one's place; the first draft stays the baseline."""
    return new.model_copy(
        update={
            "original_markdown": old.original_markdown
            if old.original_markdown is not None
            else old.markdown,
            "revisions": old.revisions + 1,
            "omitted": False,
        }
    )


def set_omitted(section: SectionOut, omit: bool) -> SectionOut:
    if section.omitted == omit:
        return section
    return section.model_copy(update={"omitted": omit, "revisions": section.revisions + 1})


def open_items(sections: list[SectionOut]) -> list[str]:
    """Included sections that failed the check: they block approval."""
    return [s.title for s in sections if not s.omitted and s.status == "error"]


def review_stats(sections: list[SectionOut], edits: int, regenerations: int) -> dict[str, Any]:
    """How much the engineer had to change: the 'edit distance at Gate 2' metric."""
    prose = [s for s in sections if s.kind == "prose"]
    distances = []
    changed = 0
    for s in prose:
        before = s.original_markdown if s.original_markdown is not None else s.markdown
        after = "" if s.omitted else s.markdown
        if before != after:
            changed += 1
        distances.append(1.0 - SequenceMatcher(None, before, after, autojunk=False).ratio())
    return {
        "prose_sections": len(prose),
        "changed_sections": changed,
        "omitted_sections": sum(1 for s in sections if s.omitted),
        "edit_distance_pct": round(100 * sum(distances) / len(distances), 1) if distances else 0.0,
        "edits": edits,
        "regenerations": regenerations,
    }
