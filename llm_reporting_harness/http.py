from fastapi import FastAPI, HTTPException

from .errors import ModelProviderError, ReportingError, UnknownStudyTypeError
from .models import ReportRequest, ReportResult
from fastapi.middleware.cors import CORSMiddleware


def create_app(service) -> FastAPI:
    app = FastAPI(title="LLM Reporting API", version="1.0.0")
    
    app.add_middleware(
        CORSMiddleware,
        allow_origins=["*"],
        allow_methods=["GET", "POST", "OPTIONS"],
        allow_headers=["Content-Type"],
    )

    @app.get("/health")
    async def health():
        return {"status": "ok", "templates": len(service.study_types())}

    @app.get("/v1/study-types")
    async def study_types():
        return service.study_types()

    @app.post("/v1/reports", response_model=ReportResult)
    async def reports(request: ReportRequest):
        try:
            return await service.report(request)
        except UnknownStudyTypeError as exc:
            raise HTTPException(422, str(exc)) from exc
        except ModelProviderError as exc:
            raise HTTPException(503, "Model provider unavailable") from exc
        except ReportingError as exc:
            raise HTTPException(500, "Report processing failed") from exc

    return app

