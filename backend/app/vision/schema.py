"""What the vision model returns, and what is stored per analyzed file.

Models are lenient on purpose: a small vision model may omit lists, add fields or
return numbers as strings. Anything unusable is dropped rather than failing the file.
"""

import uuid
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator


class _Item(BaseModel):
    model_config = ConfigDict(extra="ignore")

    box: list[float] | None = None
    zoomed: bool = False  # read again from a close-up

    @field_validator("box", mode="before")
    @classmethod
    def _box(cls, v: object) -> list[float] | None:
        if not isinstance(v, (list, tuple)) or len(v) != 4:
            return None
        try:
            return [float(x) for x in v]
        except (TypeError, ValueError):
            return None


class ConnectorReading(_Item):
    label: str = ""
    type: str | None = None


class ComponentReading(_Item):
    ref: str = ""
    marking: str | None = None
    first_marking: str | None = None  # whole-board reading, when the close-up differs


class LabelReading(_Item):
    label: str = ""
    color: str | None = None


class MarkingReading(_Item):
    text: str = ""


class VisionReading(BaseModel):
    model_config = ConfigDict(extra="ignore")

    summary: str | None = None
    connectors: list[ConnectorReading] = Field(default_factory=list)
    components: list[ComponentReading] = Field(default_factory=list)
    leds: list[LabelReading] = Field(default_factory=list)
    buttons: list[LabelReading] = Field(default_factory=list)
    switches: list[LabelReading] = Field(default_factory=list)
    markings: list[MarkingReading] = Field(default_factory=list)

    @field_validator(
        "connectors", "components", "leds", "buttons", "switches", "markings", mode="before"
    )
    @classmethod
    def _list(cls, v: object) -> list:
        return [x for x in v if isinstance(x, dict)] if isinstance(v, list) else []


class PageText(BaseModel):
    page: int
    text: str


class VisionAnalysis(BaseModel):
    processing_config: dict = Field(default_factory=dict)
    """One file read by the vision model. Stored in image_analyses.result."""

    file_id: uuid.UUID
    sha256: str
    model: str
    prompt_version: str
    type: Literal["image", "pages"]
    width: int = 0  # size of the image sent to the model (boxes are relative to it)
    height: int = 0
    reading: VisionReading | None = None
    pages: list[PageText] = Field(default_factory=list)
