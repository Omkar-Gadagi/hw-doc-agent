import uuid
from datetime import datetime
from enum import StrEnum
from typing import Any

from sqlalchemy import ForeignKey, String, Text, UniqueConstraint, func
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.base import Base, StrEnumType, UUIDPkMixin


class ProfileVersionStatus(StrEnum):
    DRAFT = "draft"  # extracted, awaiting Gate 1
    APPROVED = "approved"  # passed Gate 1; frozen, documents are generated from it
    SUPERSEDED = "superseded"  # was approved, replaced by a newer approved version


class ProfileVersion(UUIDPkMixin, Base):
    """An immutable snapshot of a project's HardwareProfile. New extraction = new version.

    `profile` is the extraction result and never changes. Gate 1 decisions live in
    FieldDecision rows; on approval the decided profile is frozen into `approved_profile`.
    """

    __tablename__ = "profile_versions"
    __table_args__ = (UniqueConstraint("project_id", "version", name="uq_profile_versions_number"),)

    project_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("projects.id", ondelete="CASCADE"), index=True
    )
    version: Mapped[int]
    status: Mapped[ProfileVersionStatus] = mapped_column(
        StrEnumType(ProfileVersionStatus),
        default=ProfileVersionStatus.DRAFT,
        server_default=ProfileVersionStatus.DRAFT.value,
    )
    profile: Mapped[dict[str, Any]]
    stats: Mapped[dict[str, Any]]
    source_job_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("jobs.id", ondelete="SET NULL")
    )
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())

    approved_profile: Mapped[dict[str, Any] | None]
    approved_at: Mapped[datetime | None]
    approved_by: Mapped[str | None] = mapped_column(String(200))
    approval_note: Mapped[str | None] = mapped_column(Text)

    decisions: Mapped[list["FieldDecision"]] = relationship(
        back_populates="version",
        cascade="all, delete-orphan",
        passive_deletes=True,
        lazy="selectin",
        order_by="FieldDecision.field_key",
    )


class FieldDecision(UUIDPkMixin, Base):
    """An engineer's Gate 1 decision on one field of one draft profile version.

    action: accept | choose | edit | not_applicable | reject
    choice: for "choose", the chosen observation's {file_id, locator, display}
    input:  for "edit", what the engineer typed (parsed again when applied)
    """

    __tablename__ = "field_decisions"
    __table_args__ = (
        UniqueConstraint("profile_version_id", "field_key", name="uq_field_decisions_field"),
    )

    profile_version_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("profile_versions.id", ondelete="CASCADE"), index=True
    )
    field_key: Mapped[str] = mapped_column(String(300))
    action: Mapped[str] = mapped_column(String(32))
    choice: Mapped[dict[str, Any] | None]
    input: Mapped[str | None] = mapped_column(Text)
    note: Mapped[str | None] = mapped_column(Text)
    decided_by: Mapped[str] = mapped_column(String(200))
    decided_at: Mapped[datetime] = mapped_column(server_default=func.now())
    carried_from: Mapped[int | None]  # version number the decision was copied from

    version: Mapped[ProfileVersion] = relationship(back_populates="decisions")
