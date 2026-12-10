"""Shared by the documents API and the regenerate_section job: load a document's sections
and profile, write them back (re-assembling the Markdown), and log Gate 2 changes."""

import uuid
from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.docs.generator import SectionOut, assemble
from app.docs.templates import TEMPLATES, DocTemplate, SectionSpec
from app.models import Document, DocumentRevision, ProfileVersion
from app.profile.schema import HardwareProfile


class DocumentLocked(Exception):
    """The document is not a draft any more (approved or superseded)."""


def sections_of(doc: Document) -> list[SectionOut]:
    return [SectionOut.model_validate(s) for s in doc.sections]


def template_of(doc: Document) -> DocTemplate:
    return TEMPLATES[doc.kind]


def spec_of(doc: Document, section_id: str) -> SectionSpec | None:
    return next((s for s in template_of(doc).sections if s.id == section_id), None)


def profile_of(db: Session, doc: Document) -> HardwareProfile:
    v = db.get(ProfileVersion, doc.profile_version_id)
    if v is None or v.approved_profile is None:
        raise ValueError(f"Profile v{doc.profile_version} is no longer available")
    return HardwareProfile.model_validate(v.approved_profile)


def lock_draft(db: Session, document_id: uuid.UUID) -> Document:
    """Row-lock the document for a Gate 2 change; only drafts can change."""
    doc = db.scalars(select(Document).where(Document.id == document_id).with_for_update()).first()
    if doc is None:
        raise LookupError("Document not found")
    if doc.review_status != "draft":
        raise DocumentLocked(
            f"Version {doc.version} is {doc.review_status}; generate a new version to change it"
        )
    return doc


def save_sections(
    db: Session, doc: Document, sections: list[SectionOut], profile: HardwareProfile
) -> None:
    markdown, status, errors, warnings = assemble(
        template_of(doc),
        profile,
        doc.profile_version,
        sections,
        doc.model,
        doc.created_at.date(),
        approved=doc.review_status == "approved",
    )
    doc.sections = [s.model_dump(mode="json") for s in sections]
    doc.markdown = markdown
    doc.status = status
    doc.errors = errors
    doc.warnings = warnings
    doc.updated_at = datetime.now(UTC)


def log(
    db: Session,
    doc: Document,
    action: str,
    by: str,
    *,
    section_id: str | None = None,
    before: str | None = None,
    after: str | None = None,
    note: str | None = None,
    job_id: uuid.UUID | None = None,
) -> None:
    db.add(
        DocumentRevision(
            document_id=doc.id,
            section_id=section_id,
            action=action,
            before_markdown=before,
            after_markdown=after,
            note=(note or "").strip() or None,
            by=by,
            job_id=job_id,
        )
    )
