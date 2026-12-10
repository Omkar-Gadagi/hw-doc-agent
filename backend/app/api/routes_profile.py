import uuid
from datetime import UTC, datetime
from typing import Any

from fastapi import APIRouter, HTTPException, Query, status
from fastapi.responses import JSONResponse, Response
from pydantic import BaseModel
from sqlalchemy import select

from app.api.deps import CurrentUser, DbSession, get_project_or_404
from app.models import FieldDecision, ProfileVersion, ProfileVersionStatus, Project
from app.profile.changelog import ApprovedVersion, ChangeLog, build_changelog
from app.profile.diff import ProfileDiff, diff_profiles
from app.profile.questions import Question, questions
from app.profile.review import (
    CHECK_PREFIX,
    Action,
    Decision,
    DecisionError,
    finalize,
    open_items,
    validate,
)
from app.profile.schema import HardwareProfile
from app.services.profiles import (
    approved_versions,
    decisions_of,
    extracted_profile,
    reviewed_profile,
)

router = APIRouter(tags=["profile"])


class ProfileVersionSummary(BaseModel):
    id: uuid.UUID
    version: int
    status: ProfileVersionStatus
    stats: dict[str, Any]  # of the reviewed profile (decisions applied)
    created_at: datetime
    approved_at: datetime | None
    approved_by: str | None
    approval_note: str | None


class ProfileVersionOut(ProfileVersionSummary):
    profile: dict[str, Any]  # reviewed profile: extraction + Gate 1 decisions
    decisions: list[Decision]
    open_items: list[str]
    can_approve: bool
    approve_blocker: str | None


class DecisionIn(BaseModel):
    action: Action
    choice: dict | None = None  # {"file_id", "locator", "display"} for "choose"
    input: str | None = None  # typed value for "edit"
    note: str | None = None


class ApproveIn(BaseModel):
    note: str | None = None


class DiffOut(BaseModel):
    from_version: int
    to_version: int
    diff: ProfileDiff
    changes: int


# ------------------------------------------------------------------ helpers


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


def _summary(v: ProfileVersion, reviewed: HardwareProfile) -> ProfileVersionSummary:
    return ProfileVersionSummary(
        id=v.id,
        version=v.version,
        status=v.status,
        stats=reviewed.stats.model_dump(mode="json"),
        created_at=v.created_at,
        approved_at=v.approved_at,
        approved_by=v.approved_by,
        approval_note=v.approval_note,
    )


def _newer_approved(db: DbSession, v: ProfileVersion) -> int | None:
    return db.scalar(
        select(ProfileVersion.version)
        .where(
            ProfileVersion.project_id == v.project_id,
            ProfileVersion.version > v.version,
            ProfileVersion.status.in_(
                [ProfileVersionStatus.APPROVED, ProfileVersionStatus.SUPERSEDED]
            ),
        )
        .limit(1)
    )


def _blocker(db: DbSession, v: ProfileVersion, open_keys: list[str]) -> str | None:
    if v.status != ProfileVersionStatus.DRAFT:
        return f"Version {v.version} is {v.status.value}"
    newer = _newer_approved(db, v)
    if newer:
        return f"A newer version (v{newer}) is already approved"
    if open_keys:
        n = len(open_keys)
        return f"{n} item{'s' if n != 1 else ''} still need{'s' if n == 1 else ''} a decision"
    return None


def _out(db: DbSession, v: ProfileVersion) -> ProfileVersionOut:
    reviewed = reviewed_profile(v)
    keys = open_items(reviewed)
    blocker = _blocker(db, v, keys)
    return ProfileVersionOut(
        **_summary(v, reviewed).model_dump(),
        profile=reviewed.model_dump(mode="json"),
        decisions=decisions_of(v),
        open_items=keys,
        can_approve=blocker is None,
        approve_blocker=blocker,
    )


def _require_draft(v: ProfileVersion) -> None:
    if v.status != ProfileVersionStatus.DRAFT:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            f"Version {v.version} is {v.status.value}; re-extract to start a new draft",
        )


# ------------------------------------------------------------------ versions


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
    return [_summary(v, reviewed_profile(v)) for v in rows]


@router.get("/projects/{project_id}/profile", response_model=ProfileVersionOut)
def latest_profile(project_id: uuid.UUID, db: DbSession, _: CurrentUser) -> ProfileVersionOut:
    get_project_or_404(db, project_id)
    return _out(db, _get_version(db, project_id, None))


@router.get("/projects/{project_id}/profile/versions/{number}", response_model=ProfileVersionOut)
def get_profile_version(
    project_id: uuid.UUID, number: int, db: DbSession, _: CurrentUser
) -> ProfileVersionOut:
    get_project_or_404(db, project_id)
    return _out(db, _get_version(db, project_id, number))


@router.get("/projects/{project_id}/profile/versions/{number}/download")
def download_profile(
    project_id: uuid.UUID,
    number: int,
    db: DbSession,
    _: CurrentUser,
    extracted: bool = Query(
        False, description="The raw extraction instead of the reviewed profile"
    ),
) -> JSONResponse:
    """The version's Hardware_Profile.json as a file download (reviewed by default)."""
    project = get_project_or_404(db, project_id)
    v = _get_version(db, project_id, number)
    body = extracted_profile(v) if extracted else reviewed_profile(v)
    safe = "".join(c if c.isalnum() or c in "-_" else "_" for c in project.name)[:60]
    suffix = "_extracted" if extracted else ""
    filename = f"{safe}_Hardware_Profile_v{number}{suffix}.json"
    return JSONResponse(
        body.model_dump(mode="json"),
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


# ------------------------------------------------------------------ Gate 1


@router.put(
    "/projects/{project_id}/profile/versions/{number}/decisions/{field_key}",
    response_model=ProfileVersionOut,
)
def decide(
    project_id: uuid.UUID,
    number: int,
    field_key: str,
    body: DecisionIn,
    db: DbSession,
    user: CurrentUser,
) -> ProfileVersionOut:
    """Record (or replace) the Gate 1 decision for one field of a draft version."""
    get_project_or_404(db, project_id)
    v = _get_version(db, project_id, number)
    _require_draft(v)
    d = Decision(field_key=field_key, decided_by=user, **body.model_dump())
    # Checks are judged as the reviewer sees them (after value decisions); values against
    # what the files gave.
    against = reviewed_profile(v) if field_key.startswith(CHECK_PREFIX) else extracted_profile(v)
    try:
        validate(against, d)
    except DecisionError as exc:
        raise HTTPException(422, str(exc)) from exc

    row = next((r for r in v.decisions if r.field_key == field_key), None)
    if row is None:
        row = FieldDecision(profile_version_id=v.id, field_key=field_key)
        v.decisions.append(row)
    row.action = d.action
    row.choice = d.choice
    row.input = d.input
    row.note = d.note
    row.decided_by = user
    row.decided_at = datetime.now(UTC)
    row.carried_from = None
    db.commit()
    db.refresh(v)
    return _out(db, v)


@router.delete(
    "/projects/{project_id}/profile/versions/{number}/decisions/{field_key}",
    response_model=ProfileVersionOut,
)
def undo_decision(
    project_id: uuid.UUID, number: int, field_key: str, db: DbSession, _: CurrentUser
) -> ProfileVersionOut:
    get_project_or_404(db, project_id)
    v = _get_version(db, project_id, number)
    _require_draft(v)
    row = next((r for r in v.decisions if r.field_key == field_key), None)
    if row is not None:
        v.decisions.remove(row)
        db.commit()
        db.refresh(v)
    return _out(db, v)


@router.post(
    "/projects/{project_id}/profile/versions/{number}/approve", response_model=ProfileVersionOut
)
def approve(
    project_id: uuid.UUID, number: int, body: ApproveIn, db: DbSession, user: CurrentUser
) -> ProfileVersionOut:
    """Gate 1: freeze the reviewed profile. Blocked while conflicts or missing required
    fields remain, or when a newer version is already approved."""
    # Lock the project so two approvals can't race.
    db.execute(select(Project.id).where(Project.id == project_id).with_for_update())
    get_project_or_404(db, project_id)
    v = _get_version(db, project_id, number)
    reviewed = reviewed_profile(v)
    keys = open_items(reviewed)
    blocker = _blocker(db, v, keys)
    if blocker:
        detail = blocker + (f": {', '.join(keys[:10])}" if keys else "")
        raise HTTPException(status.HTTP_409_CONFLICT, detail)

    for old in db.scalars(
        select(ProfileVersion).where(
            ProfileVersion.project_id == project_id,
            ProfileVersion.status == ProfileVersionStatus.APPROVED,
        )
    ):
        old.status = ProfileVersionStatus.SUPERSEDED
    v.approved_profile = finalize(reviewed).model_dump(mode="json")
    v.status = ProfileVersionStatus.APPROVED
    v.approved_at = datetime.now(UTC)
    v.approved_by = user
    v.approval_note = (body.note or "").strip() or None
    db.commit()
    db.refresh(v)
    return _out(db, v)


# ------------------------------------------------------------------ diff and change log


@router.get("/projects/{project_id}/profile/diff", response_model=DiffOut)
def diff_versions(
    project_id: uuid.UUID,
    db: DbSession,
    _: CurrentUser,
    from_version: int = Query(..., alias="from"),
    to_version: int = Query(..., alias="to"),
) -> DiffOut:
    get_project_or_404(db, project_id)
    a = reviewed_profile(_get_version(db, project_id, from_version))
    b = reviewed_profile(_get_version(db, project_id, to_version))
    d = diff_profiles(a, b)
    return DiffOut(from_version=from_version, to_version=to_version, diff=d, changes=d.count())


def _changelog(db: DbSession, project: Project, unreleased: bool) -> ChangeLog:
    approved = approved_versions(db, project.id)
    items = [
        ApprovedVersion(
            version=v.version,
            profile=reviewed_profile(v),
            approved_at=v.approved_at,
            approved_by=v.approved_by,
            note=v.approval_note,
        )
        for v in approved
    ]
    draft = None
    if unreleased:
        latest = db.scalars(
            select(ProfileVersion)
            .where(ProfileVersion.project_id == project.id)
            .order_by(ProfileVersion.version.desc())
            .limit(1)
        ).first()
        if latest is not None and latest.status == ProfileVersionStatus.DRAFT:
            draft = ApprovedVersion(version=latest.version, profile=reviewed_profile(latest))
    product = project.name
    if items:
        name = items[-1].profile.fields.get("product.name")
        if name is not None and name.display:
            product = name.display
    return build_changelog(product, items, draft)


@router.get("/projects/{project_id}/changelog", response_model=ChangeLog)
def changelog(
    project_id: uuid.UUID, db: DbSession, _: CurrentUser, unreleased: bool = False
) -> ChangeLog:
    """Deterministic Change Log from approved profile versions (plus, optionally, what
    the latest draft would change)."""
    return _changelog(db, get_project_or_404(db, project_id), unreleased)


@router.get("/projects/{project_id}/changelog/download")
def download_changelog(
    project_id: uuid.UUID, db: DbSession, _: CurrentUser, unreleased: bool = False
) -> Response:
    project = get_project_or_404(db, project_id)
    log = _changelog(db, project, unreleased)
    safe = "".join(c if c.isalnum() or c in "-_" else "_" for c in project.name)[:60]
    return Response(
        log.markdown,
        media_type="text/markdown; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{safe}_Change_Log.md"'},
    )


class QuestionsOut(BaseModel):
    project: str
    version: int
    status: str
    questions: list[Question]


@router.get("/projects/{project_id}/questions", response_model=QuestionsOut)
def hardware_questions(project_id: uuid.UUID, db: DbSession, _: CurrentUser) -> QuestionsOut:
    """Everything sent to the hardware team in the latest profile version."""
    project = get_project_or_404(db, project_id)
    v = _get_version(db, project_id, None)
    return QuestionsOut(
        project=project.name,
        version=v.version,
        status=str(v.status),
        questions=questions(reviewed_profile(v)),
    )
