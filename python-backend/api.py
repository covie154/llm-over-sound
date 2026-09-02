from pathlib import Path
import sys

REPOSITORY_ROOT = Path(__file__).resolve().parent.parent
if str(REPOSITORY_ROOT) not in sys.path:
    sys.path.insert(0, str(REPOSITORY_ROOT))

from lib.templates.registry import TemplateRegistry
from llm_reporting_harness.audit import JsonlAuditSink
from llm_reporting_harness.config import ReportingSettings
from llm_reporting_harness.http import create_app
from llm_reporting_harness.pydantic_ai_stages import PydanticAIStages
from llm_reporting_harness.service import ReportingService


def build_app():
    settings = ReportingSettings.from_env()
    templates = Path(__file__).parent / "rpt_templates"
    service = ReportingService(
        TemplateRegistry(templates),
        PydanticAIStages(settings),
        settings,
        JsonlAuditSink(settings),
    )
    return create_app(service)


app = build_app()
