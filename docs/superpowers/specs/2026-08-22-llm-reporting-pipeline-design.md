# LLM reporting pipeline design

- Date: 2026-08-22
- Status: Approved for implementation planning
- ADR: [ADR-001](../../architecture/decisions/ADR-001-reporting-pipeline.md)
- Glossary: [Reporting glossary](../../architecture/reporting-glossary.md)

## Goal

Build one Python pipeline with two in-process adapters: minimodem and a synchronous FastAPI POC. Preserve clinical meaning and the deterministic template system. Exclude authentication, multiple users, databases, history, jobs, streaming, and editing.

```text
minimodem -> adapter --+
                       +-> ReportingService -> templates, model stages, renderer
HTTP ------> adapter --+
```

The service owns workflow order. Adapters only map contracts. Consolidate code under `python-backend/llm_reporting/`. Keep `python-backend/rpt_templates/` canonical. Remove duplicates only after parity tests pass.

## Contracts

`ReportRequest` contains `draft`, optional `study_type`, `interpolate_normal=false`, and optional `request_id`. Reject empty drafts. Generate missing IDs. Validate supplied study types. Classify only when absent.

`ReportResult` contains request ID, status, study type, clinical history, technique, comparison, rendered findings, impression, clarifications, final report, and operational metadata. Metadata can include model, reasoning effort, durations, tokens, retries, classification confidence, interpolation state, impression provenance, and non-clinical warnings. Do not return source evidence or model reasoning.

## Workflow

1. Validate the request.
2. Resolve a supplied study type. Otherwise, classify against the closed alias set. Do not guess when classification is unsafe. If no template is safe to select, return a clarification-only result. Its study type and report body are absent. Clarification results include a draft report only after the pipeline selects a template.
3. Extract clinical history, technique and protocol, comparison, findings, supplied impression, contradictions, and internal evidence into a template-derived schema.
4. Reject unknown keys. Map missing findings to `None`. Retry invalid model output once, then stop.
5. Render with Python. With interpolation off, emit `__NOT_DOCUMENTED__`. With it on, use template-authored normal text. Preserve order and groups. Exclude author guidance and comments.
6. Preserve a supplied impression. Correct spelling, punctuation, agreement, malformed laterality grammar, and redundancy. Do not change laterality, diagnosis, measurement, negation, uncertainty, or priority. Generate an impression only when absent.
7. Add clarifications for ambiguity, contradiction, or missing information that blocks safe interpretation. An undocumented field alone does not require one. Keep unresolved text unchanged.

Clarifications follow the impression:

```text
CLARIFICATIONS:
1. <question>
```

## Language and model

Apply the installed STE100 skill's full structural process in STE-flavored mode. Use direct sentences and consistent terms. Permit radiology terms and accepted clinical fragments. Preserve all qualifiers. Do not run a second free-form rewrite. Deterministic style checks can warn but cannot alter clinical content.

Use Pydantic AI core v2 with separate typed configurations for classification, extraction, and impression. Give them no tools, memory, delegation, or planning capabilities.

```text
REPORT_MODEL=openai:gpt-5.6-luna
REPORT_REASONING_EFFORT=low
REPORT_MAX_RETRIES=1
```

Provider changes must not alter the service contract.

## Entry points

Retain minimodem `id`, `fn`, `ct`, and status fields. `fn="report"` calls the service. Response `ct` contains the final report, including clarifications.

FastAPI exposes `POST /v1/reports`, `GET /v1/study-types`, and `GET /health`. Return `200` for complete or clarification results, `422` for caller errors, `503` for provider failures, and `500` for unexpected failures. Health checks do not call the provider.

## Logging

Application logs contain operational metadata but no clinical text. An optional audit log contains the draft, extraction, evidence, final report, and model metadata. Disable it by default. Require `REPORT_AUDIT_LOG_ENABLED=true`.

## Verification

Deterministic tests cover templates, aliases, unknown studies, `__NOT_DOCUMENTED__`, interpolation, order, groups, technique defaults, clarification placement, adapter parity, HTTP mapping, retries, failures, and safe logs.

A de-identified evaluation set covers classification, ambiguity, fabrication, omission, negation, laterality, measurements, impression fidelity, contradictions, clarifications, and concision. Score clinical fidelity separately from style. Ordinary tests need no API key.

## Implementation order

1. Add shared contracts, errors, and configuration.
2. Move template modules and prove parity.
3. Remove duplicates.
4. Add typed model stages and the shared service.
5. Connect minimodem without changing its wire protocol.
6. Add FastAPI and optional audit logging.
7. Add evaluations and run full verification.

## Acceptance criteria

- Both adapters call one in-process service.
- Supplied study types skip classification. Missing types use closed-set classification.
- The model never fills undocumented findings with normal text.
- Interpolation is explicit and uses template text only.
- Missing fields render as `__NOT_DOCUMENTED__` when interpolation is off.
- Supplied impression meaning and laterality remain unchanged.
- Clarifications follow the impression.
- The API excludes evidence and reasoning. Normal logs exclude clinical text.
- The configurable default is `gpt-5.6-luna` with low reasoning effort.
- Deterministic tests run without an API key.
