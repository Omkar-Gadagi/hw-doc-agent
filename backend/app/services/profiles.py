"""Loading profile versions as HardwareProfiles, with Gate 1 decisions applied."""

import uuid

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import FieldDecision, ProfileVersion, ProfileVersionStatus
from app.profile.review import Decision, apply_decisions
from app.profile.schema import HardwareProfile


def decisions_of(v: ProfileVersion) -> list[Decision]:
    return [
        Decision(
            field_key=d.field_key,
            action=d.action,  # type: ignore[arg-type]
            choice=d.choice,
            input=d.input,
            note=d.note,
            decided_by=d.decided_by,
            decided_at=d.decided_at,
            carried_from=d.carried_from,
        )
        for d in v.decisions
    ]


def extracted_profile(v: ProfileVersion) -> HardwareProfile:
    return HardwareProfile.model_validate(v.profile)


def reviewed_profile(v: ProfileVersion) -> HardwareProfile:
    """Approved versions: the frozen approved profile. Drafts: extraction + decisions."""
    if v.approved_profile is not None:
        return HardwareProfile.model_validate(v.approved_profile)
    return apply_decisions(extracted_profile(v), decisions_of(v))


def save_decisions(
    db: Session, v: ProfileVersion, decisions: list[Decision]
) -> list[FieldDecision]:
    rows = [
        FieldDecision(
            profile_version_id=v.id,
            field_key=d.field_key,
            action=d.action,
            choice=d.choice,
            input=d.input,
            note=d.note,
            decided_by=d.decided_by,
            carried_from=d.carried_from,
        )
        for d in decisions
    ]
    db.add_all(rows)
    return rows


def previous_version(db: Session, project_id: uuid.UUID, number: int) -> ProfileVersion | None:
    return db.scalars(
        select(ProfileVersion)
        .where(ProfileVersion.project_id == project_id, ProfileVersion.version < number)
        .order_by(ProfileVersion.version.desc())
        .limit(1)
    ).first()


def approved_versions(db: Session, project_id: uuid.UUID) -> list[ProfileVersion]:
    return list(
        db.scalars(
            select(ProfileVersion)
            .where(
                ProfileVersion.project_id == project_id,
                ProfileVersion.status.in_(
                    [ProfileVersionStatus.APPROVED, ProfileVersionStatus.SUPERSEDED]
                ),
            )
            .order_by(ProfileVersion.version)
        )
    )
