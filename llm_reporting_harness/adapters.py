import asyncio

from pydantic import ValidationError

from .errors import ReportingError
from .models import ReportRequest


class MinimodemReportAdapter:
    def __init__(self, service):
        self.service = service

    def process(self, message):
        msg_id = message.get("id", "") if isinstance(message, dict) else ""
        if not isinstance(message, dict) or message.get("fn") != "report":
            return {"id": msg_id, "st": "E", "ct": "Invalid report request"}
        try:
            result = asyncio.run(self.service.report(ReportRequest(draft=message.get("ct", ""), request_id=msg_id)))
            return {"id": msg_id, "st": "S", "ct": result.final_report}
        except (ValidationError, ReportingError) as exc:
            return {"id": msg_id, "st": "E", "ct": str(exc)}

