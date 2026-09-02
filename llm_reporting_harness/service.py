from lib.templates.exceptions import TemplateNotFoundError
from lib.templates.renderer import render_report

from .config import ReportingSettings
from .errors import ModelOutputValidationError, UnknownStudyTypeError
from .models import ReportMetadata, ReportRequest, ReportResult


class ReportingService:
    def __init__(self, registry, stages, settings: ReportingSettings | None = None, audit_sink=None):
        self.registry = registry
        self.stages = stages
        self.settings = settings or ReportingSettings()
        self.audit_sink = audit_sink

    def study_types(self):
        seen = {}
        for template in self.registry._alias_index.values():
            seen[template.schema.study_name] = list(template.schema.aliases)
        return [{"study_name": name, "aliases": aliases} for name, aliases in sorted(seen.items())]

    async def report(self, request: ReportRequest) -> ReportResult:
        confidence = None
        study_type = request.study_type
        if study_type is None:
            classified = await self.stages.classify(request.draft, self.registry.get_known_aliases())
            confidence = classified.confidence
            if classified.study_type is None:
                questions = classified.clarifications or ["Specify the study type."]
                return self._clarification_only(request, questions, confidence)
            study_type = classified.study_type

        try:
            template = self.registry.get_template(study_type)
        except TemplateNotFoundError as exc:
            raise UnknownStudyTypeError("Unknown study type") from exc

        extracted = await self.stages.extract(request.draft, template)
        allowed = {field.name for field in template.schema.fields}
        unknown = set(extracted.findings) - allowed
        if unknown:
            raise ModelOutputValidationError(f"Unknown finding fields: {sorted(unknown)}")

        findings = {name: extracted.findings.get(name) for name in allowed}
        technique = dict(extracted.technique)
        technique.setdefault("phase", template.schema.technique)
        rendered = render_report(
            template=template,
            findings=findings,
            technique=technique,
            rest_normal=request.interpolate_normal,
        )
        findings_text = self._section(rendered, "FINDINGS", "COMMENT")
        impression = await self.stages.impression(findings_text, extracted.supplied_impression)
        clarifications = [*extracted.clarifications, *impression.clarifications]
        final_report = self._assemble(extracted, technique, findings_text, impression.text, clarifications)
        result = ReportResult(
            request_id=request.request_id,
            status="clarification_required" if clarifications else "complete",
            study_type=template.schema.study_name,
            clinical_history=extracted.clinical_history,
            technique=self._technique_text(technique),
            comparison=extracted.comparison,
            rendered_findings=findings_text,
            impression=impression.text,
            clarifications=clarifications,
            final_report=final_report,
            metadata=self._metadata(request, impression.provenance, confidence),
        )
        if self.audit_sink:
            self.audit_sink.write(request, extracted, result)
        return result

    def _metadata(self, request, provenance, confidence):
        return ReportMetadata(
            model=getattr(self.stages, "model_name", "test"),
            reasoning_effort=getattr(self.stages, "reasoning_effort", self.settings.reasoning_effort),
            interpolation_enabled=request.interpolate_normal,
            impression_provenance=provenance,
            classification_confidence=confidence,
        )

    def _clarification_only(self, request, questions, confidence):
        text = "CLARIFICATIONS:\n" + "\n".join(f"{i}. {q}" for i, q in enumerate(questions, 1))
        return ReportResult(
            request_id=request.request_id, status="clarification_required",
            clarifications=questions, final_report=text,
            metadata=self._metadata(request, "not_run", confidence),
        )

    @staticmethod
    def _section(report, start, end):
        marker = f"{start}\n"
        content = report.split(marker, 1)[1] if marker in report else report
        return content.split(f"\n{end}", 1)[0].strip()

    @staticmethod
    def _technique_text(values):
        value = values.get("phase") or values.get("technique")
        return str(value) if value is not None else "__NOT_DOCUMENTED__"

    @staticmethod
    def _assemble(extracted, technique, findings, impression, clarifications):
        sections = [
            f"CLINICAL HISTORY:\n{extracted.clinical_history}",
            f"TECHNIQUE:\n{ReportingService._technique_text(technique)}",
            f"COMPARISON:\n{extracted.comparison}",
            f"FINDINGS:\n{findings}",
            f"IMPRESSION:\n{impression}",
        ]
        if clarifications:
            sections.append("CLARIFICATIONS:\n" + "\n".join(f"{i}. {q}" for i, q in enumerate(clarifications, 1)))
        return "\n\n".join(sections)

