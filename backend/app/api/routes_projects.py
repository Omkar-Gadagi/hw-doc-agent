import uuid

from fastapi import APIRouter, Response, status
from sqlalchemy import func, select

from app.api.deps import CurrentUser, DbSession, StorageDep, get_project_or_404
from app.models import Project, ProjectFile
from app.schemas.api import ProjectCreate, ProjectOut, ProjectSummary, ProjectUpdate

router = APIRouter(prefix="/projects", tags=["projects"])


@router.get("", response_model=list[ProjectSummary])
def list_projects(db: DbSession, _: CurrentUser) -> list[ProjectSummary]:
    counts = (
        select(ProjectFile.project_id, func.count().label("n"))
        .group_by(ProjectFile.project_id)
        .subquery()
    )
    rows = db.execute(
        select(Project, func.coalesce(counts.c.n, 0))
        .outerjoin(counts, counts.c.project_id == Project.id)
        .order_by(Project.updated_at.desc())
    ).all()
    return [
        ProjectSummary(**ProjectOut.model_validate(p).model_dump(), file_count=n) for p, n in rows
    ]


@router.post("", response_model=ProjectOut, status_code=status.HTTP_201_CREATED)
def create_project(body: ProjectCreate, db: DbSession, _: CurrentUser) -> Project:
    project = Project(name=body.name.strip(), description=body.description)
    db.add(project)
    db.commit()
    db.refresh(project)
    return project


@router.get("/{project_id}", response_model=ProjectOut)
def get_project(project_id: uuid.UUID, db: DbSession, _: CurrentUser) -> Project:
    return get_project_or_404(db, project_id)


@router.patch("/{project_id}", response_model=ProjectOut)
def update_project(
    project_id: uuid.UUID, body: ProjectUpdate, db: DbSession, _: CurrentUser
) -> Project:
    project = get_project_or_404(db, project_id)
    if body.name is not None:
        project.name = body.name.strip()
    if body.description is not None:
        project.description = body.description
    db.commit()
    db.refresh(project)
    return project


@router.delete("/{project_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_project(
    project_id: uuid.UUID, db: DbSession, storage: StorageDep, _: CurrentUser
) -> Response:
    project = get_project_or_404(db, project_id)
    db.delete(project)
    db.commit()
    storage.delete_dir(storage.project_dir(project_id))
    return Response(status_code=status.HTTP_204_NO_CONTENT)
