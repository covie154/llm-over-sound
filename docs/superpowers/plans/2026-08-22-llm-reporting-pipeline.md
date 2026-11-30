# LLM Reporting Pipeline Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Implement one reporting service with minimodem and FastAPI adapters.

**Architecture:** An async service owns the fixed workflow. An injected model-stage protocol isolates Pydantic AI. Thin adapters expose the service.

**Tech Stack:** Python 3.13, Pydantic 2, Pydantic AI 2, FastAPI, pytest.

**Spec:** `docs/superpowers/specs/2026-08-22-llm-reporting-pipeline-design.md`

## Global constraints

- Default to `openai:gpt-5.6-luna`, low reasoning, and one output retry.
- Never log clinical text in normal logs.
- Keep normal interpolation opt-in.
- Preserve the minimodem wire contract.
- Do not remove the dirty nested reporting submodule.

### Task 1: Contracts and configuration

- [x] Test request validation, result states, metadata, and defaults.
- [x] Add `models.py`, `errors.py`, and `config.py` under `python-backend/llm_reporting/`.
- [x] Run focused tests.

### Task 2: Typed model stages

- [x] Test the injected stage protocol with fakes.
- [x] Add classification, extraction, and impression results plus `ModelStages`.
- [x] Add a lazy Pydantic AI implementation with tool-free agents and one retry.
- [x] Run focused tests.

### Task 3: Reporting service

- [x] Test supplied and classified studies, interpolation, impression preservation, clarifications, and failures.
- [x] Implement the async fixed workflow with the existing registry and renderer.
- [x] Run focused tests.

### Task 4: Adapters and API

- [x] Test minimodem mapping and HTTP status mapping.
- [x] Add the synchronous minimodem bridge.
- [x] Add `/v1/reports`, `/v1/study-types`, and `/health` plus `api.py`.
- [x] Run focused tests.

### Task 5: Integration, audit, and verification

- [x] Update backend selection and bounded dependencies.
- [x] Add a disabled-by-default JSON-lines audit sink and tests.
- [x] Add de-identified evaluation fixtures.
- [x] Run the full suite and inspect the diff.

## Self-review

The tasks cover all approved behavior. Submodule consolidation is deferred to preserve its user-owned changes. The new layer uses its stable public imports.
