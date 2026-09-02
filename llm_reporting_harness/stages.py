from typing import Protocol

from .models import ClassificationResult, ExtractionResult, ImpressionResult


class ModelStages(Protocol):
    async def classify(self, draft: str, study_types: list[str]) -> ClassificationResult: ...
    async def extract(self, draft: str, template) -> ExtractionResult: ...
    async def impression(self, rendered_findings: str, supplied_impression: str | None) -> ImpressionResult: ...

