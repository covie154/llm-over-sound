import json
from pathlib import Path


class JsonlAuditSink:
    def __init__(self, settings):
        self.enabled = settings.audit_log_enabled
        self.path = Path(settings.audit_log_path)

    def write(self, request, extraction, result):
        if not self.enabled:
            return
        record = {
            "request_id": request.request_id,
            "draft": request.draft,
            "extraction": extraction.model_dump(exclude={"evidence"}),
            "evidence": extraction.evidence,
            "result": result.model_dump(),
        }
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.path.open("a", encoding="utf-8") as stream:
            stream.write(json.dumps(record, ensure_ascii=False) + "\n")

