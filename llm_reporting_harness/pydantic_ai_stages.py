import json
import logging

from pydantic import ConfigDict, create_model

from .config import ReportingSettings
from .errors import ModelProviderError
from .models import ClassificationResult, ExtractionResult, ImpressionResult

logger = logging.getLogger(__name__)


def build_extraction_model(template):
    finding_fields = {
        field.name: (str | None, None)
        for field in template.schema.fields
    }
    findings_model = create_model(
        f"{template.schema.study_name.replace(' ', '')}Findings",
        __config__=ConfigDict(extra="forbid"),
        **finding_fields,
    )
    return create_model(
        f"{template.schema.study_name.replace(' ', '')}Extraction",
        __base__=ExtractionResult,
        findings=(findings_model, ...),
    )


class PydanticAIStages:
    def __init__(self, settings: ReportingSettings | None = None):
        self.settings = settings or ReportingSettings.from_env()
        self.model_name = self.settings.model
        self.reasoning_effort = self.settings.reasoning_effort
        try:
            from pydantic_ai import Agent
            from pydantic_ai.models.openai import OpenAIChatModel
            from pydantic_ai.providers.openai import OpenAIProvider
        except ImportError as exc:
            raise RuntimeError("Install pydantic-ai>=2,<3 to use the LLM pipeline") from exc

        if not self.settings.api_key:
            raise RuntimeError("Set the GPT_KEY environment variable")

        provider = OpenAIProvider(api_key=self.settings.api_key)
        self._model = OpenAIChatModel(self.settings.model, provider=provider)
        model_settings = {"openai_reasoning_effort": self.reasoning_effort}
        retries = {"output": self.settings.max_retries}
        self._Agent = Agent
        self._model_settings = model_settings
        self._retries = retries
        self._classifier = Agent(
            self._model, output_type=ClassificationResult, retries=retries,
            model_settings=model_settings,
            instructions=(
                "Select only a supplied study-type alias. If unsafe, set study_type to null and add a concise clarification."
            ),
        )
        self._impression = Agent(
            self._model, output_type=ImpressionResult, retries=retries,
            model_settings=model_settings,
            instructions=(
                "Preserve a supplied impression. Correct spelling, punctuation, agreement, and malformed laterality grammar. "
                "Never change side, diagnosis, measurement, negation, uncertainty, or priority. "
                "If no impression is supplied, summarize only the validated findings. Use concise radiology language."
            ),
        )

    async def classify(self, draft, study_types):
        return await self._run(self._classifier, f"Allowed aliases: {json.dumps(study_types)}\n\nDraft:\n{draft}")

    async def extract(self, draft, template):
        fields = [field.name for field in template.schema.fields]
        prompt = f"Study: {template.schema.study_name}\nAllowed finding keys: {json.dumps(fields)}\n\nDraft:\n{draft}"
        extractor = self._Agent(
            self._model,
            output_type=build_extraction_model(template),
            retries=self._retries,
            model_settings=self._model_settings,
            instructions=(
                "Extract only facts stated in the draft. Use null for undocumented findings. "
                "Do not infer normality, laterality, diagnosis, comparison, or measurements. "
                "Use concise radiology language. Preserve negation and uncertainty."
            ),
        )
        output = await self._run(extractor, prompt)
        return ExtractionResult.model_validate(output.model_dump())

    async def impression(self, rendered_findings, supplied_impression):
        prompt = f"Validated findings:\n{rendered_findings}\n\nSupplied impression:\n{supplied_impression or '__ABSENT__'}"
        return await self._run(self._impression, prompt)

    @staticmethod
    async def _run(agent, prompt):
        try:
            result = await agent.run(prompt)
            return result.output
        except Exception as exc:
            logger.exception(
                "Model request failed: %s",
                type(exc).__name__,
            )
            raise ModelProviderError("Model stage failed") from exc

