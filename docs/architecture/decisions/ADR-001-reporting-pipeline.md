# ADR-001: Shared Python reporting pipeline

- Status: Accepted
- Date: 2026-08-22

## Decision

Build one framework-independent Python service. Minimodem and FastAPI call it in process. The POC is synchronous and single-user.

Use a fixed workflow: validate, select or classify the study, retrieve its template, extract and validate content, render findings, process the impression, then append clarifications.

Use Pydantic AI core v2. Configure the provider and model. Start with `openai:gpt-5.6-luna` and low reasoning effort. Do not use the full Harness.

Normal interpolation is opt-in. The model never inserts normal text for missing fields. With interpolation off, render `__NOT_DOCUMENTED__`. With it on, use template-authored normal text only.

Preserve supplied impression meaning. Correct language and malformed laterality grammar. Never infer laterality. Preserve diagnosis, negation, uncertainty, measurements, and priority. Apply STE-flavored rules, but let clinical meaning override style.

Expose `POST /v1/reports`, `GET /v1/study-types`, and `GET /health`. The POC has no authentication, database, history, jobs, editing, or streaming.

Normal logs contain no clinical text. A separate audit log can contain clinical evidence. It is disabled by default.

## Consequences

Both transports share behavior. The core remains testable without an LLM or server. Later work can add security, persistence, tenant isolation, and queues.

## Rejected alternatives

- Minimodem calling HTTP adds an unnecessary dependency.
- The full Harness adds agent features that this workflow does not need.
- One dynamic agent call weakens validation and auditability.
