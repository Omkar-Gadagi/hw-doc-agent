import uuid
from datetime import datetime
from enum import StrEnum
from typing import Any

from sqlalchemy import ForeignKey, UniqueConstraint, func
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, StrEnumType, UUIDPkMixin


class ProfileVersionStatus(StrEnum):
    DRAFT = "draft"  # extracted, awaiting Gate 1
    APPROVED = "approved"  # Phase 3
    SUPERSEDED = "superseded"


class ProfileVersion(UUIDPkMixin, Base):
    """An immutable snapshot of a project's HardwareProfile. New extraction = new version."""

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
