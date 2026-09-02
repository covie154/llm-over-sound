import os
from dataclasses import dataclass


@dataclass(frozen=True)
class ReportingSettings:
    model: str = "gpt-5.6-luna"
    api_key: str | None = None
    reasoning_effort: str = "low"
    max_retries: int = 1
    audit_log_enabled: bool = False
    audit_log_path: str = "report_audit.jsonl"

    @classmethod
    def from_env(cls):
        return cls(
            model=os.getenv("REPORT_MODEL", cls.model),
            api_key=os.getenv("GPT_KEY"),
            reasoning_effort=os.getenv("REPORT_REASONING_EFFORT", cls.reasoning_effort),
            max_retries=int(os.getenv("REPORT_MAX_RETRIES", "1")),
            audit_log_enabled=os.getenv("REPORT_AUDIT_LOG_ENABLED", "false").lower() == "true",
            audit_log_path=os.getenv("REPORT_AUDIT_LOG_PATH", cls.audit_log_path),
        )
