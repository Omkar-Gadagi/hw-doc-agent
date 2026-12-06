"""Job handlers: extraction, document generation, and utility jobs."""

from collections import Counter
from typing import Any

from sqlalchemy import func, select

from app.docs.generator import Snippet, generate
from app.docs.templates import TEMPLATES
from app.extractors.base import InputFile
from app.jobs.context import JobContext
from app.jobs.registry import register
from app.llm.client import ChatResult, chat, chat_completion
from app.models import Document, ProfileVersion, ProfileVersionStatus, Project
from app.models.file import ProjectFile
from app.profile.builder import build_profile
from app.profile.review import carry_forward
from app.profile.schema import HardwareProfile
from app.retrieval.store import IndexedFile, index_project, search
from app.services.profiles import decisions_of, extracted_profile, save_decisions


@register("extract_profile", description="Extract a HardwareProfile from the project's files")
def extract_profile(ctx: JobContext) -> dict[str, Any]:
    if ctx.project_id is None:
        raise ValueError("extract_profile needs a project")
    with ctx.session() as s:
        rows = s.scalars(select(ProjectFile).where(ProjectFile.project_id == ctx.project_id)).all()
        project = s.get(Project, ctx.project_id)
        precedence = (project.settings or {}).get("precedence") if project else None
    if not rows:
        raise ValueError("Upload files before extracting a profile")

    inputs = []
    for f in rows:
        path = ctx.storage.path(f.storage_key)
        if path.is_file():
            inputs.append(
                InputFile(
                    file_id=f.id,
                    name=f.original_name,
                    kind=f.kind.value,
                    sha256=f.sha256,
                    path=path,
                )
            )

    def on_file(i: int, total: int, name: str) -> None:
        ctx.progress(5 + int(85 * i / max(total, 1)), f"Reading {name}")

    profile = build_profile(inputs, on_file=on_file, precedence=precedence)
    ctx.progress(95, "Saving profile version")

    with ctx.session() as s:
        # Lock the project row so two extractions can't take the same version number.
        s.execute(select(Project.id).where(Project.id == ctx.project_id).with_for_update())
        last = s.scalar(
            select(func.max(ProfileVersion.version)).where(
                ProfileVersion.project_id == ctx.project_id
            )
        )
        version = ProfileVersion(
            project_id=ctx.project_id,
            version=(last or 0) + 1,
            status=ProfileVersionStatus.DRAFT,
            profile=profile.model_dump(mode="json"),
            stats=profile.stats.model_dump(mode="json"),
            source_job_id=ctx.job_id,
        )
        s.add(version)
        s.flush()

        # Gate 1 decisions on fields whose readings didn't change still apply.
        carried = 0
        prev = s.scalars(
            select(ProfileVersion).where(
                ProfileVersion.project_id == ctx.project_id, ProfileVersion.version == last
            )
        ).first()
        if prev is not None and prev.decisions:
            keep = carry_forward(extracted_profile(prev), decisions_of(prev), profile, prev.version)
            save_decisions(s, version, keep)
            carried = len(keep)
        s.commit()
        number = version.version
    return {
        "version": number,
        "stats": profile.stats.model_dump(mode="json"),
        "decisions_carried": carried,
    }


@register("file_inventory", description="Check every uploaded file is intact and count by kind")
def file_inventory(ctx: JobContext) -> dict[str, Any]:
    if ctx.project_id is None:
        raise ValueError("file_inventory needs a project")
    with ctx.session() as s:
        files = s.scalars(
            select(ProjectFile)
            .where(ProjectFile.project_id == ctx.project_id)
            .order_by(ProjectFile.created_at)
        ).all()

    missing: list[str] = []
    corrupted: list[str] = []
    total = len(files)
    for i, f in enumerate(files, start=1):
        ctx.progress(int(100 * (i - 1) / max(total, 1)), f"Checking {f.original_name}")
        if not ctx.storage.exists(f.storage_key):
            missing.append(f.original_name)
        elif ctx.storage.sha256(f.storage_key) != f.sha256:
            corrupted.append(f.original_name)

    return {
        "files": total,
        "total_bytes": sum(f.size_bytes for f in files),
        "by_kind": dict(Counter(f.kind.value for f in files)),
        "missing": missing,
        "corrupted": corrupted,
    }


@register(
    "llm_ping",
    requires_llm=True,
    max_attempts=2,
    description="Send a test prompt to the LLM backend (checks the Kaggle tunnel)",
)
def llm_ping(ctx: JobContext) -> dict[str, Any]:
    ctx.progress(10, f"Calling {ctx.settings.llm_model}")
    reply = chat(
        ctx.settings,
        [{"role": "user", "content": "Reply with exactly: OK"}],
        max_tokens=16,
    )
    return {"model": ctx.settings.llm_model, "reply": reply.strip()[:200]}


def _approved_version(s, project_id, number: int | None) -> ProfileVersion:
    stmt = select(ProfileVersion).where(
        ProfileVersion.project_id == project_id,
        ProfileVersion.approved_profile.is_not(None),
    )
    stmt = (
        stmt.where(ProfileVersion.version == number)
        if number
        else stmt.order_by(ProfileVersion.version.desc())
    )
    v = s.scalars(stmt.limit(1)).first()
    if v is None:
        raise ValueError(
            f"Profile v{number} is not approved" if number else "Approve a profile at Gate 1 first"
        )
    return v


@register(
    "generate_document",
    requires_llm=True,
    max_attempts=2,
    description="Write a document from the approved profile (LLM prose, checked tables)",
)
def generate_document(ctx: JobContext) -> dict[str, Any]:
    kind = ctx.payload.get("kind")
    template = TEMPLATES.get(kind or "")
    if template is None or ctx.project_id is None:
        raise ValueError(f"Unknown document kind: {kind!r}")

    with ctx.session() as s:
        v = _approved_version(s, ctx.project_id, ctx.payload.get("profile_version"))
        profile = HardwareProfile.model_validate(v.approved_profile)
        pv_id, pv_number = v.id, v.version
        files = [
            IndexedFile(f.id, f.original_name, f.sha256, ctx.storage.path(f.storage_key))
            for f in s.scalars(select(ProjectFile).where(ProjectFile.project_id == ctx.project_id))
        ]
        ctx.progress(3, "Indexing source text")
        indexed = index_project(s, ctx.project_id, files, ctx.settings)
        s.commit()

    def writer(messages: list[dict[str, str]]) -> ChatResult:
        return chat_completion(ctx.settings, messages)

    def on_section(i: int, total: int, title: str) -> None:
        ctx.progress(8 + int(88 * i / max(total, 1)), f"Writing: {title}")

    with ctx.session() as s:

        def retriever(query: str) -> list[Snippet]:
            hits = search(s, ctx.project_id, query, k=3, settings=ctx.settings)  # type: ignore[arg-type]
            return [Snippet(h.file_name, h.locator, h.text) for h in hits]

        doc = generate(
            template,
            profile,
            pv_number,
            writer,
            retriever=retriever,
            model=ctx.settings.llm_model,
            on_section=on_section,
        )

    with ctx.session() as s:
        s.execute(select(Project.id).where(Project.id == ctx.project_id).with_for_update())
        last = s.scalar(
            select(func.max(Document.version)).where(
                Document.project_id == ctx.project_id, Document.kind == kind
            )
        )
        row = Document(
            project_id=ctx.project_id,
            kind=template.kind,
            version=(last or 0) + 1,
            title=template.title,
            status=doc.status,
            profile_version_id=pv_id,
            profile_version=pv_number,
            markdown=doc.markdown,
            sections=[x.model_dump(mode="json") for x in doc.sections],
            model=doc.model,
            prompt_version=doc.prompt_version,
            errors=doc.errors,
            warnings=doc.warnings,
            seconds=doc.seconds,
            job_id=ctx.job_id,
        )
        s.add(row)
        s.commit()
        return {
            "document_id": str(row.id),
            "kind": kind,
            "version": row.version,
            "status": doc.status,
            "errors": doc.errors,
            "warnings": doc.warnings,
            "profile_version": pv_number,
            "chunks": indexed["chunks"],
        }
