"""Index and search source passages in Postgres.

Hybrid search: full-text (always available, no model needed) and, when an embeddings
endpoint is configured, pgvector cosine distance. The two rankings are merged with
reciprocal rank fusion, so either one alone still works.
"""

import logging
import re
import uuid
from dataclasses import dataclass
from pathlib import Path

from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.llm.client import embed
from app.models import SourceChunk
from app.retrieval.chunking import chunk_file

log = logging.getLogger(__name__)
RRF_K = 60


@dataclass
class IndexedFile:
    file_id: uuid.UUID
    name: str
    sha256: str
    path: Path


@dataclass
class Hit:
    file_name: str
    locator: str
    text: str
    score: float


def index_project(
    s: Session, project_id: uuid.UUID, files: list[IndexedFile], settings: Settings | None = None
) -> dict[str, int]:
    """Bring the project's chunks in line with its files. Unchanged files are skipped.
    Embeds new chunks when EMBED_BASE_URL is set (failures fall back to text search)."""
    current = {f.file_id: f for f in files}
    s.execute(
        delete(SourceChunk).where(
            SourceChunk.project_id == project_id,
            SourceChunk.file_id.not_in(list(current) or [uuid.uuid4()]),
        )
    )
    have = dict(
        s.execute(
            select(SourceChunk.file_id, SourceChunk.sha256)
            .where(SourceChunk.project_id == project_id)
            .distinct()
        ).all()
    )
    added = 0
    for f in files:
        if have.get(f.file_id) == f.sha256:
            continue
        s.execute(delete(SourceChunk).where(SourceChunk.file_id == f.file_id))
        try:
            pieces = chunk_file(f.path)
        except Exception as exc:  # unreadable file: skip, extraction already reported it
            log.warning("Could not chunk %s: %s", f.name, exc)
            continue
        for i, (locator, body) in enumerate(pieces):
            s.add(
                SourceChunk(
                    project_id=project_id,
                    file_id=f.file_id,
                    file_name=f.name,
                    sha256=f.sha256,
                    chunk_index=i,
                    locator=locator,
                    text=body,
                )
            )
            added += 1
    s.flush()

    embedded = 0
    if settings is not None and settings.embed_base_url:
        todo = s.scalars(
            select(SourceChunk).where(
                SourceChunk.project_id == project_id,
                (SourceChunk.embedding_model.is_(None))
                | (SourceChunk.embedding_model != settings.embed_model),
            )
        ).all()
        try:
            for start in range(0, len(todo), 32):
                batch = todo[start : start + 32]
                for chunk, vec in zip(batch, embed(settings, [c.text for c in batch]), strict=True):
                    chunk.embedding = vec
                    chunk.embedding_model = settings.embed_model
                    embedded += 1
        except Exception as exc:
            log.warning("Embedding failed, using full-text search only: %s", exc)
    total = s.scalar(select(func.count()).where(SourceChunk.project_id == project_id)) or 0
    return {"chunks": int(total), "added": added, "embedded": embedded}


def _or_query(q: str) -> str:
    words = [w.lower() for w in re.findall(r"[A-Za-z][A-Za-z0-9]{2,}", q)]
    return " | ".join(dict.fromkeys(words))


def search(
    s: Session, project_id: uuid.UUID, query: str, k: int = 3, settings: Settings | None = None
) -> list[Hit]:
    rankings: list[list[uuid.UUID]] = []
    tsq = _or_query(query)
    if tsq:
        q = func.to_tsquery("english", tsq)
        rows = s.execute(
            select(SourceChunk.id)
            .where(SourceChunk.project_id == project_id, SourceChunk.tsv.op("@@")(q))
            .order_by(func.ts_rank_cd(SourceChunk.tsv, q).desc())
            .limit(k * 4)
        ).scalars()
        rankings.append(list(rows))

    if settings is not None and settings.embed_base_url:
        try:
            [vec] = embed(settings, [query])
            rows = s.execute(
                select(SourceChunk.id)
                .where(
                    SourceChunk.project_id == project_id,
                    SourceChunk.embedding_model == settings.embed_model,
                )
                .order_by(SourceChunk.embedding.cosine_distance(vec))
                .limit(k * 4)
            ).scalars()
            rankings.append(list(rows))
        except Exception as exc:
            log.warning("Vector search unavailable: %s", exc)

    scores: dict[uuid.UUID, float] = {}
    for ranking in rankings:
        for rank, cid in enumerate(ranking):
            scores[cid] = scores.get(cid, 0.0) + 1.0 / (RRF_K + rank + 1)
    top = sorted(scores, key=lambda c: scores[c], reverse=True)[:k]
    if not top:
        return []
    by_id = {c.id: c for c in s.scalars(select(SourceChunk).where(SourceChunk.id.in_(top)))}
    return [
        Hit(by_id[c].file_name, by_id[c].locator, by_id[c].text, round(scores[c], 4))
        for c in top
        if c in by_id
    ]
