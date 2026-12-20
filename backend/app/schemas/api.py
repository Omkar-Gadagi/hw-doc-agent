import uuid
from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from app.models.file import FileKind
from app.models.job import JobStatus


class ORMModel(BaseModel):
    model_config = ConfigDict(from_attributes=True)


# --- auth ---------------------------------------------------------------


class LoginRequest(BaseModel):
    username: str
    password: str


class TokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    expires_at: datetime


class MeResponse(BaseModel):
    username: str


# --- projects -----------------------------------------------------------


class ProjectCreate(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    description: str = Field(default="", max_length=5000)


class ProjectUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=200)
    description: str | None = Field(default=None, max_length=5000)


class ProjectOut(ORMModel):
    id: uuid.UUID
    name: str
    description: str
    created_at: datetime
    updated_at: datetime


class ProjectSummary(ProjectOut):
    file_count: int


# --- files --------------------------------------------------------------


class FileOut(ORMModel):
    classification_origin: str = "legacy"
    id: uuid.UUID
    project_id: uuid.UUID
    original_name: str
    content_type: str | None
    size_bytes: int
    sha256: str
    kind: FileKind
    created_at: datetime


class FileUpdate(BaseModel):
    kind: FileKind


class DuplicateFile(BaseModel):
    filename: str
    existing_file_id: uuid.UUID


class RejectedFile(BaseModel):
    filename: str
    reason: str


class UploadResult(BaseModel):
    uploaded: list[FileOut]
    duplicates: list[DuplicateFile]
    rejected: list[RejectedFile]


# --- jobs ---------------------------------------------------------------


class JobCreate(BaseModel):
    type: str
    payload: dict[str, Any] = Field(default_factory=dict)


class JobOut(ORMModel):
    id: uuid.UUID
    project_id: uuid.UUID | None
    type: str
    status: JobStatus
    payload: dict[str, Any]
    result: dict[str, Any] | None
    error: str | None
    progress: int
    message: str
    requires_llm: bool
    attempts: int
    max_attempts: int
    created_at: datetime
    started_at: datetime | None
    finished_at: datetime | None


class JobTypeOut(BaseModel):
    type: str
    description: str
    requires_llm: bool


# --- system -------------------------------------------------------------


class LlmBackendStatus(BaseModel):
    configured: bool
    available: bool
    model: str


class LlmStatus(BaseModel):
    text: LlmBackendStatus
    vision: LlmBackendStatus
