import uuid

from fastapi import APIRouter, HTTPException, Query, status
from sqlalchemy import select

from app.api.deps import CurrentUser, DbSession, get_project_or_404
from app.jobs import queue
from app.jobs.registry import UnknownJobTypeError, all_specs
from app.models import Job
from app.schemas.api import JobCreate, JobOut, JobTypeOut

router = APIRouter(tags=["jobs"])


@router.get("/job-types", response_model=list[JobTypeOut])
def list_job_types(_: CurrentUser) -> list[JobTypeOut]:
    return [
        JobTypeOut(type=s.type, description=s.description, requires_llm=s.requires_llm)
        for s in all_specs()
    ]


@router.post(
    "/projects/{project_id}/jobs", response_model=JobOut, status_code=status.HTTP_201_CREATED
)
def create_job(project_id: uuid.UUID, body: JobCreate, db: DbSession, _: CurrentUser) -> Job:
    get_project_or_404(db, project_id)
    try:
        return queue.enqueue(db, body.type, project_id=project_id, payload=body.payload)
    except UnknownJobTypeError:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, f"Unknown job type: {body.type}") from None


@router.get("/projects/{project_id}/jobs", response_model=list[JobOut])
def list_project_jobs(
    project_id: uuid.UUID,
    db: DbSession,
    _: CurrentUser,
    limit: int = Query(default=50, ge=1, le=200),
) -> list[Job]:
    get_project_or_404(db, project_id)
    return list(
        db.scalars(
            select(Job)
            .where(Job.project_id == project_id)
            .order_by(Job.created_at.desc())
            .limit(limit)
        )
    )


def _get_job_or_404(db: DbSession, job_id: uuid.UUID) -> Job:
    job = db.get(Job, job_id)
    if job is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Job not found")
    return job


@router.get("/jobs/{job_id}", response_model=JobOut)
def get_job(job_id: uuid.UUID, db: DbSession, _: CurrentUser) -> Job:
    return _get_job_or_404(db, job_id)


@router.post("/jobs/{job_id}/cancel", response_model=JobOut)
def cancel_job(job_id: uuid.UUID, db: DbSession, _: CurrentUser) -> Job:
    job = _get_job_or_404(db, job_id)
    if not queue.cancel(db, job):
        raise HTTPException(status.HTTP_409_CONFLICT, f"Job already {job.status.value}")
    return job
