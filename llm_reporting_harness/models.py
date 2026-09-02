from typing import Literal
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field, field_validator


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class ReportRequest(StrictModel):
    draft: str
    study_type: str | None = None
    interpolate_normal: bool = False
    request_id: str = Field(default_factory=lambda: uuid4().hex)

    @field_validator("draft")
    @classmethod
    def draft_not_blank(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("draft must not be blank")
        return value


class ClassificationResult(StrictModel):
    study_type: str | None = None
    confidence: float = Field(ge=0, le=1)
    clarifications: list[str] = Field(default_factory=list)


class ExtractionResult(StrictModel):
    clinical_history: str = "__NOT_DOCUMENTED__"
    technique: dict[str, str | int | float | None] = Field(default_factory=dict)
    comparison: str = "__NOT_DOCUMENTED__"
    findings: dict[str, str | None]
    supplied_impression: str | None = None
    clarifications: list[str] = Field(default_factory=list)
    evidence: dict[str, str] = Field(default_factory=dict)


class ImpressionResult(StrictModel):
    text: str
    provenance: Literal["preserved", "normalized", "generated"]
    clarifications: list[str] = Field(default_factory=list)


class ReportMetadata(StrictModel):
    model: str
    reasoning_effort: str
    interpolation_enabled: bool
    impression_provenance: str
    classification_confidence: float | None = None
    retries: int = 0


class ReportResult(StrictModel):
    request_id: str
    status: Literal["complete", "clarification_required"]
    study_type: str | None = None
    clinical_history: str | None = None
    technique: str | None = None
    comparison: str | None = None
    rendered_findings: str | None = None
    impression: str | None = None
    clarifications: list[str] = Field(default_factory=list)
    final_report: str
    metadata: ReportMetadata

