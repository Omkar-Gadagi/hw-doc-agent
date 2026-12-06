"""Generated documents: start generation, list versions, read, download."""

import re
import uuid
from datetime import datetime
from typing import Any

from fastapi import APIRouter, HTTPException, status
from fastapi.responses import Response
from pydantic import BaseModel
from sqlalchemy import select

from app.api.deps import CurrentUser, DbSession, get_project_or_404
from app.docs.templates import TEMPLATES
from app.jobs import queue
from app.models import Document, Job, ProfileVersion
from app.schemas.api import JobOut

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


class DocumentOut(DocumentSummary):
    markdown: str
    sections: list[dict[str, Any]]
    prompt_version: str


class GenerateIn(BaseModel):
    kind: str
    profile_version: int | None = None  # default: latest approved


def _summary(d: Document) -> DocumentSummary:
    return DocumentSummary(
        id=d.id,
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


@router.get("/documents/{document_id}", response_model=DocumentOut)
def get_document(document_id: uuid.UUID, db: DbSession, _: CurrentUser) -> DocumentOut:
    d = _get(db, document_id)
    return DocumentOut(
        **_summary(d).model_dump(),
        markdown=d.markdown,
        sections=d.sections,
        prompt_version=d.prompt_version,
    )


@router.get("/documents/{document_id}/download")
def download_document(document_id: uuid.UUID, db: DbSession, _: CurrentUser) -> Response:
    d = _get(db, document_id)
    project = get_project_or_404(db, d.project_id)
    safe = re.sub(r"[^A-Za-z0-9-]+", "_", project.name).strip("_")[:60] or "project"
    return Response(
        d.markdown,
        media_type="text/markdown; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{safe}_{d.kind}_v{d.version}.md"'},
    )
