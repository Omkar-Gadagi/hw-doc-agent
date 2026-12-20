"""Vision readings per file (status, model, errors). Starting a run is the generic jobs
API with type "analyze_images"; the readings reach the profile on the next extraction."""

import uuid
from datetime import datetime

from fastapi import APIRouter
from pydantic import BaseModel
from sqlalchemy import select

from app.api.deps import CurrentUser, DbSession, SettingsDep, get_project_or_404
from app.models import ImageAnalysis, ProjectFile
from app.vision import prompts

router = APIRouter(tags=["vision"])


class ImageAnalysisOut(BaseModel):
    file_id: uuid.UUID
    file_name: str
    status: str  # ok | failed
    current: bool  # same content, model and prompt version as now
    type: str | None  # image | pages
    model: str
    error: str | None
    seconds: float
    created_at: datetime


@router.get("/projects/{project_id}/image-analyses", response_model=list[ImageAnalysisOut])
def list_image_analyses(
    project_id: uuid.UUID, db: DbSession, _: CurrentUser, settings: SettingsDep
) -> list[ImageAnalysisOut]:
    get_project_or_404(db, project_id)
    rows = db.execute(
        select(ImageAnalysis, ProjectFile)
        .join(ProjectFile, ProjectFile.id == ImageAnalysis.file_id)
        .where(ImageAnalysis.project_id == project_id)
        .order_by(ProjectFile.original_name)
    ).all()
    return [
        ImageAnalysisOut(
            file_id=a.file_id,
            file_name=f.original_name,
            status=a.status,
            current=a.sha256 == f.sha256
            and a.prompt_version == prompts.PROMPT_VERSION
            and a.model == settings.vlm_model
            and (a.result or {}).get("processing_config")
            == {
                "vlm_max_pages": settings.vlm_max_pages,
                "pdf_min_text_chars": settings.pdf_min_text_chars,
                "pdf_max_pages": settings.pdf_max_pages,
                "vlm_max_side": settings.vlm_max_side,
                "vlm_zoom": settings.vlm_zoom,
            },
            type=(a.result or {}).get("type"),
            model=a.model,
            error=a.error,
            seconds=a.seconds,
            created_at=a.created_at,
        )
        for a, f in rows
    ]
