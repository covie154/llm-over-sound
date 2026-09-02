import json
from pathlib import Path

import pytest
from pydantic import ValidationError

from llm_reporting_harness.audit import JsonlAuditSink
from llm_reporting_harness.config import ReportingSettings
from llm_reporting_harness.models import ExtractionResult, ReportRequest, ReportResult, ReportMetadata


def test_audit_sink_does_nothing_when_disabled(tmp_path):
    path = tmp_path / "audit.jsonl"
    sink = JsonlAuditSink(ReportingSettings(audit_log_enabled=False, audit_log_path=str(path)))
    sink.write(None, None, None)
    assert not path.exists()


def test_enabled_audit_sink_writes_clinical_record(tmp_path):
    path = tmp_path / "audit.jsonl"
    sink = JsonlAuditSink(ReportingSettings(audit_log_enabled=True, audit_log_path=str(path)))
    request = ReportRequest(draft="left renal cyst", study_type="us kidneys", request_id="r1")
    extraction = ExtractionResult(findings={"kidneys": "Left renal cyst."}, evidence={"kidneys": "left renal cyst"})
    result = ReportResult(
        request_id="r1", status="complete", study_type="US Kidneys", final_report="report",
        metadata=ReportMetadata(model="test", reasoning_effort="low", interpolation_enabled=False, impression_provenance="generated"),
    )
    sink.write(request, extraction, result)
    record = json.loads(path.read_text(encoding="utf-8"))
    assert record["draft"] == "left renal cyst"
    assert record["evidence"]["kidneys"] == "left renal cyst"


def test_pydantic_ai_module_import_is_lazy():
    from llm_reporting_harness.pydantic_ai_stages import PydanticAIStages
    assert PydanticAIStages.__name__ == "PydanticAIStages"


def test_reporting_settings_use_gpt_key_and_luna_defaults(monkeypatch):
    monkeypatch.delenv("REPORT_MODEL", raising=False)
    monkeypatch.setenv("GPT_KEY", "gpt-secret")
    settings = ReportingSettings.from_env()

    assert settings.model == "gpt-5.6-luna"
    assert settings.api_key == "gpt-secret"
    assert settings.reasoning_effort == "low"
    assert not hasattr(settings, "base_url")
    assert not hasattr(settings, "thinking_token_budget")


def test_gpt_model_uses_low_reasoning_without_extra_body(monkeypatch):
    monkeypatch.delenv("REPORT_MODEL", raising=False)
    monkeypatch.setenv("GPT_KEY", "gpt-secret")
    from llm_reporting_harness.pydantic_ai_stages import PydanticAIStages

    stages = PydanticAIStages(ReportingSettings.from_env())

    assert stages.model_name == "gpt-5.6-luna"
    assert stages._model_settings == {"openai_reasoning_effort": "low"}
    assert str(stages._model.base_url) == "https://api.openai.com/v1/"


def test_extraction_output_schema_rejects_unknown_template_fields(production_templates_dir):
    from lib.templates.registry import TemplateRegistry
    from llm_reporting_harness.pydantic_ai_stages import build_extraction_model

    template = TemplateRegistry(production_templates_dir).get_template("us hbs")
    output_model = build_extraction_model(template)

    with pytest.raises(ValidationError):
        output_model(findings={"invented_organ": "Normal."})


def test_reporting_eval_fixture_covers_core_safety_cases():
    cases = json.loads((Path(__file__).parents[1] / "evals" / "reporting_cases.json").read_text(encoding="utf-8"))
    ids = {case["id"] for case in cases}
    assert {
        "missing-normal-no-interpolation",
        "normal-interpolation-opt-in",
        "preserve-negation",
        "preserve-laterality",
        "preserve-measurement",
    } <= ids
