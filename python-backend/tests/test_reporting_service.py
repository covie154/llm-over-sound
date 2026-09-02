import asyncio
import os
from pathlib import Path
import subprocess
import sys

from llm_reporting_harness.models import (
    ClassificationResult,
    ExtractionResult,
    ImpressionResult,
    ReportRequest,
)
from llm_reporting_harness.service import ReportingService
from llm_reporting_harness.adapters import MinimodemReportAdapter
from lib.templates.registry import TemplateRegistry


class FakeStages:
    def __init__(self):
        self.classify_calls = 0

    async def classify(self, draft, study_types):
        self.classify_calls += 1
        return ClassificationResult(study_type="us hbs", confidence=0.95)

    async def extract(self, draft, template):
        return ExtractionResult(
            clinical_history="Pain.",
            technique={"clinical_indication": "Pain."},
            comparison="__NOT_DOCUMENTED__",
            findings={"liver": "Mild hepatomegaly."},
            supplied_impression="Mild hepatomegaly.",
            clarifications=["Confirm whether pain is right-sided."],
            evidence={"liver": "liver mildly enlarged"},
        )

    async def impression(self, rendered_findings, supplied_impression):
        return ImpressionResult(text=supplied_impression or "Mild hepatomegaly.", provenance="preserved")


def make_service(production_templates_dir):
    stages = FakeStages()
    service = ReportingService(TemplateRegistry(production_templates_dir), stages)
    return service, stages


def test_supplied_study_type_skips_classification_and_renders_marker(production_templates_dir):
    service, stages = make_service(production_templates_dir)
    result = asyncio.run(service.report(ReportRequest(draft="liver mildly enlarged", study_type="us hbs")))

    assert stages.classify_calls == 0
    assert result.status == "clarification_required"
    assert "__NOT_DOCUMENTED__" in result.rendered_findings
    assert result.final_report.index("IMPRESSION") < result.final_report.index("CLARIFICATIONS")
    assert result.metadata.model == "test"
    assert result.technique == "Ultrasound of the hepatobiliary system was performed."


def test_missing_study_type_uses_classifier(production_templates_dir):
    service, stages = make_service(production_templates_dir)
    result = asyncio.run(service.report(ReportRequest(draft="ultrasound liver")))
    assert stages.classify_calls == 1
    assert result.study_type == "US Hepatobiliary"


def test_interpolate_normal_is_opt_in(production_templates_dir):
    service, _ = make_service(production_templates_dir)
    result = asyncio.run(service.report(ReportRequest(
        draft="liver mildly enlarged", study_type="us hbs", interpolate_normal=True
    )))
    assert "The spleen is normal" in result.rendered_findings
    assert "COMMENT" not in result.rendered_findings


def test_minimodem_adapter_preserves_wire_shape(production_templates_dir):
    service, _ = make_service(production_templates_dir)
    adapter = MinimodemReportAdapter(service)
    response = adapter.process({"id": "abc1234", "fn": "report", "ct": "ultrasound liver"})
    assert response["id"] == "abc1234"
    assert response["st"] == "S"
    assert "CLARIFICATIONS" in response["ct"]


def test_backend_build_pipeline_uses_new_adapter(production_templates_dir):
    from backend import build_pipeline
    service, _ = make_service(production_templates_dir)
    pipeline = build_pipeline("llm", service=service)
    assert isinstance(pipeline, MinimodemReportAdapter)


def test_backend_import_from_python_backend_uses_root_harness():
    python_backend = Path(__file__).resolve().parents[1]
    environment = os.environ.copy()
    environment.pop("PYTHONPATH", None)

    completed = subprocess.run(
        [
            sys.executable,
            "-c",
            (
                "import backend; "
                "assert backend.MinimodemReportAdapter.__module__.startswith('llm_reporting_harness')"
            ),
        ],
        cwd=python_backend,
        env=environment,
        capture_output=True,
        text=True,
        check=False,
    )

    assert completed.returncode == 0, completed.stderr
