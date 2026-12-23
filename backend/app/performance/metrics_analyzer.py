"""Turn RawResults into metrics, threshold verdicts, findings and recommendations.

Everything here is computed from real k6 samples; nothing is estimated or invented.
"""
from __future__ import annotations

import math
from statistics import fmean
from typing import Any, Sequence

from app.performance.result_parser import RawResults


def percentile(values: Sequence[float], p: float) -> float:
    """Linear-interpolation percentile (same method as k6/numpy). p in [0,100]."""
    if not values:
        return 0.0
    s = sorted(values)
    if len(s) == 1:
        return float(s[0])
    k = (len(s) - 1) * (p / 100.0)
    lo, hi = math.floor(k), math.ceil(k)
    if lo == hi:
        return float(s[int(k)])
    return float(s[lo] + (s[hi] - s[lo]) * (k - lo))


def latency_stats(values: Sequence[float]) -> dict[str, float | None]:
    if not values:
        return {k: None for k in ("avg_ms", "min_ms", "max_ms", "median_ms", "p90_ms", "p95_ms", "p99_ms")}
    s = sorted(values)
    return {
        "avg_ms": round(fmean(s), 2), "min_ms": round(s[0], 2), "max_ms": round(s[-1], 2),
        "median_ms": round(percentile(s, 50), 2), "p90_ms": round(percentile(s, 90), 2),
        "p95_ms": round(percentile(s, 95), 2), "p99_ms": round(percentile(s, 99), 2),
    }


_GAMMA = 1.01  # 1% relative error buckets


def build_histogram(values: Sequence[float]) -> dict[str, int]:
    """Log-scale histogram (<=1% error) so percentiles can be merged across runs."""
    h: dict[str, int] = {}
    for v in values:
        k = str(int(math.log(max(v, 0.0) + 1) / math.log(_GAMMA)))
        h[k] = h.get(k, 0) + 1
    return h


def merge_histograms(hists: Sequence[dict[str, int]]) -> dict[int, int]:
    out: dict[int, int] = {}
    for h in hists:
        for k, n in h.items():
            out[int(k)] = out.get(int(k), 0) + n
    return out


def histogram_percentile(h: dict[int, int], p: float) -> float | None:
    total = sum(h.values())
    if not total:
        return None
    target, seen = total * p / 100.0, 0
    for k in sorted(h):
        seen += h[k]
        if seen >= target:
            return round(_GAMMA ** (k + 0.5) - 1, 2)  # bucket midpoint
    return None


def evaluate_thresholds(summary: dict[str, Any], thresholds: dict[str, Any]) -> list[dict[str, Any]]:
    """Compare observed metrics with the configured thresholds -> pass/fail rows."""
    rows: list[dict[str, Any]] = []

    def add(label, key, observed, limit, op, unit):
        if limit is None:
            return
        if observed is None:
            passed = False
        else:
            passed = observed < limit if op == "<" else observed >= limit
        rows.append({"name": label, "key": key, "observed": observed, "limit": limit,
                     "operator": op, "unit": unit, "passed": passed,
                     "note": "no data collected" if observed is None else ""})

    add("P95 latency", "p95_ms", summary.get("p95_ms"), thresholds.get("p95_ms"), "<", "ms")
    add("P99 latency", "p99_ms", summary.get("p99_ms"), thresholds.get("p99_ms"), "<", "ms")
    add("Average latency", "avg_ms", summary.get("avg_ms"), thresholds.get("avg_ms"), "<", "ms")
    add("Error rate", "error_pct", summary.get("error_pct"), thresholds.get("error_rate_pct"), "<", "%")
    add("Check pass rate", "checks_pass_pct", summary.get("checks_pass_pct"),
        thresholds.get("min_check_pass_pct"), ">=", "%")
    return rows


def _timeseries(raw: RawResults, lat: list[tuple[float, float]], t0: float, span: float) -> list[dict]:
    size = max(1, math.ceil(span / 60))
    buckets: dict[int, dict] = {}

    def b(ts):
        return buckets.setdefault(int((ts - t0) // size), {"lat": [], "req": 0, "err": 0, "vus": 0})

    for ts, v in lat:
        b(ts)["lat"].append(v)
    for ts in raw.req_times:
        b(ts)["req"] += 1
    for ts in raw.failed_times:
        b(ts)["err"] += 1
    for ts, v in raw.vus:
        x = b(ts)
        x["vus"] = max(x["vus"], v)
    out = []
    for idx in sorted(buckets):
        x = buckets[idx]
        n = len(x["lat"])
        out.append({
            "t": idx * size, "vus": int(x["vus"]), "requests": max(x["req"], n),
            "rps": round(max(x["req"], n) / size, 2),
            "avg_ms": round(fmean(x["lat"]), 2) if n else None,
            "p95_ms": round(percentile(x["lat"], 95), 2) if n else None,
            "errors": x["err"],
            "error_pct": round(100 * x["err"] / max(x["req"], n, 1), 2),
        })
    return out


def _endpoint_stats(raw: RawResults) -> list[dict]:
    rows = []
    for name, ep in raw.endpoints.items():
        reqs = ep.requests or len(ep.durations)
        if not reqs:
            continue
        st = latency_stats(ep.durations)
        rows.append({
            "name": name, "method": ep.method, "requests": reqs,
            "avg_ms": st["avg_ms"] or 0.0, "p95_ms": st["p95_ms"] or 0.0, "p99_ms": st["p99_ms"] or 0.0,
            "max_ms": st["max_ms"] or 0.0, "error_pct": round(100 * ep.failed / reqs, 2),
            "status_counts": dict(ep.statuses),
        })
    return sorted(rows, key=lambda r: r["p95_ms"], reverse=True)


def analyze(raw: RawResults, thresholds: dict[str, Any], *, profile: str = "load") -> dict[str, Any]:
    """Build the complete analysis document stored with a test run."""
    if raw.is_websocket:
        lat = raw.ws_rtt or raw.ws_connecting
        latency_source = "ws_msg_rtt" if raw.ws_rtt else "ws_connecting"
        total_requests = raw.ws_sessions or len(raw.ws_connecting)
        hs = raw.checks.get("ws handshake status is 101", [0, 0])
        failed = hs[1]
    else:
        lat = raw.durations
        latency_source = "http_req_duration"
        total_requests = raw.requests or len(raw.durations)
        failed = raw.failed
    values = [v for _, v in lat]
    span = max((raw.last_ts or 0) - (raw.first_ts or 0), 1.0)
    t0 = raw.first_ts or 0.0
    stats = latency_stats(values)

    c_pass = sum(v[0] for v in raw.checks.values())
    c_fail = sum(v[1] for v in raw.checks.values())
    status = raw.status_codes
    s4 = sum(n for c, n in status.items() if c.startswith("4"))
    s5 = sum(n for c, n in status.items() if c.startswith("5"))
    s0 = status.get("0", 0)
    summary = {
        **stats,
        "latency_source": latency_source,
        "total_requests": total_requests,
        "total_iterations": raw.iterations,
        "duration_s": round(span, 1),
        "rps": round(total_requests / span, 2) if total_requests else 0.0,
        "failed_requests": failed,
        "error_pct": round(100 * failed / total_requests, 3) if total_requests else None,
        "checks_pass_pct": round(100 * c_pass / (c_pass + c_fail), 2) if (c_pass + c_fail) else None,
        "http_4xx": s4, "http_5xx": s5, "transport_errors": s0,
        "data_sent_bytes": int(raw.data_sent), "data_received_bytes": int(raw.data_received),
        "peak_vus": int(max((v for _, v in raw.vus), default=0)),
        "avg_iteration_ms": round(fmean(raw.iteration_durations), 2) if raw.iteration_durations else None,
    }
    if not values:
        summary["error_pct"] = None
    ts = _timeseries(raw, lat, t0, span)
    endpoints = _endpoint_stats(raw)
    th_rows = evaluate_thresholds(summary, thresholds)
    analysis: dict[str, Any] = {
        "summary": summary,
        "status_codes": dict(status),
        "endpoints": endpoints,
        "timeseries": ts,
        "checks": [{"name": n, "passes": p, "fails": f,
                    "pass_pct": round(100 * p / (p + f), 2) if (p + f) else 0.0}
                   for n, (p, f) in sorted(raw.checks.items())],
        "thresholds": th_rows,
        "thresholds_passed": bool(th_rows) and all(r["passed"] for r in th_rows),
        "latency_histogram": build_histogram(values),
    }
    if raw.is_websocket:
        analysis["websocket"] = {
            "sessions": raw.ws_sessions, "messages_sent": raw.ws_msgs_sent,
            "messages_received": raw.ws_msgs_received,
            "connect_ms": latency_stats([v for _, v in raw.ws_connecting]),
            "message_rtt_ms": latency_stats([v for _, v in raw.ws_rtt]),
        }
    if raw.web_vitals:
        analysis["web_vitals"] = {k: latency_stats(v) for k, v in raw.web_vitals.items()}
    analysis["findings"] = build_findings(analysis, thresholds, profile)
    analysis["recommendations"] = build_recommendations(analysis, thresholds)
    return analysis


def build_findings(a: dict, thresholds: dict, profile: str) -> list[dict]:
    f: list[dict] = []
    s = a["summary"]
    if not s["total_requests"]:
        return [{"severity": "high", "type": "no_data", "title": "No requests were recorded",
                 "detail": "k6 produced no request samples. Check the target URL, network access and the run log.",
                 "evidence": {"total_requests": 0}}]
    for t in a["thresholds"]:
        if not t["passed"]:
            f.append({"severity": "high", "type": "threshold_failed",
                      "title": f"Threshold failed: {t['name']}",
                      "detail": (f"{t['name']} was {t['observed']}{t['unit']} but the threshold requires "
                                 f"{t['operator']} {t['limit']}{t['unit']}." if t["observed"] is not None
                                 else f"{t['name']} could not be evaluated: no data."),
                      "evidence": {t["key"]: t["observed"], "limit": t["limit"]}})
    if s["http_5xx"]:
        f.append({"severity": "high", "type": "http_5xx", "title": f"{s['http_5xx']} HTTP 5xx server errors",
                  "detail": "The server returned 5xx responses during the test.",
                  "evidence": {"http_5xx": s["http_5xx"], "total_requests": s["total_requests"],
                               "by_endpoint": {e["name"]: sum(n for c, n in e["status_counts"].items() if c.startswith("5"))
                                               for e in a["endpoints"] if any(c.startswith("5") for c in e["status_counts"])}}})
    if s["http_4xx"]:
        codes = {c: n for c, n in a["status_codes"].items() if c.startswith("4")}
        f.append({"severity": "medium", "type": "http_4xx", "title": f"{s['http_4xx']} HTTP 4xx client errors",
                  "detail": "4xx responses usually indicate bad test configuration (auth, path, payload) or rate limiting (429).",
                  "evidence": {"status_codes": codes}})
    if s["transport_errors"]:
        f.append({"severity": "high", "type": "transport_errors",
                  "title": f"{s['transport_errors']} requests failed without an HTTP response",
                  "detail": "Timeouts, connection resets, DNS or TLS failures (status 0).",
                  "evidence": {"transport_errors": s["transport_errors"]}})
    p95 = thresholds.get("p95_ms") or 0
    slow = [e for e in a["endpoints"] if p95 and e["p95_ms"] > p95]
    if slow and len(a["endpoints"]) > 1:
        f.append({"severity": "medium", "type": "slow_endpoints",
                  "title": f"{len(slow)} slow endpoint(s) above the P95 threshold",
                  "detail": ", ".join(f"{e['name']} (P95 {e['p95_ms']} ms)" for e in slow[:5]),
                  "evidence": {e["name"]: e["p95_ms"] for e in slow[:10]}})
    if s["max_ms"] and s["p95_ms"] and s["max_ms"] > max(3 * s["p95_ms"], 1000):
        f.append({"severity": "low", "type": "latency_spikes", "title": "High response-time outliers",
                  "detail": f"Slowest request took {s['max_ms']} ms vs P95 of {s['p95_ms']} ms.",
                  "evidence": {"max_ms": s["max_ms"], "p95_ms": s["p95_ms"], "p99_ms": s["p99_ms"]}})
    ts = [t for t in a["timeseries"] if t["avg_ms"] is not None and t["requests"] >= 3]
    if len(ts) >= 8:
        q = max(len(ts) // 4, 2)
        head, tail = fmean(t["avg_ms"] for t in ts[:q]), fmean(t["avg_ms"] for t in ts[-q:])
        if tail >= 1.5 * head and tail - head >= 50:
            ramping = profile in ("stress", "spike")
            f.append({"severity": "medium", "type": "degradation",
                      "title": "Response time increased over the test",
                      "detail": (f"Average latency rose from {head:.0f} ms (first quarter) to {tail:.0f} ms (last quarter)."
                                 + (" Because this profile changes the load, part of this is expected."
                                    if ramping else " Load was steady, so this suggests degradation under sustained traffic.")),
                      "evidence": {"first_quarter_avg_ms": round(head, 1), "last_quarter_avg_ms": round(tail, 1)}})
        e_head, e_tail = fmean(t["error_pct"] for t in ts[:q]), fmean(t["error_pct"] for t in ts[-q:])
        if e_tail >= e_head + 2:
            f.append({"severity": "medium", "type": "error_growth", "title": "Error rate grew during the test",
                      "detail": f"Error rate moved from {e_head:.1f}% to {e_tail:.1f}%.",
                      "evidence": {"first_quarter_error_pct": round(e_head, 2), "last_quarter_error_pct": round(e_tail, 2)}})
    if profile == "stress" and p95:
        for t in a["timeseries"]:
            if (t["p95_ms"] or 0) > p95 and t["requests"] >= 3:
                f.append({"severity": "medium", "type": "breaking_point", "title": "P95 first crossed the threshold at ~%d VUs" % t["vus"],
                          "detail": f"At t={t['t']}s with {t['vus']} VUs the bucket P95 was {t['p95_ms']} ms.",
                          "evidence": {"t_s": t["t"], "vus": t["vus"], "bucket_p95_ms": t["p95_ms"]}})
                break
    order = {"high": 0, "medium": 1, "low": 2}
    return sorted(f, key=lambda x: order[x["severity"]])


def build_recommendations(a: dict, thresholds: dict) -> list[dict]:
    """Rule-based recommendations; each cites the evidence that triggered it."""
    recs: list[dict] = []
    types = {x["type"]: x for x in a["findings"]}
    if "http_5xx" in types:
        recs.append({"title": "Investigate server-side errors", "evidence": types["http_5xx"]["evidence"],
                     "detail": "Check application and infrastructure logs for the time window of the test; 5xx under load commonly come from exhausted worker/DB pools, timeouts or unhandled exceptions."})
    if "transport_errors" in types:
        recs.append({"title": "Review timeouts, connection limits and TLS/DNS", "evidence": types["transport_errors"]["evidence"],
                     "detail": "Requests with no response point to saturation (connection limits, load balancer, rate limiting) or a too-small timeout setting."})
    if "http_4xx" in types:
        recs.append({"title": "Verify test inputs and rate limits", "evidence": types["http_4xx"]["evidence"],
                     "detail": "401/403 -> check authentication; 404 -> check paths; 429 -> the target throttles this traffic level."})
    if "slow_endpoints" in types:
        recs.append({"title": "Profile the slowest endpoints", "evidence": types["slow_endpoints"]["evidence"],
                     "detail": "Start with the endpoints with the highest P95: look at database queries, N+1 patterns, caching and payload size."})
    if "degradation" in types:
        recs.append({"title": "Look for resource leaks or saturation over time", "evidence": types["degradation"]["evidence"],
                     "detail": "Monitor memory, connection pool usage and GC on the target while re-running a soak test."})
    if "breaking_point" in types:
        recs.append({"title": "Plan capacity around the observed breaking point", "evidence": types["breaking_point"]["evidence"],
                     "detail": "Scale or tune before this concurrency, and add autoscaling or load shedding."})
    if "latency_spikes" in types and "slow_endpoints" not in types:
        recs.append({"title": "Investigate intermittent latency spikes", "evidence": types["latency_spikes"]["evidence"],
                     "detail": "Outliers can come from cold caches, GC pauses, or noisy neighbours; correlate timestamps with server metrics."})
    if not a["findings"]:
        recs.append({"title": "No issues detected", "evidence": {"thresholds_passed": True},
                     "detail": "All thresholds passed. Re-test at higher load (stress/spike) to find the headroom."})
    return recs
