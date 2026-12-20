"""Job handlers: extraction, image analysis, document generation, and utility jobs."""

import time
import uuid
from collections import Counter
from typing import Any

from sqlalchemy import func, select

from app.docs import review as doc_review
from app.docs.generator import Figure, Snippet, generate, write_section
from app.docs.templates import TEMPLATES
from app.extractors.base import InputFile
from app.extractors.pdf_layout import classify_pdf_pages
from app.jobs import queue
from app.jobs.context import JobContext
from app.jobs.registry import register
from app.llm.client import ChatResult, chat, chat_completion, vision_completion
from app.models import Document, ImageAnalysis, ProfileVersion, ProfileVersionStatus, Project
from app.models.file import ProjectFile
from app.profile.builder import build_profile
from app.profile.review import carry_forward
from app.profile.schema import HardwareProfile
from app.retrieval.store import IndexedFile, index_project, search
from app.services import documents as docsvc
from app.services.profiles import decisions_of, extracted_profile, save_decisions
from app.vision import prompts as vision_prompts
from app.vision.reader import VisionParseError, read_image, read_pages
from app.vision.schema import VisionAnalysis

IMAGE_KINDS = {"product_image", "pcb_image"}


def _vision_by_file(s, project_id, settings=None) -> dict[str, VisionAnalysis]:
    """Stored vision readings that are still current, by file id."""
    rows = s.scalars(
        select(ImageAnalysis).where(
            ImageAnalysis.project_id == project_id, ImageAnalysis.status == "ok"
        )
    ).all()
    return {
        str(r.file_id): VisionAnalysis.model_validate(r.result)
        for r in rows
        if r.result
        and (
            settings is None
            or (
                r.model == settings.vlm_model
                and r.prompt_version == vision_prompts.PROMPT_VERSION
                and r.result.get("processing_config")
                == {
                    "vlm_max_pages": settings.vlm_max_pages,
                    "pdf_min_text_chars": settings.pdf_min_text_chars,
                    "pdf_max_pages": settings.pdf_max_pages,
                    "vlm_max_side": settings.vlm_max_side,
                    "vlm_zoom": settings.vlm_zoom,
                }
            )
        )
    }


@register("extract_profile", description="Extract a HardwareProfile from the project's files")
def extract_profile(ctx: JobContext) -> dict[str, Any]:
    if ctx.project_id is None:
        raise ValueError("extract_profile needs a project")
    with ctx.session() as s:
        rows = s.scalars(select(ProjectFile).where(ProjectFile.project_id == ctx.project_id)).all()
        project = s.get(Project, ctx.project_id)
        precedence = (project.settings or {}).get("precedence") if project else None
        vision = _vision_by_file(s, ctx.project_id, ctx.settings)
    if not rows:
        raise ValueError("Upload files before extracting a profile")

    inputs = []
    for f in rows:
        path = ctx.storage.path(f.storage_key)
        inputs.append(
            InputFile(
                file_id=f.id,
                name=f.original_name,
                kind=f.kind.value,
                sha256=f.sha256,
                path=path,
                classification_origin=f.classification_origin,
            )
        )

    def on_file(i: int, total: int, name: str) -> None:
        ctx.progress(5 + int(85 * i / max(total, 1)), f"Reading {name}")

    profile = build_profile(
        inputs,
        on_file=on_file,
        precedence=precedence,
        vision=vision,
        pdf_max_pages=ctx.settings.pdf_max_pages,
        pdf_min_text_chars=ctx.settings.pdf_min_text_chars,
    )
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


def _needs_vision(f: ProjectFile, path, min_text_chars=40, max_pages=200) -> str | None:
    """'image' or 'pages' if the vision model should read this file, else None."""
    if f.kind.value in IMAGE_KINDS:
        return "image"
    name = f.original_name.lower()
    if name.endswith(".pdf") and f.kind.value != "schematic":
        try:
            return (
                "pages"
                if any(
                    p["status"] == "pending_ai"
                    for p in classify_pdf_pages(path, min_text_chars, max_pages)
                )
                else None
            )
        except Exception:
            return None
    return None


@register(
    "analyze_images",
    requires_vlm=True,
    max_attempts=2,
    description="Read product/PCB images and scanned PDFs with the vision model",
)
def analyze_images(ctx: JobContext) -> dict[str, Any]:
    """Payload: {"force": bool}. Files already read with the same content, model and
    prompt version are skipped unless force. Then a new extraction is queued so the
    readings show up at Gate 1 as suggestions and checks."""
    if ctx.project_id is None:
        raise ValueError("analyze_images needs a project")
    force = bool(ctx.payload.get("force"))
    model = ctx.settings.vlm_model
    processing_config = {
        "vlm_max_pages": ctx.settings.vlm_max_pages,
        "pdf_min_text_chars": ctx.settings.pdf_min_text_chars,
        "pdf_max_pages": ctx.settings.pdf_max_pages,
        "vlm_max_side": ctx.settings.vlm_max_side,
        "vlm_zoom": ctx.settings.vlm_zoom,
    }
    with ctx.session() as s:
        rows = s.scalars(select(ProjectFile).where(ProjectFile.project_id == ctx.project_id)).all()
        done = {
            a.file_id: a
            for a in s.scalars(
                select(ImageAnalysis).where(ImageAnalysis.project_id == ctx.project_id)
            )
        }
    todo = []
    for f in rows:
        path = ctx.storage.path(f.storage_key)
        kind = (
            _needs_vision(f, path, ctx.settings.pdf_min_text_chars, ctx.settings.pdf_max_pages)
            if path.is_file()
            else None
        )
        if kind is None:
            continue
        prev = done.get(f.id)
        current = (
            prev is not None
            and prev.status == "ok"
            and prev.sha256 == f.sha256
            and prev.model == model
            and prev.prompt_version == vision_prompts.PROMPT_VERSION
            and (prev.result or {}).get("processing_config") == processing_config
        )
        if force or not current:
            todo.append((f, path, kind))
    if not todo and not force:
        skipped = sum(1 for f in rows if f.id in done)
        return {"analyzed": 0, "failed": 0, "skipped": skipped, "extract_job_id": None}

    def call(prompt: str, png: bytes) -> str:
        return vision_completion(ctx.settings, prompt, png).text

    analyzed = failed = 0
    errors: list[str] = []
    for i, (f, path, kind) in enumerate(todo):
        ctx.progress(5 + int(85 * i / len(todo)), f"Reading {f.original_name}")
        started = time.monotonic()
        result: dict[str, Any] | None = None
        error: str | None = None
        try:
            if kind == "image":
                reading, w, h = read_image(
                    path, call, ctx.settings.vlm_max_side, ctx.settings.vlm_zoom
                )
                analysis = VisionAnalysis(
                    file_id=f.id,
                    sha256=f.sha256,
                    model=model,
                    prompt_version=vision_prompts.PROMPT_VERSION,
                    type="image",
                    width=w,
                    height=h,
                    reading=reading,
                )
            else:
                analysis = VisionAnalysis(
                    file_id=f.id,
                    sha256=f.sha256,
                    model=model,
                    prompt_version=vision_prompts.PROMPT_VERSION,
                    type="pages",
                    pages=read_pages(
                        path,
                        call,
                        ctx.settings.vlm_max_pages,
                        ctx.settings.pdf_min_text_chars,
                        ctx.settings.pdf_max_pages,
                    ),
                )
            analysis.processing_config = processing_config
            result = analysis.model_dump(mode="json")
            analyzed += 1
        except VisionParseError as exc:  # the model answered, but not usable: keep going
            error = str(exc)
            failed += 1
            errors.append(f"{f.original_name}: {error}")
        with ctx.session() as s:
            row = s.scalars(select(ImageAnalysis).where(ImageAnalysis.file_id == f.id)).first()
            if row is None:
                row = ImageAnalysis(project_id=ctx.project_id, file_id=f.id)
                s.add(row)
            row.sha256, row.model = f.sha256, model
            row.prompt_version = vision_prompts.PROMPT_VERSION
            row.status = "ok" if result else "failed"
            row.result, row.error = result, error
            row.raw_output = None
            row.seconds = round(time.monotonic() - started, 1)
            s.commit()

    ctx.progress(95, "Queueing a new extraction")
    with ctx.session() as s:
        extract = queue.enqueue(s, "extract_profile", project_id=ctx.project_id)
    return {
        "analyzed": analyzed,
        "failed": failed,
        "skipped": len(rows) - len(todo),
        "errors": errors[:5],
        "extract_job_id": str(extract.id),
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
        rows = s.scalars(
            select(ProjectFile)
            .where(ProjectFile.project_id == ctx.project_id)
            .order_by(ProjectFile.created_at)
        ).all()
        files = [
            IndexedFile(f.id, f.original_name, f.sha256, ctx.storage.path(f.storage_key))
            for f in rows
        ]
        figures = [
            Figure(f.id, f.original_name, str(f.kind)) for f in rows if f.kind in IMAGE_KINDS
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
            figures=figures,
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


@register(
    "regenerate_section",
    requires_llm=True,
    max_attempts=2,
    description="Gate 2: write one section of a draft document again (optional reviewer request)",
)
def regenerate_section(ctx: JobContext) -> dict[str, Any]:
    doc_id = uuid.UUID(str(ctx.payload.get("document_id")))
    section_id = str(ctx.payload.get("section_id"))
    note = str(ctx.payload.get("instructions") or "")

    with ctx.session() as s:
        doc = s.get(Document, doc_id)
        if doc is None:
            raise ValueError("Document not found")
        spec = docsvc.spec_of(doc, section_id)
        if spec is None or spec.kind != "prose":
            raise ValueError(f"'{section_id}' is not an AI text section")
        template = docsvc.template_of(doc)
        profile = docsvc.profile_of(s, doc)
        project_id = doc.project_id
    ctx.progress(10, f"Writing: {spec.title}")

    with ctx.session() as s:

        def retriever(query: str) -> list[Snippet]:
            hits = search(s, project_id, query, k=3, settings=ctx.settings)
            return [Snippet(h.file_name, h.locator, h.text) for h in hits]

        new = write_section(
            template,
            spec,
            profile,
            lambda messages: chat_completion(ctx.settings, messages),
            retriever=retriever,
            reviewer_note=note,
        )

    with ctx.session() as s:
        doc = docsvc.lock_draft(s, doc_id)  # still a draft? (raises if approved meanwhile)
        sections = docsvc.sections_of(doc)
        i = next(n for n, x in enumerate(sections) if x.id == section_id)
        base = ctx.payload.get("base_revisions")
        if base is not None and sections[i].revisions != base:
            raise ValueError(
                "The section was changed while it was being rewritten; regenerate it again"
            )
        before = sections[i].markdown
        sections[i] = doc_review.replace_section(sections[i], new)
        docsvc.save_sections(s, doc, sections, profile)
        docsvc.log(
            s,
            doc,
            "regenerate",
            "ai",
            section_id=section_id,
            before=before,
            after=sections[i].markdown,
            note=note or None,
            job_id=ctx.job_id,
        )
        s.commit()
        return {
            "document_id": str(doc_id),
            "section_id": section_id,
            "status": sections[i].status,
            "attempts": new.attempts,
            "document_status": doc.status,
        }
