import re
import uuid

from fastapi import APIRouter, HTTPException, Response, UploadFile, status
from fastapi.responses import FileResponse
from sqlalchemy import func, select

from app.api.deps import (
    CurrentUser,
    DbSession,
    SettingsDep,
    StorageDep,
    get_project_or_404,
)
from app.core.storage import FileTooLargeError
from app.extractors.classification import classify_content
from app.models import ProjectFile
from app.models.file import FileKind
from app.schemas.api import (
    DuplicateFile,
    FileOut,
    FileUpdate,
    RejectedFile,
    UploadResult,
)
from app.services.file_kinds import detect_kind, is_allowed

router = APIRouter(tags=["files"])


@router.get("/projects/{project_id}/files", response_model=list[FileOut])
def list_files(project_id: uuid.UUID, db: DbSession, _: CurrentUser) -> list[ProjectFile]:
    get_project_or_404(db, project_id)
    return list(
        db.scalars(
            select(ProjectFile)
            .where(ProjectFile.project_id == project_id)
            .order_by(ProjectFile.created_at)
        )
    )


@router.post("/projects/{project_id}/files", response_model=UploadResult)
def upload_files(
    project_id: uuid.UUID,
    files: list[UploadFile],
    db: DbSession,
    storage: StorageDep,
    settings: SettingsDep,
    _: CurrentUser,
) -> UploadResult:
    project = get_project_or_404(db, project_id)
    result = UploadResult(uploaded=[], duplicates=[], rejected=[])

    for upload in files:
        # Browsers may send a full client path; keep only the base name.
        name = re.split(r"[\\/]", (upload.filename or "").strip())[-1] or "unnamed"
        if not is_allowed(name):
            result.rejected.append(RejectedFile(filename=name, reason="File type not supported"))
            continue

        file_id = uuid.uuid4()
        key = storage.file_key(project.id, file_id, name)
        try:
            size, sha = storage.save_stream(upload.file, key, settings.max_upload_bytes)
        except FileTooLargeError:
            result.rejected.append(
                RejectedFile(filename=name, reason=f"Larger than {settings.max_upload_mb} MB")
            )
            continue
        if size == 0:
            storage.delete(key)
            result.rejected.append(RejectedFile(filename=name, reason="File is empty"))
            continue

        existing = db.scalar(
            select(ProjectFile.id).where(
                ProjectFile.project_id == project.id, ProjectFile.sha256 == sha
            )
        )
        if existing is not None:
            storage.delete(key)
            result.duplicates.append(DuplicateFile(filename=name, existing_file_id=existing))
            continue

        classification = classify_content(storage.path(key), detect_kind(name).value, "filename")
        row = ProjectFile(
            id=file_id,
            project_id=project.id,
            original_name=name[:512],
            storage_key=key,
            content_type=upload.content_type,
            size_bytes=size,
            sha256=sha,
            kind=FileKind(classification.kind),
            classification_origin=classification.origin,
        )
        db.add(row)
        db.commit()
        db.refresh(row)
        result.uploaded.append(FileOut.model_validate(row))

    if result.uploaded:
        project.updated_at = func.now()
        db.commit()
    return result


def _get_file_or_404(db: DbSession, file_id: uuid.UUID) -> ProjectFile:
    row = db.get(ProjectFile, file_id)
    if row is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "File not found")
    return row


@router.patch("/files/{file_id}", response_model=FileOut)
def update_file(file_id: uuid.UUID, body: FileUpdate, db: DbSession, _: CurrentUser) -> ProjectFile:
    row = _get_file_or_404(db, file_id)
    row.kind = body.kind
    row.classification_origin = "manual"
    db.commit()
    db.refresh(row)
    return row


@router.get("/files/{file_id}/content")
def download_file(
    file_id: uuid.UUID, db: DbSession, storage: StorageDep, _: CurrentUser
) -> FileResponse:
    row = _get_file_or_404(db, file_id)
    if not storage.exists(row.storage_key):
        raise HTTPException(status.HTTP_410_GONE, "File content is missing from storage")
    return FileResponse(
        storage.path(row.storage_key),
        media_type=row.content_type or "application/octet-stream",
        filename=row.original_name,
    )


@router.delete("/files/{file_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_file(file_id: uuid.UUID, db: DbSession, storage: StorageDep, _: CurrentUser) -> Response:
    row = _get_file_or_404(db, file_id)
    key = row.storage_key
    db.delete(row)
    db.commit()
    storage.delete(key)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
