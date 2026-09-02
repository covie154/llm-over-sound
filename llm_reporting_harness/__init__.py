"""Shared LLM reporting pipeline."""

import sys
from pathlib import Path


# Bridge to the retained template engine through a trusted repository-relative path.
_PYTHON_BACKEND = Path(__file__).resolve().parent.parent / "python-backend"
if str(_PYTHON_BACKEND) not in sys.path:
    sys.path.insert(0, str(_PYTHON_BACKEND))

from .adapters import MinimodemReportAdapter
from .models import ReportRequest, ReportResult
from .service import ReportingService

__all__ = ["MinimodemReportAdapter", "ReportRequest", "ReportResult", "ReportingService"]
