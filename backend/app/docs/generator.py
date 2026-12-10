"""Generate a document from an approved profile.

For each section of the template:
  table  -> rendered by code from the profile
  figure -> the project's product / PCB images, referenced as ![caption](file:<id>)
  prose  -> LLM writes under the slot contract; slots.check() validates it; on errors the
            LLM gets one retry with the problems listed; placeholders are then rendered.

A prose section that still breaks the contract is NOT put in the document: its draft is
kept for review and the document is marked needs_attention. Unchecked numbers never ship.
"""

import re
import time
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, date, datetime
from typing import Literal

from pydantic import BaseModel, Field

from app.docs import prompts
from app.docs.facts import Fact, build_facts, select
from app.docs.slots import Issue, autolink, check, render
from app.docs.tables import EMPTY, TABLES
from app.docs.templates import DocTemplate, SectionSpec
from app.llm.client import ChatResult
from app.profile.schema import HardwareProfile

Writer = Callable[[list[dict[str, str]]], ChatResult]


@dataclass
class Snippet:
    file_name: str
    locator: str
    text: str


Retriever = Callable[[str], list[Snippet]]


class IssueOut(BaseModel):
    level: Literal["error", "warning"]
    code: str
    message: str


@dataclass
class Figure:
    file_id: uuid.UUID
    file_name: str
    kind: str  # product_image | pcb_image


FIGURE_CAPTION = {"product_image": "Product view", "pcb_image": "Board view"}
MAX_FIGURES = 3


class SectionOut(BaseModel):
    id: str
    title: str
    kind: Literal["prose", "table", "figure"]
    status: Literal["ok", "warning", "error"]
    markdown: str  # what goes in the document
    draft: str | None = None  # the LLM's raw text with placeholders (prose only)
    used_keys: list[str] = Field(default_factory=list)
    issues: list[IssueOut] = Field(default_factory=list)
    attempts: int = 0
    sources: list[str] = Field(default_factory=list)  # retrieved context, "file · locator"
    prompt_tokens: int = 0
    completion_tokens: int = 0
    # Gate 2
    omitted: bool = False  # left out of the document by the reviewer (or: nothing to show)
    original_markdown: str | None = None  # as first generated, for the edit-distance metric
    revisions: int = 0  # reviewer edits + regenerations


class GeneratedDoc(BaseModel):
    kind: str
    title: str
    status: Literal["ready", "needs_attention"]
    markdown: str
    sections: list[SectionOut]
    model: str | None
    prompt_version: str = prompts.PROMPT_VERSION
    seconds: float = 0.0
    errors: int = 0
    warnings: int = 0


_FENCE = re.compile(r"^```[a-zA-Z]*\s*\n|\n```\s*$")
_LEADING_HEADING = re.compile(r"^\s*#{1,6}\s+[^\n]*\n+")


def clean(text: str) -> str:
    """Remove wrappers small models add: code fences, a heading repeating the title."""
    text = _FENCE.sub("", text.strip()).strip()
    while _LEADING_HEADING.match(text):
        text = _LEADING_HEADING.sub("", text, count=1)
    return text.strip()


def issues_out(items: list[Issue]) -> list[IssueOut]:
    return [IssueOut(level=i.level, code=i.code, message=i.message) for i in items]


def section_status(issues: list[Issue] | list[IssueOut]) -> Literal["ok", "warning", "error"]:
    if any(i.level == "error" for i in issues):
        return "error"
    return "warning" if issues else "ok"


def _table_section(spec: SectionSpec, profile: HardwareProfile) -> SectionOut:
    assert spec.table is not None
    md = TABLES[spec.table](profile)
    empty = md == EMPTY
    issues = [Issue("warning", "empty_table", "No data for this table")] if empty else []
    if empty and spec.optional:
        issues = []
    return SectionOut(
        omitted=empty and spec.optional,
        id=spec.id,
        title=spec.title,
        kind="table",
        status=section_status(issues),
        markdown=md,
        issues=issues_out(issues),
    )


def figure_markdown(figures: list[Figure]) -> str:
    return "\n\n".join(
        f"![{FIGURE_CAPTION.get(f.kind, 'Figure')} · {f.file_name}](file:{f.file_id})"
        for f in figures[:MAX_FIGURES]
    )


def _figure_section(spec: SectionSpec, figures: list[Figure]) -> SectionOut:
    """Product / PCB images. With none uploaded the section is simply not shown."""
    shown = [f for f in figures if f.kind in spec.figure_kinds]
    return SectionOut(
        id=spec.id,
        title=spec.title,
        kind="figure",
        status="ok",
        markdown=figure_markdown(shown),
        omitted=not shown,
    )


def product_name(facts: dict[str, Fact]) -> str:
    return facts["product.name"].display if "product.name" in facts else "the product"


def write_section(
    template: DocTemplate,
    spec: SectionSpec,
    profile: HardwareProfile,
    writer: Writer,
    *,
    retriever: Retriever | None = None,
    reviewer_note: str = "",
    max_attempts: int = 2,
) -> SectionOut:
    """Write one prose section (also used by Gate 2 'regenerate section')."""
    facts = build_facts(profile)
    return _prose_section(
        template,
        spec,
        profile,
        facts,
        product_name(facts),
        writer,
        retriever,
        max_attempts,
        reviewer_note,
    )


def _prose_section(
    template: DocTemplate,
    spec: SectionSpec,
    profile: HardwareProfile,
    all_facts: dict[str, Fact],
    product: str,
    writer: Writer,
    retriever: Retriever | None,
    max_attempts: int,
    reviewer_note: str = "",
) -> SectionOut:
    shown = select(all_facts, spec.facts)
    snippets: list[Snippet] = []
    if retriever is not None:
        snippets = retriever(f"{product} {spec.title} {spec.retrieval}".strip())
    context = [s.text[:700] for s in snippets]
    evidence = evidence_text(profile, all_facts, context)

    messages = [
        {"role": "system", "content": prompts.SYSTEM},
        {
            "role": "user",
            "content": prompts.section_prompt(
                template, spec, product, shown, profile, context, reviewer_note
            ),
        },
    ]
    best: tuple[str, list[Issue], list[str]] | None = None
    attempts = 0
    p_tok = c_tok = 0
    for attempt in range(1, max_attempts + 1):
        attempts = attempt
        res = writer(messages)
        p_tok += res.prompt_tokens
        c_tok += res.completion_tokens
        draft, linked = autolink(clean(res.text), all_facts)
        # Any fact may be referenced, not only the ones shown (e.g. a .max part).
        left_out = {x.key: x.label for x in profile.left_out}
        result = check(draft, all_facts, spec.must_mention, evidence, left_out)
        if linked:
            shown_links = ", ".join(f"'{t}' → {{{{{k}}}}}" for t, k in linked[:6])
            msg = f"Typed values matched to the profile: {shown_links}"
            result.issues.append(Issue("warning", "auto_linked", msg))
        if best is None or _badness(result.issues) < _badness(best[1]):
            best = (draft, result.issues, result.used_keys)
        must_fix = [i for i in result.issues if i.level == "error" or i.code in RETRY_CODES]
        if not must_fix:
            break
        messages += [
            {"role": "assistant", "content": res.text},
            {"role": "user", "content": prompts.retry_prompt([i.message for i in must_fix])},
        ]

    assert best is not None
    draft, issues, used = best
    status = section_status(issues)
    md = LEFT_OUT if status == "error" else render(draft, all_facts)
    return SectionOut(
        id=spec.id,
        title=spec.title,
        kind="prose",
        status=status,
        markdown=md,
        draft=draft,
        used_keys=used,
        issues=issues_out(issues),
        attempts=attempts,
        sources=[f"{s.file_name} · {s.locator}" for s in snippets],
        prompt_tokens=p_tok,
        completion_tokens=c_tok,
    )


LEFT_OUT = (
    "> **Left out:** this section did not pass the consistency check, so it is not "
    "included. Its draft and the problems are kept for review."
)


def _errs(issues: list[Issue]) -> list[Issue]:
    return [i for i in issues if i.level == "error"]


# Warnings worth one rewrite: the text claims something the profile does not support.
RETRY_CODES = frozenset({"unsupported_claim"})


def _badness(issues: list[Issue]) -> tuple[int, int]:
    return len(_errs(issues)), sum(i.code in RETRY_CODES for i in issues)


def evidence_text(profile: HardwareProfile, facts: dict[str, Fact], context: list[str]) -> str:
    """Everything a claim in the prose may rest on: approved facts, BOM, pins, and the
    source passages the writer was shown."""
    parts = [f"{f.key} {f.label} {f.display} {f.conditions or ''}" for f in facts.values()]
    parts += [f"{b.description or ''} {b.mpn or ''} {b.value or ''}" for b in profile.bom]
    parts += [f"{p.signal} {p.function or ''} {p.notes or ''}" for p in profile.pins]
    parts += context
    return re.sub(r"[_.]", " ", "\n".join(parts))


def _header(template: DocTemplate, facts: dict[str, Fact], product: str, version: int) -> str:
    meta = [facts[k].display for k in ("product.model",) if k in facts]
    if "product.revision" in facts:
        meta.append(f"Hardware revision {facts['product.revision'].display}")
    if "firmware.version" in facts:
        meta.append(f"Firmware {facts['firmware.version'].display}")
    meta.append(f"Profile v{version}")
    return f"# {product} — {template.title}\n\n_{' · '.join(meta)}_"


def assemble(
    template: DocTemplate,
    profile: HardwareProfile,
    profile_version: int,
    sections: list[SectionOut],
    model: str | None,
    generated_on: date,
    *,
    approved: bool = False,
) -> tuple[str, str, int, int]:
    """Markdown of the whole document from its sections -> (markdown, status, errors, warnings).
    Run again after every Gate 2 change so the stored Markdown always matches the sections."""
    facts = build_facts(profile)
    body = [_header(template, facts, product_name(facts), profile_version)]
    for s in sections:
        if not s.omitted:
            body.append(f"## {s.title}\n\n{s.markdown}")
    footer = (
        f"_Generated {generated_on:%Y-%m-%d} by hw-doc-agent from approved hardware "
        f"profile v{profile_version}. Every value comes from that profile"
        + (f"; prose drafted by {model} and checked against it" if model else "")
        + ("; reviewed and approved at Gate 2" if approved else "")
        + "._"
    )
    body.append("---\n\n" + footer)
    live = [s for s in sections if not s.omitted]
    errors = sum(1 for s in live for i in s.issues if i.level == "error")
    warnings = sum(1 for s in live for i in s.issues if i.level == "warning")
    status = "needs_attention" if any(s.status == "error" for s in live) else "ready"
    return "\n\n".join(body) + "\n", status, errors, warnings


def generate(
    template: DocTemplate,
    profile: HardwareProfile,
    profile_version: int,
    writer: Writer,
    *,
    retriever: Retriever | None = None,
    model: str | None = None,
    on_section: Callable[[int, int, str], None] | None = None,
    max_attempts: int = 2,
    figures: list[Figure] | None = None,
) -> GeneratedDoc:
    started = time.monotonic()
    facts = build_facts(profile)
    product = product_name(facts)

    sections: list[SectionOut] = []
    for i, spec in enumerate(template.sections):
        if on_section:
            on_section(i, len(template.sections), spec.title)
        if spec.kind == "table":
            sec = _table_section(spec, profile)
        elif spec.kind == "figure":
            sec = _figure_section(spec, figures or [])
        else:
            sec = _prose_section(
                template, spec, profile, facts, product, writer, retriever, max_attempts
            )
        sec.original_markdown = sec.markdown
        sections.append(sec)

    markdown, status, errors, warnings = assemble(
        template, profile, profile_version, sections, model, datetime.now(UTC).date()
    )
    return GeneratedDoc(
        kind=template.kind,
        title=template.title,
        status=status,  # type: ignore[arg-type]
        markdown=markdown,
        sections=sections,
        model=model,
        seconds=round(time.monotonic() - started, 1),
        errors=errors,
        warnings=warnings,
    )
