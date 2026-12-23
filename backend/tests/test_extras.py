import json

import pytest
import yaml
from fastapi.testclient import TestClient

from app.core.config import get_settings
from app.performance.metrics_analyzer import build_histogram, histogram_percentile, merge_histograms, percentile
from app.performance.result_parser import LiveTail
from app.services.openapi_importer import SpecError, parse_openapi
from test_metrics import build_file
from test_reports_ai_openapi import SPEC


def test_yaml_openapi_import():
    r = parse_openapi(yaml.safe_dump(SPEC))
    assert len(r["endpoints"]) == 4 and r["title"] == "Pets"
    with pytest.raises(SpecError):
        parse_openapi("key: [unclosed")
    with pytest.raises(SpecError):  # yaml that is not a spec
        parse_openapi("just: a mapping")


def test_yaml_cannot_construct_objects():
    with pytest.raises(SpecError):
        parse_openapi("!!python/object/apply:os.system ['echo hi']")


def test_merged_histogram_percentiles_close_to_exact():
    a = [float(x) for x in range(1, 1001)]
    b = [float(x) for x in range(500, 3500)]
    merged = merge_histograms([build_histogram(a), build_histogram(b)])
    for p in (50, 95, 99):
        exact = percentile(a + b, p)
        assert histogram_percentile(merged, p) == pytest.approx(exact, rel=0.02)
    assert histogram_percentile({}, 95) is None


def test_live_tail_is_incremental_and_ignores_partial_lines(tmp_path):
    full = build_file(tmp_path, n=40).read_text().splitlines()[:-1]  # drop truncated line
    path = tmp_path / "live.json"
    tail = LiveTail(path)
    assert tail.poll() is None  # file not there yet
    path.write_text("\n".join(full[:100]) + "\n" + full[100][:30])  # partial last line
    s1 = tail.poll()
    assert s1 and s1["requests"] > 0
    with open(path, "a") as fh:
        fh.write(full[100][30:] + "\n" + "\n".join(full[101:]) + "\n")
    s2 = tail.poll()
    assert s2["requests"] == 40 and s2["p95_ms"] and s2["p99_ms"] and s2["vus"] == 5 and s2["error_pct"] == 0


def test_access_token_enforced(monkeypatch):
    from app.main import create_app
    monkeypatch.setattr(get_settings(), "access_token", "tok-abc-123")
    with TestClient(create_app()) as c:
        assert c.get("/api/health").json()["auth_required"] is True
        assert c.get("/api/tests").status_code == 401
        assert c.get("/api/tests", headers={"X-LoadForge-Token": "wrong"}).status_code == 401
        assert c.get("/api/tests", headers={"X-LoadForge-Token": "tok-abc-123"}).status_code == 200
