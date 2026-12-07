import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import ForeignKey, String, Text, func
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, UUIDPkMixin


class ImageAnalysis(UUIDPkMixin, Base):
    """The vision model's reading of one file (image, or a scanned PDF's pages).

    One row per file, replaced when the file is analyzed again. Kept apart from profile
    versions so re-extraction never calls the GPU: it reuses these readings, and only
    while sha256, model and prompt version still match.
    """

    __tablename__ = "image_analyses"

    project_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("projects.id", ondelete="CASCADE"), index=True
    )
    file_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("project_files.id", ondelete="CASCADE"), unique=True
    )
    sha256: Mapped[str] = mapped_column(String(64))
    model: Mapped[str] = mapped_column(String(200))
    prompt_version: Mapped[str] = mapped_column(String(16))
    status: Mapped[str] = mapped_column(String(16))  # ok | failed
    result: Mapped[dict[str, Any] | None]  # VisionAnalysis JSON when ok
    raw_output: Mapped[str | None] = mapped_column(Text)  # model text, kept for debugging
    error: Mapped[str | None] = mapped_column(Text)
    seconds: Mapped[float] = mapped_column(default=0.0)
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())
