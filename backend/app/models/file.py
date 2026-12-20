import uuid
from datetime import datetime
from enum import StrEnum
from typing import TYPE_CHECKING

from sqlalchemy import BigInteger, ForeignKey, String, UniqueConstraint, func
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.base import Base, StrEnumType, UUIDPkMixin

if TYPE_CHECKING:
    from app.models.project import Project


class FileKind(StrEnum):
    BOM = "bom"
    PIN_MAPPING = "pin_mapping"
    SPEC_SHEET = "spec_sheet"
    DATASHEET = "datasheet"
    SCHEMATIC = "schematic"
    FIRMWARE_CONFIG = "firmware_config"
    README = "readme"
    EXISTING_DOC = "existing_doc"
    PRODUCT_IMAGE = "product_image"
    PCB_IMAGE = "pcb_image"
    GERBER = "gerber"
    OTHER = "other"


class ProjectFile(UUIDPkMixin, Base):
    __tablename__ = "project_files"
    __table_args__ = (UniqueConstraint("project_id", "sha256", name="uq_project_files_sha256"),)

    project_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("projects.id", ondelete="CASCADE"), index=True
    )
    original_name: Mapped[str] = mapped_column(String(512))
    storage_key: Mapped[str] = mapped_column(String(1024))
    content_type: Mapped[str | None] = mapped_column(String(255))
    size_bytes: Mapped[int] = mapped_column(BigInteger)
    sha256: Mapped[str] = mapped_column(String(64))
    kind: Mapped[FileKind] = mapped_column(StrEnumType(FileKind))
    classification_origin: Mapped[str] = mapped_column(
        String(16), default="filename", server_default="legacy"
    )
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())

    project: Mapped["Project"] = relationship(back_populates="files")
