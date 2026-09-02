from fastapi.testclient import TestClient

from llm_reporting_harness.http import create_app
from tests.test_reporting_service import make_service


def test_http_surface(production_templates_dir):
    service, _ = make_service(production_templates_dir)
    with TestClient(create_app(service)) as client:
        health = client.get("/health")
        assert health.status_code == 200
        assert health.json()["status"] == "ok"

        studies = client.get("/v1/study-types")
        assert studies.status_code == 200
        assert any(item["study_name"] == "US Hepatobiliary" for item in studies.json())

        report = client.post("/v1/reports", json={"draft": "ultrasound liver", "study_type": "us hbs"})
        assert report.status_code == 200
        assert report.json()["status"] == "clarification_required"


def test_http_rejects_unknown_explicit_study(production_templates_dir):
    service, _ = make_service(production_templates_dir)
    with TestClient(create_app(service)) as client:
        response = client.post("/v1/reports", json={"draft": "text", "study_type": "unknown"})
    assert response.status_code == 422
