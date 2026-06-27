"""
lib — minimodem transport + LLM pipeline for the radiology backend.

The LLM pipeline code lives in the llm-reporting-pipeline submodule
(python-backend/llm-reporting-pipeline/llm_pipeline/). This __init__ adds the
submodule to sys.path and aliases its modules into the lib.* namespace so all
existing imports (from lib.pipeline, from lib.templates.*, etc.) continue to work
without any changes to callers.
"""

import os
import sys

# ── Add submodule to path so `import llm_pipeline` resolves ──────────────────
_submodule = os.path.join(os.path.dirname(os.path.dirname(__file__)), "llm-reporting-pipeline")
if _submodule not in sys.path:
    sys.path.insert(0, _submodule)

# ── Import submodule package and alias into lib.* namespace ──────────────────
import llm_pipeline as _lp
import llm_pipeline.pipeline as _lp_pipeline
import llm_pipeline.template_schema as _lp_template_schema
import llm_pipeline.templates as _lp_templates
import llm_pipeline.templates.loader as _lp_loader
import llm_pipeline.templates.registry as _lp_registry
import llm_pipeline.templates.schema as _lp_schema
import llm_pipeline.templates.renderer as _lp_renderer
import llm_pipeline.templates.composer as _lp_composer
import llm_pipeline.templates.exceptions as _lp_exceptions
import llm_pipeline.templates.defaults as _lp_defaults

_this_pkg = __name__  # "lib"
sys.modules[f"{_this_pkg}.pipeline"] = _lp_pipeline
sys.modules[f"{_this_pkg}.template_schema"] = _lp_template_schema
sys.modules[f"{_this_pkg}.templates"] = _lp_templates
sys.modules[f"{_this_pkg}.templates.loader"] = _lp_loader
sys.modules[f"{_this_pkg}.templates.registry"] = _lp_registry
sys.modules[f"{_this_pkg}.templates.schema"] = _lp_schema
sys.modules[f"{_this_pkg}.templates.renderer"] = _lp_renderer
sys.modules[f"{_this_pkg}.templates.composer"] = _lp_composer
sys.modules[f"{_this_pkg}.templates.exceptions"] = _lp_exceptions
sys.modules[f"{_this_pkg}.templates.defaults"] = _lp_defaults

# ── Transport-layer imports (local to this package) ──────────────────────────
from .config import logger, truncate_for_log, log_session_start, log_session_end
from .compression import lznt1_compress, lznt1_decompress, crc32_str
from . import minimodem
from .chunking import (
    chunk_message,
    extract_json_frame,
    handle_received_chunk,
    check_chunk_timeouts,
    send_chunks,
    handle_retransmission_request,
)
from .audio import list_devices

# ── Pipeline re-exports (from submodule) ─────────────────────────────────────
from llm_pipeline.pipeline import ReportPipeline, TestPipeline, LLMPipeline
from llm_pipeline.templates.schema import (
    FieldDefinition,
    GroupPartial,
    FieldGroup,
    TemplateSchema,
    StudyTypeClassification,
    create_findings_model,
    validate_body_placeholders,
    NOT_DOCUMENTED,
    PLACEHOLDER_PATTERN,
)
from llm_pipeline.templates.exceptions import (
    TemplateLoadError,
    TemplateValidationError,
    TemplateNotFoundError,
)
from llm_pipeline.templates.registry import TemplateRegistry

__all__ = [
    # config / logging
    "logger",
    "truncate_for_log",
    "log_session_start",
    "log_session_end",
    # compression
    "lznt1_compress",
    "lznt1_decompress",
    "crc32_str",
    # transport
    "minimodem",
    "chunk_message",
    "extract_json_frame",
    "handle_received_chunk",
    "check_chunk_timeouts",
    "send_chunks",
    "handle_retransmission_request",
    "list_devices",
    # pipeline
    "ReportPipeline",
    "TestPipeline",
    "LLMPipeline",
    # template schema
    "FieldDefinition",
    "GroupPartial",
    "FieldGroup",
    "TemplateSchema",
    "StudyTypeClassification",
    "create_findings_model",
    "validate_body_placeholders",
    "NOT_DOCUMENTED",
    "PLACEHOLDER_PATTERN",
    # template exceptions
    "TemplateLoadError",
    "TemplateValidationError",
    "TemplateNotFoundError",
    # template registry
    "TemplateRegistry",
]
