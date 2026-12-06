"""Per-project source precedence (which file kind wins, per field category)."""

import uuid

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel
from sqlalchemy.orm.attributes import flag_modified

from app.api.deps import CurrentUser, DbSession, get_project_or_404
from app.models import Project
from app.profile.precedence import (
    CATEGORIES,
    ORDERABLE_KINDS,
    default_order,
    effective_order,
    validate_overrides,
)

router = APIRouter(tags=["precedence"])

KIND_LABELS = {
    "spec_sheet": "Spec sheet",
    "bom": "BOM",
    "pin_mapping": "Pin mapping",
    "firmware_config": "Firmware config",
    "datasheet": "Datasheet",
    "schematic": "Schematic",
    "existing_doc": "Existing document",
    "readme": "README / notes",
    "product_image": "Product image",
    "pcb_image": "PCB image",
    "other": "Other",
}


class CategoryOrder(BaseModel):
    category: str
    label: str
    order: list[str]
    default: list[str]
    customized: bool


class KindLabel(BaseModel):
    kind: str
    label: str


class PrecedenceOut(BaseModel):
    kinds: list[KindLabel]
    categories: list[CategoryOrder]


class PrecedenceIn(BaseModel):
    # category -> full or partial order (most authoritative first); null resets to default
    overrides: dict[str, list[str] | None]


def _out(project: Project) -> PrecedenceOut:
    overrides = (project.settings or {}).get("precedence", {})
    cats = []
    for cat, label in CATEGORIES.items():
        order = effective_order(cat, overrides)
        cats.append(
            CategoryOrder(
                category=cat,
                label=label,
                order=order,
                default=default_order(cat),
                customized=cat in overrides,
            )
        )
    return PrecedenceOut(
        kinds=[KindLabel(kind=k, label=KIND_LABELS.get(k, k)) for k in ORDERABLE_KINDS],
        categories=cats,
    )


@router.get("/projects/{project_id}/precedence", response_model=PrecedenceOut)
def get_precedence(project_id: uuid.UUID, db: DbSession, _: CurrentUser) -> PrecedenceOut:
    return _out(get_project_or_404(db, project_id))


@router.put("/projects/{project_id}/precedence", response_model=PrecedenceOut)
def set_precedence(
    project_id: uuid.UUID, body: PrecedenceIn, db: DbSession, _: CurrentUser
) -> PrecedenceOut:
    """Merge overrides into the project's settings. Applies from the next extraction."""
    project = get_project_or_404(db, project_id)
    current = dict((project.settings or {}).get("precedence", {}))
    for cat, order in body.overrides.items():
        if order is None:
            current.pop(cat, None)
        else:
            current[cat] = order
    try:
        clean = validate_overrides(current)  # type: ignore[arg-type]
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    project.settings = {**(project.settings or {}), "precedence": clean}
    flag_modified(project, "settings")
    db.commit()
    return _out(project)
