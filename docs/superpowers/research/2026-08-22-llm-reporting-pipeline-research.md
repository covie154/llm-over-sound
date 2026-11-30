# LLM reporting pipeline research

## Recommendation

Add a thin `llm_reporting` application package around the proven template engine. Keep orchestration explicit. Inject model stages behind a protocol so deterministic tests require no provider.

Use Pydantic AI v2 typed `Agent` instances for classification, extraction, and impression. It validates structured outputs, supports retries and usage metadata, and supplies deterministic test models. Use the OpenAI Responses provider with `gpt-5.6-luna` and low reasoning effort.

Keep the service asynchronous. FastAPI awaits it. A synchronous minimodem adapter bridges into it.

## Existing system

- The registry, dynamic findings schema, renderer, composition, and snapshots already work.
- `None` maps to `__NOT_DOCUMENTED__` when normal interpolation is off.
- `rest_normal=True` enables deterministic normal interpolation.
- The old impression callback logs clinical content. The new service must not use that logging path.
- `lib` aliases a nested reporting Git submodule. That submodule is dirty. Do not remove it during this implementation.

## Implementation guidance

- Keep agents reusable, typed, and tool-free. Allow one output retry.
- Inject a `ModelStages` protocol into `ReportingService`.
- Validate extracted keys against the selected template.
- Keep evidence internal and send it only to an optional audit sink.
- Use FastAPI response models and dependency injection.
- Return a clarification-only result if classification cannot select a template.

## Risks

- Prevent clinical mutation with prompt rules and adversarial tests.
- Prevent fabrication with closed keys, missing-value sentinels, and deterministic interpolation.
- Keep normal logs free of clinical text. Disable audit logging by default.
- Defer package consolidation until the dirty submodule is reconciled.

## Primary sources

- https://pydantic.dev/docs/ai/core-concepts/agent/
- https://pydantic.dev/docs/ai/core-concepts/output/
- https://pydantic.dev/docs/ai/models/openai/
- https://pydantic.dev/docs/ai/guides/testing/
- https://fastapi.tiangolo.com/tutorial/response-model/
- https://fastapi.tiangolo.com/tutorial/testing/
