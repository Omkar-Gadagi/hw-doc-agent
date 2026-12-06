import uuid
from datetime import datetime
from typing import Any

from fastapi import APIRouter, HTTPException, status
from fastapi.responses import JSONResponse
from pydantic import BaseModel
from sqlalchemy import select

from app.api.deps import CurrentUser, DbSession, get_project_or_404
from app.models import ProfileVersion, ProfileVersionStatus

router = APIRouter(tags=["profile"])


class ProfileVersionSummary(BaseModel):
    id: uuid.UUID
    version: int
    status: ProfileVersionStatus
    stats: dict[str, Any]
    created_at: datetime


class ProfileVersionOut(ProfileVersionSummary):
    profile: dict[str, Any]


def _summary(v: ProfileVersion) -> ProfileVersionSummary:
    return ProfileVersionSummary(
        id=v.id, version=v.version, status=v.status, stats=v.stats, created_at=v.created_at
    )


def _get_version(db: DbSession, project_id: uuid.UUID, number: int | None) -> ProfileVersion:
    stmt = select(ProfileVersion).where(ProfileVersion.project_id == project_id)
    stmt = (
        stmt.where(ProfileVersion.version == number)
        if number is not None
        else stmt.order_by(ProfileVersion.version.desc()).limit(1)
    )
    v = db.scalars(stmt).first()
    if v is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No profile version yet")
    return v


@router.get("/projects/{project_id}/profile/versions", response_model=list[ProfileVersionSummary])
def list_versions(
    project_id: uuid.UUID, db: DbSession, _: CurrentUser
) -> list[ProfileVersionSummary]:
    get_project_or_404(db, project_id)
    rows = db.scalars(
        select(ProfileVersion)
        .where(ProfileVersion.project_id == project_id)
        .order_by(ProfileVersion.version.desc())
    )
    return [_summary(v) for v in rows]


@router.get("/projects/{project_id}/profile", response_model=ProfileVersionOut)
def latest_profile(project_id: uuid.UUID, db: DbSession, _: CurrentUser) -> ProfileVersionOut:
    get_project_or_404(db, project_id)
    v = _get_version(db, project_id, None)
    return ProfileVersionOut(**_summary(v).model_dump(), profile=v.profile)


@router.get("/projects/{project_id}/profile/versions/{number}", response_model=ProfileVersionOut)
def get_profile_version(
    project_id: uuid.UUID, number: int, db: DbSession, _: CurrentUser
) -> ProfileVersionOut:
    get_project_or_404(db, project_id)
    v = _get_version(db, project_id, number)
    return ProfileVersionOut(**_summary(v).model_dump(), profile=v.profile)


@router.get("/projects/{project_id}/profile/versions/{number}/download")
def download_profile(
    project_id: uuid.UUID, number: int, db: DbSession, _: CurrentUser
) -> JSONResponse:
    """The version's Hardware_Profile.json as a file download."""
    project = get_project_or_404(db, project_id)
    v = _get_version(db, project_id, number)
    safe = "".join(c if c.isalnum() or c in "-_" else "_" for c in project.name)[:60]
    return JSONResponse(
        v.profile,
        headers={
            "Content-Disposition": f'attachment; filename="{safe}_Hardware_Profile_v{number}.json"'
        },
    )
