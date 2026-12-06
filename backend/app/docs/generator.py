"""Generate a document from an approved profile.

For each section of the template:
  table  -> rendered by code from the profile
  prose  -> LLM writes under the slot contract; slots.check() validates it; on errors the
            LLM gets one retry with the problems listed; placeholders are then rendered.

A prose section that still breaks the contract is NOT put in the document: its draft is
kept for review and the document is marked needs_attention. Unchecked numbers never ship.
"""

import re
import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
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


class SectionOut(BaseModel):
    id: str
    title: str
    kind: Literal["prose", "table"]
    status: Literal["ok", "warning", "error"]
    markdown: str  # what goes in the document
    draft: str | None = None  # the LLM's raw text with placeholders (prose only)
    used_keys: list[str] = Field(default_factory=list)
    issues: list[IssueOut] = Field(default_factory=list)
    attempts: int = 0
    sources: list[str] = Field(default_factory=list)  # retrieved context, "file · locator"
    prompt_tokens: int = 0
    completion_tokens: int = 0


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


def _issues(items: list[Issue]) -> list[IssueOut]:
    return [IssueOut(level=i.level, code=i.code, message=i.message) for i in items]


def _status(issues: list[Issue] | list[IssueOut]) -> Literal["ok", "warning", "error"]:
    if any(i.level == "error" for i in issues):
        return "error"
    return "warning" if issues else "ok"


def _table_section(spec: SectionSpec, profile: HardwareProfile) -> SectionOut:
    assert spec.table is not None
    md = TABLES[spec.table](profile)
    issues = [Issue("warning", "empty_table", "No data for this table")] if md == EMPTY else []
    return SectionOut(
        id=spec.id,
        title=spec.title,
        kind="table",
        status=_status(issues),
        markdown=md,
        issues=_issues(issues),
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
) -> SectionOut:
    shown = select(all_facts, spec.facts)
    snippets: list[Snippet] = []
    if retriever is not None:
        snippets = retriever(f"{product} {spec.title} {spec.retrieval}".strip())
    context = [s.text[:700] for s in snippets]

    messages = [
        {"role": "system", "content": prompts.SYSTEM},
        {
            "role": "user",
            "content": prompts.section_prompt(template, spec, product, shown, profile, context),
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
        result = check(draft, all_facts, spec.must_mention)
        if linked:
            shown_links = ", ".join(f"'{t}' → {{{{{k}}}}}" for t, k in linked[:6])
            msg = f"Typed values matched to the profile: {shown_links}"
            result.issues.append(Issue("warning", "auto_linked", msg))
        if best is None or len(result.errors) < len(_errs(best[1])):
            best = (draft, result.issues, result.used_keys)
        if not result.errors:
            break
        messages += [
            {"role": "assistant", "content": res.text},
            {"role": "user", "content": prompts.retry_prompt([i.message for i in result.errors])},
        ]

    assert best is not None
    draft, issues, used = best
    status = _status(issues)
    if status == "error":
        md = (
            "> **Left out:** this section did not pass the consistency check, so it is not "
            "included. Its draft and the problems are kept for review."
        )
    else:
        md = render(draft, all_facts)
    return SectionOut(
        id=spec.id,
        title=spec.title,
        kind="prose",
        status=status,
        markdown=md,
        draft=draft,
        used_keys=used,
        issues=_issues(issues),
        attempts=attempts,
        sources=[f"{s.file_name} · {s.locator}" for s in snippets],
        prompt_tokens=p_tok,
        completion_tokens=c_tok,
    )


def _errs(issues: list[Issue]) -> list[Issue]:
    return [i for i in issues if i.level == "error"]


def _header(template: DocTemplate, facts: dict[str, Fact], product: str, version: int) -> str:
    meta = [facts[k].display for k in ("product.model",) if k in facts]
    if "product.revision" in facts:
        meta.append(f"Hardware revision {facts['product.revision'].display}")
    if "firmware.version" in facts:
        meta.append(f"Firmware {facts['firmware.version'].display}")
    meta.append(f"Profile v{version}")
    return f"# {product} — {template.title}\n\n_{' · '.join(meta)}_"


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
) -> GeneratedDoc:
    started = time.monotonic()
    facts = build_facts(profile)
    product = facts["product.name"].display if "product.name" in facts else "the product"

    sections: list[SectionOut] = []
    for i, spec in enumerate(template.sections):
        if on_section:
            on_section(i, len(template.sections), spec.title)
        if spec.kind == "table":
            sections.append(_table_section(spec, profile))
        else:
            sections.append(
                _prose_section(
                    template, spec, profile, facts, product, writer, retriever, max_attempts
                )
            )

    body = [_header(template, facts, product, profile_version)]
    for s in sections:
        body.append(f"## {s.title}\n\n{s.markdown}")
    footer = (
        f"_Generated {datetime.now(UTC):%Y-%m-%d} by hw-doc-agent from approved hardware "
        f"profile v{profile_version}. Every value comes from that profile"
        + (f"; prose drafted by {model} and checked against it" if model else "")
        + "._"
    )
    body.append("---\n\n" + footer)

    errors = sum(1 for s in sections for i in s.issues if i.level == "error")
    warnings = sum(1 for s in sections for i in s.issues if i.level == "warning")
    return GeneratedDoc(
        kind=template.kind,
        title=template.title,
        status="needs_attention" if any(s.status == "error" for s in sections) else "ready",
        markdown="\n\n".join(body) + "\n",
        sections=sections,
        model=model,
        seconds=round(time.monotonic() - started, 1),
        errors=errors,
        warnings=warnings,
    )
