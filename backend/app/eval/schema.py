"""Explicit annotation and dataset contracts for extraction evaluation."""

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator


class DatasetManifest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    dataset_id: str
    product_family: str
    product_group: str
    difficulty: str
    source_directory: str
    golden: str | None = None
    annotation_status: Literal["pending_review", "legacy_reference", "independently_reviewed"]
    dataset_version: str = "1.0"
    split: Literal["development", "validation", "holdout"] = "development"
    reviewer: str | None = None
    reviewed_at: str | None = None

    @model_validator(mode="after")
    def require_review_evidence(self):
        if self.annotation_status == "independently_reviewed" and not (
            self.golden and self.reviewer and self.reviewed_at
        ):
            raise ValueError("Independent review requires golden, reviewer and reviewed_at")
        return self


class ExpectedField(BaseModel):
    value: dict[str, Any] | None = None
    status: str | None = None
    criticality: str = "unspecified"
    expected_sources: list[dict[str, str]] = Field(default_factory=list)


class GoldenProfile(BaseModel):
    # Preserve legacy reference sections while validating field annotations.
    model_config = ConfigDict(extra="allow")
    fields: dict[str, ExpectedField]


class EvaluationResult(BaseModel):
    dataset_id: str
    annotation_status: str
    independent_accuracy_verified: bool
    measurements: dict[str, Any]
