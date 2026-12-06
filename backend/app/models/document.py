import uuid
from datetime import datetime
from typing import Any

from pgvector.sqlalchemy import Vector
from sqlalchemy import Computed, ForeignKey, Index, String, Text, UniqueConstraint, func
from sqlalchemy.dialects.postgresql import TSVECTOR
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, UUIDPkMixin


class Document(UUIDPkMixin, Base):
    """One generated document (datasheet, pin & wiring guide, quick start), immutable.
    Regenerating makes a new version. Always tied to the approved profile it came from."""

    __tablename__ = "documents"
    __table_args__ = (
        UniqueConstraint("project_id", "kind", "version", name="uq_documents_version"),
    )

    project_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("projects.id", ondelete="CASCADE"), index=True
    )
    kind: Mapped[str] = mapped_column(String(32))
    version: Mapped[int]
    title: Mapped[str] = mapped_column(String(200))
    status: Mapped[str] = mapped_column(String(32))  # ready | needs_attention
    profile_version_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("profile_versions.id", ondelete="CASCADE")
    )
    profile_version: Mapped[int]
    markdown: Mapped[str] = mapped_column(Text)
    sections: Mapped[list[dict[str, Any]]]
    model: Mapped[str | None] = mapped_column(String(200))
    prompt_version: Mapped[str] = mapped_column(String(16))
    errors: Mapped[int]
    warnings: Mapped[int]
    seconds: Mapped[float]
    job_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("jobs.id", ondelete="SET NULL"))
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())


class SourceChunk(UUIDPkMixin, Base):
    """A passage of text from an uploaded file, for retrieval while writing prose.

    Searchable two ways: Postgres full-text (tsv, always) and pgvector cosine distance
    (embedding, when an embeddings endpoint is configured)."""

    __tablename__ = "source_chunks"
    __table_args__ = (Index("ix_source_chunks_tsv", "tsv", postgresql_using="gin"),)

    project_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("projects.id", ondelete="CASCADE"), index=True
    )
    file_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("project_files.id", ondelete="CASCADE"), index=True
    )
    file_name: Mapped[str] = mapped_column(String(512))
    sha256: Mapped[str] = mapped_column(String(64))
    chunk_index: Mapped[int]
    locator: Mapped[str] = mapped_column(String(200))
    text: Mapped[str] = mapped_column(Text)
    tsv: Mapped[Any] = mapped_column(
        TSVECTOR, Computed("to_tsvector('english', text)", persisted=True)
    )
    embedding: Mapped[Any | None] = mapped_column(Vector())
    embedding_model: Mapped[str | None] = mapped_column(String(200))
