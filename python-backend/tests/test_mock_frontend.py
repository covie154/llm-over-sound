from pathlib import Path


MOCK_FRONTEND = Path(__file__).parents[1] / "llm-reporting-pipeline" / "mock_frontend"


def test_mock_frontend_exposes_reporting_workflow():
    html = MOCK_FRONTEND.read_text(encoding="utf-8")

    assert '<form id="report-form">' in html
    assert 'id="draft"' in html
    assert 'id="study-type"' in html
    assert 'id="interpolate-normal"' in html
    assert 'id="api-url"' in html
    assert 'fetch(' in html
    assert '/v1/reports' in html
    assert 'result.final_report' in html
    assert 'navigator.clipboard.writeText' in html


def test_mock_frontend_has_accessible_status_and_output():
    html = MOCK_FRONTEND.read_text(encoding="utf-8")

    assert 'aria-live="polite"' in html
    assert 'aria-live="assertive"' in html
    assert 'id="report-output"' in html
    assert 'type="submit"' in html
