"""Generated documents: start generation, list versions, read, Gate 2 review (edit,
regenerate or omit a section, approve) and export (Markdown, HTML, PDF, Word)."""

import mimetypes
import re
import uuid
from datetime import UTC, datetime
from typing import Any, Literal

from fastapi import APIRouter, HTTPException, Query, status
from fastapi.responses import Response
from pydantic import BaseModel, Field
from sqlalchemy import func, select

from app.api.deps import CurrentUser, DbSession, StorageDep, get_project_or_404
from app.docs import review
from app.docs.facts import build_facts
from app.docs.templates import TEMPLATES
from app.export.render import FORMATS, ExportMeta, Image, export
from app.jobs import queue
from app.models import Document, DocumentRevision, Job, ProfileVersion, ProjectFile
from app.schemas.api import JobOut
from app.services import documents as docsvc

router = APIRouter(tags=["documents"])


class SectionInfo(BaseModel):
    id: str
    title: str
    kind: str


class DocumentKind(BaseModel):
    kind: str
    title: str
    audience: str
    sections: list[SectionInfo]


class DocumentSummary(BaseModel):
    id: uuid.UUID
    project_id: uuid.UUID
    kind: str
    version: int
    title: str
    status: str
    profile_version: int
    model: str | None
    errors: int
    warnings: int
    seconds: float
    created_at: datetime
    review_status: str
    approved_at: datetime | None
    approved_by: str | None


class RevisionOut(BaseModel):
    section_id: str | None
    action: str
    before_markdown: str | None
    after_markdown: str | None
    note: str | None
    by: str
    created_at: datetime


class DocumentOut(DocumentSummary):
    markdown: str
    sections: list[dict[str, Any]]
    prompt_version: str
    approval_note: str | None
    review_stats: dict[str, Any] | None
    updated_at: datetime | None
    open_items: list[str]
    latest_approved_profile: int | None
    revisions: list[RevisionOut]


class EditIn(BaseModel):
    text: str = Field(max_length=review.MAX_TEXT + 500)
    note: str | None = None


class OmitIn(BaseModel):
    omit: bool = True
    note: str | None = None


class RegenerateIn(BaseModel):
    instructions: str = Field("", max_length=600)


class ApproveIn(BaseModel):
    note: str | None = None


class GenerateIn(BaseModel):
    kind: str
    profile_version: int | None = None  # default: latest approved


def _summary(d: Document) -> DocumentSummary:
    return DocumentSummary(
        id=d.id,
        project_id=d.project_id,
        kind=d.kind,
        version=d.version,
        title=d.title,
        status=d.status,
        profile_version=d.profile_version,
        model=d.model,
        errors=d.errors,
        warnings=d.warnings,
        seconds=d.seconds,
        created_at=d.created_at,
        review_status=d.review_status,
        approved_at=d.approved_at,
        approved_by=d.approved_by,
    )


def _latest_approved_profile(db: DbSession, project_id: uuid.UUID) -> int | None:
    return db.scalar(
        select(func.max(ProfileVersion.version)).where(
            ProfileVersion.project_id == project_id, ProfileVersion.approved_profile.is_not(None)
        )
    )


@router.get("/document-kinds", response_model=list[DocumentKind])
def document_kinds(_: CurrentUser) -> list[DocumentKind]:
    return [
        DocumentKind(
            kind=t.kind,
            title=t.title,
            audience=t.audience,
            sections=[SectionInfo(id=s.id, title=s.title, kind=s.kind) for s in t.sections],
        )
        for t in TEMPLATES.values()
    ]


@router.post(
    "/projects/{project_id}/documents",
    response_model=JobOut,
    status_code=status.HTTP_201_CREATED,
)
def start_generation(project_id: uuid.UUID, body: GenerateIn, db: DbSession, _: CurrentUser) -> Job:
    """Queue a generate_document job. Needs an approved profile (Gate 1). The job waits in
    'waiting_for_llm' while the LLM endpoint is offline."""
    get_project_or_404(db, project_id)
    if body.kind not in TEMPLATES:
        raise HTTPException(422, f"Unknown document kind: {body.kind}")
    stmt = select(ProfileVersion.version).where(
        ProfileVersion.project_id == project_id, ProfileVersion.approved_profile.is_not(None)
    )
    if body.profile_version is not None:
        stmt = stmt.where(ProfileVersion.version == body.profile_version)
    if db.scalar(stmt.limit(1)) is None:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            f"Profile v{body.profile_version} is not approved"
            if body.profile_version
            else "Approve a profile at Gate 1 before generating documents",
        )
    return queue.enqueue(
        db, "generate_document", project_id=project_id, payload=body.model_dump(exclude_none=True)
    )


@router.get("/projects/{project_id}/documents", response_model=list[DocumentSummary])
def list_documents(project_id: uuid.UUID, db: DbSession, _: CurrentUser) -> list[DocumentSummary]:
    get_project_or_404(db, project_id)
    rows = db.scalars(
        select(Document)
        .where(Document.project_id == project_id)
        .order_by(Document.kind, Document.version.desc())
    )
    return [_summary(d) for d in rows]


def _get(db: DbSession, document_id: uuid.UUID) -> Document:
    d = db.get(Document, document_id)
    if d is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Document not found")
    return d


def _out(db: DbSession, d: Document) -> DocumentOut:
    revs = db.scalars(
        select(DocumentRevision)
        .where(DocumentRevision.document_id == d.id)
        .order_by(DocumentRevision.created_at.desc())
    )
    return DocumentOut(
        **_summary(d).model_dump(),
        markdown=d.markdown,
        sections=d.sections,
        prompt_version=d.prompt_version,
        approval_note=d.approval_note,
        review_stats=d.review_stats,
        updated_at=d.updated_at,
        open_items=review.open_items(docsvc.sections_of(d)),
        latest_approved_profile=_latest_approved_profile(db, d.project_id),
        revisions=[
            RevisionOut(
                section_id=r.section_id,
                action=r.action,
                before_markdown=r.before_markdown,
                after_markdown=r.after_markdown,
                note=r.note,
                by=r.by,
                created_at=r.created_at,
            )
            for r in revs
        ],
    )


@router.get("/documents/{document_id}", response_model=DocumentOut)
def get_document(document_id: uuid.UUID, db: DbSession, _: CurrentUser) -> DocumentOut:
    return _out(db, _get(db, document_id))


# --- Gate 2 ------------------------------------------------------------------------------


def _locked(db: DbSession, document_id: uuid.UUID) -> Document:
    try:
        return docsvc.lock_draft(db, document_id)
    except LookupError as e:
        raise HTTPException(status.HTTP_404_NOT_FOUND, str(e)) from e
    except docsvc.DocumentLocked as e:
        raise HTTPException(status.HTTP_409_CONFLICT, str(e)) from e


def _section_index(sections: list, section_id: str) -> int:
    for i, s in enumerate(sections):
        if s.id == section_id:
            return i
    raise HTTPException(status.HTTP_404_NOT_FOUND, f"No section '{section_id}'")


@router.put("/documents/{document_id}/sections/{section_id}", response_model=DocumentOut)
def edit_section(
    document_id: uuid.UUID, section_id: str, body: EditIn, db: DbSession, user: CurrentUser
) -> DocumentOut:
    """Replace a prose section with the reviewer's text. Same value rules as the model:
    values as {{key}} placeholders; typed values must equal an approved value."""
    doc = _locked(db, document_id)
    sections = docsvc.sections_of(doc)
    i = _section_index(sections, section_id)
    profile = docsvc.profile_of(db, doc)
    try:
        new = review.edit_section(
            sections[i], body.text, build_facts(profile), docsvc.spec_of(doc, section_id)
        )
    except review.ReviewError as e:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            {"message": str(e), "issues": [i.__dict__ for i in e.issues]},
        ) from e
    before = sections[i].markdown
    sections[i] = new
    docsvc.save_sections(db, doc, sections, profile)
    docsvc.log(
        db,
        doc,
        "edit",
        user,
        section_id=section_id,
        before=before,
        after=new.markdown,
        note=body.note,
    )
    db.commit()
    return _out(db, doc)


@router.post("/documents/{document_id}/sections/{section_id}/omit", response_model=DocumentOut)
def omit_section(
    document_id: uuid.UUID, section_id: str, body: OmitIn, db: DbSession, user: CurrentUser
) -> DocumentOut:
    """Leave a section out of the document (or put it back)."""
    doc = _locked(db, document_id)
    sections = docsvc.sections_of(doc)
    i = _section_index(sections, section_id)
    if sections[i].omitted == body.omit:
        return _out(db, doc)
    if not body.omit and sections[i].kind == "figure" and not sections[i].markdown:
        raise HTTPException(status.HTTP_409_CONFLICT, "No images to show: upload one first")
    sections[i] = review.set_omitted(sections[i], body.omit)
    docsvc.save_sections(db, doc, sections, docsvc.profile_of(db, doc))
    docsvc.log(
        db, doc, "omit" if body.omit else "include", user, section_id=section_id, note=body.note
    )
    db.commit()
    return _out(db, doc)


@router.post(
    "/documents/{document_id}/sections/{section_id}/regenerate",
    response_model=JobOut,
    status_code=status.HTTP_201_CREATED,
)
def regenerate_section(
    document_id: uuid.UUID, section_id: str, body: RegenerateIn, db: DbSession, _: CurrentUser
) -> Job:
    """Queue a regenerate_section job (LLM). Optional instructions from the reviewer are
    added to the prompt; the result still has to pass the value check."""
    doc = _locked(db, document_id)
    sections = docsvc.sections_of(doc)
    sec = sections[_section_index(sections, section_id)]
    if sec.kind != "prose":
        raise HTTPException(status.HTTP_409_CONFLICT, "Only AI text sections can be regenerated")
    job = queue.enqueue(
        db,
        "regenerate_section",
        project_id=doc.project_id,
        payload={
            "document_id": str(doc.id),
            "section_id": section_id,
            "instructions": body.instructions.strip(),
            "base_revisions": sec.revisions,
        },
    )
    return job


@router.post("/documents/{document_id}/approve", response_model=DocumentOut)
def approve_document(
    document_id: uuid.UUID, body: ApproveIn, db: DbSession, user: CurrentUser
) -> DocumentOut:
    """Gate 2 approval. Blocked while a section failed the check, or if the document was
    written from an older profile than the latest approved one."""
    doc = _locked(db, document_id)
    sections = docsvc.sections_of(doc)
    blocked = review.open_items(sections)
    if blocked:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            {"message": "Fix, regenerate or omit these sections first", "open_items": blocked},
        )
    latest = _latest_approved_profile(db, doc.project_id)
    if latest is not None and latest != doc.profile_version:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            f"Written from profile v{doc.profile_version}, but v{latest} is approved now: "
            "generate it again",
        )
    for old in db.scalars(
        select(Document).where(
            Document.project_id == doc.project_id,
            Document.kind == doc.kind,
            Document.review_status == "approved",
            Document.id != doc.id,
        )
    ):
        old.review_status = "superseded"
    counts = dict(
        db.execute(
            select(DocumentRevision.action, func.count())
            .where(DocumentRevision.document_id == doc.id)
            .group_by(DocumentRevision.action)
        ).all()
    )
    doc.review_status = "approved"
    doc.approved_at = datetime.now(UTC)
    doc.approved_by = user
    doc.approval_note = (body.note or "").strip() or None
    doc.review_stats = review.review_stats(
        sections, counts.get("edit", 0), counts.get("regenerate", 0)
    )
    docsvc.save_sections(db, doc, sections, docsvc.profile_of(db, doc))
    docsvc.log(db, doc, "approve", user, note=body.note)
    db.commit()
    return _out(db, doc)


# --- Export ------------------------------------------------------------------------------


def _safe(name: str) -> str:
    return re.sub(r"[^A-Za-z0-9-]+", "_", name).strip("_")[:60] or "project"


@router.get("/documents/{document_id}/export")
def export_document(
    document_id: uuid.UUID,
    db: DbSession,
    storage: StorageDep,
    _: CurrentUser,
    format: Literal["md", "html", "pdf", "docx"] = Query("md"),
) -> Response:
    """The document as Markdown, standalone HTML, PDF or Word. Drafts are marked as not
    approved in every format."""
    d = _get(db, document_id)
    project = get_project_or_404(db, d.project_id)

    def resolve(file_id: uuid.UUID) -> Image | None:
        f = db.get(ProjectFile, file_id)
        if f is None or f.project_id != d.project_id:
            return None
        path = storage.path(f.storage_key)
        if not path.exists():
            return None
        mime = mimetypes.guess_type(f.original_name)[0] or "image/png"
        return Image(f.original_name, path.read_bytes(), mime)

    approved = d.review_status == "approved"
    footer = f"{project.name} · {d.title} v{d.version} · profile v{d.profile_version}"
    if approved and d.approved_at:
        footer += f" · approved {d.approved_at:%Y-%m-%d} by {d.approved_by}"
    meta = ExportMeta(title=f"{project.name} — {d.title}", draft=not approved, footer=footer)
    data = export(d.markdown, format, resolve, meta)
    media, ext = FORMATS[format]
    suffix = "" if approved else "_DRAFT"
    name = f"{_safe(project.name)}_{d.kind}_v{d.version}{suffix}.{ext}"
    return Response(
        data, media_type=media, headers={"Content-Disposition": f'attachment; filename="{name}"'}
    )


@router.get("/documents/{document_id}/download")
def download_document(document_id: uuid.UUID, db: DbSession, _: CurrentUser) -> Response:
    """The stored Markdown as is (Phase 4 endpoint; the export endpoint is the full one)."""
    d = _get(db, document_id)
    project = get_project_or_404(db, d.project_id)
    name = f"{_safe(project.name)}_{d.kind}_v{d.version}.md"
    return Response(
        d.markdown,
        media_type="text/markdown; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{name}"'},
    )
