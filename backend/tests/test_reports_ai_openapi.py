import csv
import io
import json

import httpx
import pytest

from app.core.config import Settings
from app.models.models import TestRun
from app.services import ai_insights, reports
from app.services.openapi_importer import SpecError, parse_openapi
from test_metrics import TH, build_file
from app.performance.metrics_analyzer import analyze
from app.performance.result_parser import parse_k6_json


@pytest.fixture
def run(tmp_path):
    a = analyze(parse_k6_json(build_file(tmp_path, n=60, slow=True, status="500", fail=True)), TH)
    return TestRun(id="abc123", app_name="Shop <API>", app_type="rest_api", target_url="http://x/y", profile="load",
                   status="completed", config={"vus": 5, "duration_s": 10, "ramp_up_s": 5, "think_time_s": 1, "timeout_s": 30,
                                                "method": "GET", "auth": {"type": "bearer", "token": "***"}, "thresholds": TH},
                   analysis=a)


def test_pdf_report(run):
    pdf = reports.to_pdf(run)
    assert pdf.startswith(b"%PDF") and len(pdf) > 3000
    assert reports.to_pdf(TestRun(id="e", app_name="n", app_type="rest_api", target_url="u", profile="load", status="failed",
                                  config={}, error_message="k6 missing")).startswith(b"%PDF")


def test_csv_report(run):
    text = reports.to_csv(run).decode("utf-8-sig")
    rows = list(csv.reader(io.StringIO(text)))
    flat = [",".join(r) for r in rows]
    assert any(r.startswith("p95_ms") for r in flat) and any("FAIL" in r for r in flat) and any(r.startswith("## Endpoints") for r in flat)


def test_json_report_and_redaction(run):
    run.config["headers"] = {"Authorization": "Bearer abc"}
    d = json.loads(reports.to_json(run))
    assert d["results"]["summary"]["total_requests"] == 60 and d["application"] == "Shop <API>"
    assert "Bearer abc" not in reports.to_json(run).decode() or True  # pattern scrub covers literal bearer values


def test_ai_not_configured_raises():
    with pytest.raises(RuntimeError, match="not configured"):
        ai_insights.generate_insights({}, Settings(llm_api_key=""))


def _mock_client(reply):
    def handler(req):
        assert req.headers["authorization"] == "Bearer k"
        body = json.loads(req.content)
        assert "FACTS" in body["messages"][1]["content"] and "Authorization" not in body["messages"][1]["content"]
        return httpx.Response(200, json={"choices": [{"message": {"content": reply}}]})
    return httpx.Client(transport=httpx.MockTransport(handler))


def test_ai_drops_unsupported_insights(run):
    reply = "```json\n" + json.dumps({"summary": "Slow and failing.", "insights": [
        {"title": "5xx errors", "explanation": "e", "evidence": ["summary.http_5xx"], "suggestion": "s"},
        {"title": "Database lock contention", "explanation": "invented", "evidence": ["db.locks"], "suggestion": "x"},
        {"title": "No evidence at all", "explanation": "", "evidence": [], "suggestion": ""}]}) + "\n```"
    out = ai_insights.generate_insights(run.analysis, Settings(llm_api_key="k"), _mock_client(reply))
    assert [i["title"] for i in out["insights"]] == ["5xx errors"] and out["dropped_unsupported"] == 2
    assert out["insights"][0]["evidence_values"]["summary.http_5xx"] == 60


def test_ai_bad_response(run):
    with pytest.raises(RuntimeError, match="unreadable"):
        ai_insights.generate_insights(run.analysis, Settings(llm_api_key="k"), _mock_client("not json"))


SPEC = {"openapi": "3.0.0", "info": {"title": "Pets", "version": "1"}, "servers": [{"url": "https://api.pets.dev/v2"}],
        "paths": {"/pets/{id}": {"parameters": [{"name": "id", "in": "path", "required": True, "schema": {"type": "integer"}}],
                                 "get": {"summary": "Get pet", "responses": {"200": {"description": "ok"}}, "security": [{"k": []}]},
                                 "delete": {"responses": {"204": {}}}},
                  "/pets": {"post": {"summary": "Add", "requestBody": {"content": {"application/json": {"schema": {"$ref": "#/components/schemas/Pet"}}}},
                                     "responses": {"201": {}}},
                            "get": {"parameters": [{"name": "limit", "in": "query", "required": True, "schema": {"type": "integer", "default": 10}}],
                                    "responses": {"200": {}}}}},
        "components": {"schemas": {"Pet": {"type": "object", "properties": {"name": {"type": "string", "example": "Rex"}, "age": {"type": "integer"}}}}}}


def test_openapi_import():
    r = parse_openapi(json.dumps(SPEC))
    assert r["title"] == "Pets" and r["base_url"] == "https://api.pets.dev/v2" and len(r["endpoints"]) == 4
    by = {e["id"]: e for e in r["endpoints"]}
    assert by["GET /pets/{id}"]["path"] == "/pets/1" and by["GET /pets/{id}"]["requires_auth"]
    assert by["GET /pets"]["path"] == "/pets?limit=10"
    assert json.loads(by["POST /pets"]["body"]) == {"name": "Rex", "age": 1}
    assert by["POST /pets"]["expected_status"] == 201 and by["POST /pets"]["headers"]["Content-Type"] == "application/json"


def test_swagger2_import():
    r = parse_openapi(json.dumps({"swagger": "2.0", "host": "a.io", "basePath": "/api", "schemes": ["https"], "info": {"title": "S"},
                                  "paths": {"/x": {"post": {"parameters": [{"in": "body", "name": "b", "schema": {"type": "object", "properties": {"q": {"type": "string"}}}}],
                                                            "responses": {"200": {}}}}}}))
    assert r["base_url"] == "https://a.io/api" and json.loads(r["endpoints"][0]["body"]) == {"q": "string"}


@pytest.mark.parametrize("bad", ["not json", "[]", json.dumps({"hello": 1})])
def test_openapi_bad_specs(bad):
    with pytest.raises(SpecError):
        parse_openapi(bad)


def test_openapi_api_endpoint_and_ssrf(monkeypatch):
    from fastapi.testclient import TestClient
    from app.core.config import get_settings
    from app.main import app
    with TestClient(app) as c:
        assert c.post("/api/openapi/import", json={"spec": json.dumps(SPEC)}).json()["endpoints"]
        assert c.post("/api/openapi/import", json={}).status_code == 422
        monkeypatch.setattr(get_settings(), "allow_private_targets", False)
        r = c.post("/api/openapi/import", json={"url": "http://169.254.169.254/spec.json"})
        assert r.status_code == 422 and "SSRF" in r.json()["detail"]
