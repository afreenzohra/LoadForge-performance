import json

import pytest

from app.performance.metrics_analyzer import analyze, evaluate_thresholds, latency_stats, percentile
from app.performance.result_parser import parse_k6_json, parse_ts

TH = {"p95_ms": 500, "p99_ms": 800, "avg_ms": None, "error_rate_pct": 1.0, "min_check_pass_pct": 95.0}


def point(metric, value, t, **tags):
    return json.dumps({"type": "Point", "data": {"time": t, "value": value, "tags": tags}, "metric": metric}, separators=(",", ":"))


def build_file(tmp_path, n=100, slow=False, status="200", fail=False):
    lines = [json.dumps({"type": "Metric", "metric": "http_req_duration", "data": {"type": "trend"}})]
    for i in range(n):
        t = f"2025-01-01T10:00:{i % 60:02d}.123456789+00:00"
        dur = (1000.0 if slow else 100.0) + i
        lines += [point("http_req_duration", dur, t, name="GET /a", method="GET", status=status),
                  point("http_reqs", 1, t, name="GET /a", method="GET", status=status),
                  point("http_req_failed", 1 if fail else 0, t, name="GET /a", status=status),
                  point("checks", 0 if fail else 1, t, check="status is OK"),
                  point("vus", 5, t), point("iterations", 1, t), point("data_sent", 100, t),
                  point("http_req_blocked", 1, t)]  # ignored metric
    lines.append('{"type":"Point","metric":"http_reqs","data":{"time":"20')  # truncated last line (cancelled run)
    p = tmp_path / "out.json"
    p.write_text("\n".join(lines))
    return p


def test_percentile_matches_linear_interpolation():
    v = list(range(1, 101))
    assert percentile(v, 50) == 50.5 and percentile(v, 95) == pytest.approx(95.05) and percentile(v, 99) == pytest.approx(99.01)
    assert percentile([], 95) == 0 and percentile([7], 99) == 7 and percentile([1, 2], 100) == 2


def test_latency_stats():
    s = latency_stats([10, 20, 30, 40, 50])
    assert (s["min_ms"], s["max_ms"], s["avg_ms"], s["median_ms"]) == (10, 50, 30, 30)
    assert latency_stats([])["p95_ms"] is None


def test_parse_ts_nanoseconds():
    assert parse_ts("2025-01-01T10:00:00.123456789+00:00") == pytest.approx(parse_ts("2025-01-01T10:00:00.123456+00:00"))
    assert parse_ts("2025-01-01T10:00:00Z") > 0


def test_parser_reads_points_and_skips_garbage(tmp_path):
    raw = parse_k6_json(build_file(tmp_path, n=50))
    assert raw.requests == 50 and len(raw.durations) == 50 and raw.iterations == 50 and raw.data_sent == 5000
    assert raw.checks["status is OK"] == [50, 0]
    assert set(raw.endpoints) == {"GET /a"}


def test_analyze_passing_run(tmp_path):
    a = analyze(parse_k6_json(build_file(tmp_path, n=100)), TH)
    s = a["summary"]
    assert s["total_requests"] == 100 and s["min_ms"] == 100 and s["max_ms"] == 199
    assert s["p95_ms"] == pytest.approx(194.05) and s["error_pct"] == 0 and s["checks_pass_pct"] == 100
    assert a["thresholds_passed"] is True and a["findings"] == []
    assert a["endpoints"][0]["requests"] == 100 and a["timeseries"]


def test_analyze_failing_run_findings(tmp_path):
    a = analyze(parse_k6_json(build_file(tmp_path, n=100, slow=True, status="503", fail=True)), TH)
    assert a["thresholds_passed"] is False
    failed = {t["key"] for t in a["thresholds"] if not t["passed"]}
    assert {"p95_ms", "p99_ms", "error_pct", "checks_pass_pct"} <= failed
    types = {f["type"] for f in a["findings"]}
    assert {"threshold_failed", "http_5xx"} <= types
    assert a["summary"]["http_5xx"] == 100 and a["recommendations"]
    assert a["findings"][0]["severity"] == "high"


def test_4xx_classified(tmp_path):
    a = analyze(parse_k6_json(build_file(tmp_path, n=20, status="404", fail=True)), TH)
    assert a["summary"]["http_4xx"] == 20 and any(f["type"] == "http_4xx" for f in a["findings"])


def test_threshold_evaluation_boundaries():
    s = {"p95_ms": 500, "p99_ms": 100, "avg_ms": None, "error_pct": 0.5, "checks_pass_pct": 95.0}
    rows = {r["key"]: r for r in evaluate_thresholds(s, TH)}
    assert rows["p95_ms"]["passed"] is False  # strictly less than
    assert rows["p99_ms"]["passed"] and rows["error_pct"]["passed"] and rows["checks_pass_pct"]["passed"]
    assert "avg_ms" not in rows  # not configured
    none = evaluate_thresholds({"p95_ms": None, "p99_ms": None, "error_pct": None, "checks_pass_pct": None}, TH)
    assert all(not r["passed"] and r["note"] for r in none)


def test_empty_results_report_no_data(tmp_path):
    p = tmp_path / "e.json"
    p.write_text("")
    a = analyze(parse_k6_json(p), TH)
    assert a["thresholds_passed"] is False and a["findings"][0]["type"] == "no_data"


def test_degradation_detected_over_time():
    from app.performance.metrics_analyzer import build_findings
    ts = [{"t": i * 5, "vus": 10, "requests": 50, "rps": 10, "avg_ms": 100 + i * 40, "p95_ms": 150, "errors": 0, "error_pct": 0} for i in range(12)]
    a = {"summary": {"total_requests": 600, "http_5xx": 0, "http_4xx": 0, "transport_errors": 0, "max_ms": 500, "p95_ms": 400},
         "thresholds": [], "endpoints": [], "timeseries": ts, "status_codes": {}}
    assert any(f["type"] == "degradation" for f in build_findings(a, TH, "soak"))
