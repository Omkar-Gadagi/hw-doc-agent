"""Job handlers. Phase 2+ adds extraction, profile building, generation and export here."""

from collections import Counter
from typing import Any

from sqlalchemy import func, select

from app.extractors.base import InputFile
from app.jobs.context import JobContext
from app.jobs.registry import register
from app.llm.client import chat
from app.models import ProfileVersion, ProfileVersionStatus, Project
from app.models.file import ProjectFile
from app.profile.builder import build_profile
from app.profile.review import carry_forward
from app.services.profiles import decisions_of, extracted_profile, save_decisions


@register("extract_profile", description="Extract a HardwareProfile from the project's files")
def extract_profile(ctx: JobContext) -> dict[str, Any]:
    if ctx.project_id is None:
        raise ValueError("extract_profile needs a project")
    with ctx.session() as s:
        rows = s.scalars(select(ProjectFile).where(ProjectFile.project_id == ctx.project_id)).all()
        project = s.get(Project, ctx.project_id)
        precedence = (project.settings or {}).get("precedence") if project else None
    if not rows:
        raise ValueError("Upload files before extracting a profile")

    inputs = []
    for f in rows:
        path = ctx.storage.path(f.storage_key)
        if path.is_file():
            inputs.append(
                InputFile(
                    file_id=f.id,
                    name=f.original_name,
                    kind=f.kind.value,
                    sha256=f.sha256,
                    path=path,
                )
            )

    def on_file(i: int, total: int, name: str) -> None:
        ctx.progress(5 + int(85 * i / max(total, 1)), f"Reading {name}")

    profile = build_profile(inputs, on_file=on_file, precedence=precedence)
    ctx.progress(95, "Saving profile version")

    with ctx.session() as s:
        # Lock the project row so two extractions can't take the same version number.
        s.execute(select(Project.id).where(Project.id == ctx.project_id).with_for_update())
        last = s.scalar(
            select(func.max(ProfileVersion.version)).where(
                ProfileVersion.project_id == ctx.project_id
            )
        )
        version = ProfileVersion(
            project_id=ctx.project_id,
            version=(last or 0) + 1,
            status=ProfileVersionStatus.DRAFT,
            profile=profile.model_dump(mode="json"),
            stats=profile.stats.model_dump(mode="json"),
            source_job_id=ctx.job_id,
        )
        s.add(version)
        s.flush()

        # Gate 1 decisions on fields whose readings didn't change still apply.
        carried = 0
        prev = s.scalars(
            select(ProfileVersion).where(
                ProfileVersion.project_id == ctx.project_id, ProfileVersion.version == last
            )
        ).first()
        if prev is not None and prev.decisions:
            keep = carry_forward(extracted_profile(prev), decisions_of(prev), profile, prev.version)
            save_decisions(s, version, keep)
            carried = len(keep)
        s.commit()
        number = version.version
    return {
        "version": number,
        "stats": profile.stats.model_dump(mode="json"),
        "decisions_carried": carried,
    }


@register("file_inventory", description="Check every uploaded file is intact and count by kind")
def file_inventory(ctx: JobContext) -> dict[str, Any]:
    if ctx.project_id is None:
        raise ValueError("file_inventory needs a project")
    with ctx.session() as s:
        files = s.scalars(
            select(ProjectFile)
            .where(ProjectFile.project_id == ctx.project_id)
            .order_by(ProjectFile.created_at)
        ).all()

    missing: list[str] = []
    corrupted: list[str] = []
    total = len(files)
    for i, f in enumerate(files, start=1):
        ctx.progress(int(100 * (i - 1) / max(total, 1)), f"Checking {f.original_name}")
        if not ctx.storage.exists(f.storage_key):
            missing.append(f.original_name)
        elif ctx.storage.sha256(f.storage_key) != f.sha256:
            corrupted.append(f.original_name)

    return {
        "files": total,
        "total_bytes": sum(f.size_bytes for f in files),
        "by_kind": dict(Counter(f.kind.value for f in files)),
        "missing": missing,
        "corrupted": corrupted,
    }


@register(
    "llm_ping",
    requires_llm=True,
    max_attempts=2,
    description="Send a test prompt to the LLM backend (checks the Kaggle tunnel)",
)
def llm_ping(ctx: JobContext) -> dict[str, Any]:
    ctx.progress(10, f"Calling {ctx.settings.llm_model}")
    reply = chat(
        ctx.settings,
        [{"role": "user", "content": "Reply with exactly: OK"}],
        max_tokens=16,
    )
    return {"model": ctx.settings.llm_model, "reply": reply.strip()[:200]}
