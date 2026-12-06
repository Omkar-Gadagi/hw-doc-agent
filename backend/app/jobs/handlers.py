"""Job handlers. Phase 2+ adds extraction, profile building, generation and export here."""

from collections import Counter
from typing import Any

from sqlalchemy import select

from app.jobs.context import JobContext
from app.jobs.registry import register
from app.llm.client import chat
from app.models.file import ProjectFile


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
