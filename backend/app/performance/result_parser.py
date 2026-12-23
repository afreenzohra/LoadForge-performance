"""Stream-parse the k6 ``--out json`` file (one JSON object per line) into raw samples.

Only the metrics LoadForge needs are decoded; everything else is skipped using a cheap
string check so multi-GB outputs stay manageable.
"""
from __future__ import annotations

import json
import math
import re
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

WANTED = {
    "http_req_duration", "http_reqs", "http_req_failed", "iterations", "iteration_duration", "vus",
    "checks", "data_sent", "data_received", "lf_unexpected_status",
    "ws_connecting", "ws_msg_rtt", "ws_sessions", "ws_msgs_sent", "ws_msgs_received",
    "browser_http_req_duration", "browser_http_req_failed",
    "browser_web_vital_lcp", "browser_web_vital_fcp", "browser_web_vital_ttfb",
    "browser_web_vital_cls", "browser_web_vital_inp", "browser_web_vital_fid",
}
_FRAC = re.compile(r"(\.\d{6})\d+")


def parse_ts(value: str) -> float:
    """RFC3339 (k6 emits nanoseconds) -> epoch seconds."""
    return datetime.fromisoformat(_FRAC.sub(r"\1", value.replace("Z", "+00:00"))).timestamp()


@dataclass
class EndpointRaw:
    method: str | None = None
    durations: list[float] = field(default_factory=list)
    requests: int = 0
    failed: int = 0
    statuses: Counter = field(default_factory=Counter)


@dataclass
class RawResults:
    durations: list[tuple[float, float]] = field(default_factory=list)  # (epoch, ms)
    endpoints: dict[str, EndpointRaw] = field(default_factory=lambda: defaultdict(EndpointRaw))
    status_codes: Counter = field(default_factory=Counter)
    req_times: list[float] = field(default_factory=list)
    failed_times: list[float] = field(default_factory=list)
    requests: int = 0
    failed: int = 0
    iterations: int = 0
    iteration_durations: list[float] = field(default_factory=list)
    vus: list[tuple[float, float]] = field(default_factory=list)
    checks: dict[str, list[int]] = field(default_factory=lambda: defaultdict(lambda: [0, 0]))
    data_sent: float = 0.0
    data_received: float = 0.0
    ws_connecting: list[tuple[float, float]] = field(default_factory=list)
    ws_rtt: list[tuple[float, float]] = field(default_factory=list)
    ws_sessions: int = 0
    ws_msgs_sent: int = 0
    ws_msgs_received: int = 0
    web_vitals: dict[str, list[float]] = field(default_factory=lambda: defaultdict(list))
    first_ts: float | None = None
    last_ts: float | None = None
    points: int = 0
    is_websocket: bool = False
    is_browser: bool = False


def _alias(metric: str) -> str:
    return {"browser_http_req_duration": "http_req_duration",
            "browser_http_req_failed": "http_req_failed"}.get(metric, metric)


def consume_line(r: RawResults, line: str) -> None:
    if '"type":"Point"' not in line:
        return
    i = line.rfind('"metric":"')
    if i < 0:
        return
    metric = line[i + 10: line.find('"', i + 10)]
    if metric not in WANTED:
        return
    try:
        obj = json.loads(line)
        data = obj["data"]
        ts = parse_ts(data["time"])
        val = float(data["value"])
    except (ValueError, KeyError, json.JSONDecodeError):
        return  # tolerate a truncated final line (cancelled run)
    tags = data.get("tags") or {}
    r.points += 1
    r.first_ts = ts if r.first_ts is None else min(r.first_ts, ts)
    r.last_ts = ts if r.last_ts is None else max(r.last_ts, ts)
    if metric.startswith("browser_"):
        r.is_browser = True
    _ingest(r, _alias(metric), metric, ts, val, tags)


def parse_k6_json(path: str | Path) -> RawResults:
    r = RawResults()
    with open(path, "r", encoding="utf-8", errors="replace") as fh:
        for line in fh:
            consume_line(r, line)
    return r


class LiveTail:
    """Incrementally reads the growing k6 output file to give live metrics during a run."""

    def __init__(self, path: str | Path):
        self.path, self.pos, self.raw = Path(path), 0, RawResults()
        self._hist: dict[int, int] = {}
        self._seen = 0
        self._sum = 0.0

    def poll(self) -> dict | None:
        if not self.path.exists():
            return None
        with open(self.path, "rb") as fh:
            fh.seek(self.pos)
            chunk = fh.read()
        end = chunk.rfind(b"\n")
        if end < 0:
            return self.snapshot()
        self.pos += end + 1
        for line in chunk[: end + 1].decode("utf-8", errors="replace").splitlines():
            consume_line(self.raw, line)
        return self.snapshot()

    def snapshot(self) -> dict | None:
        from app.performance.metrics_analyzer import histogram_percentile
        r = self.raw
        if not r.points:
            return None
        lat = r.ws_rtt or r.ws_connecting if r.is_websocket else r.durations
        for _, v in lat[self._seen:]:  # fold new samples into a running histogram (all samples, <=1% error)
            k = int(math.log(max(v, 0.0) + 1) / math.log(1.01))
            self._hist[k] = self._hist.get(k, 0) + 1
            self._sum += v
        self._seen = len(lat)
        span = max((r.last_ts or 0) - (r.first_ts or 0), 1.0)
        total = (r.ws_sessions or len(r.ws_connecting)) if r.is_websocket else (r.requests or len(r.durations))
        return {"requests": total, "failed": r.failed, "rps": round(total / span, 1),
                "error_pct": round(100 * r.failed / total, 2) if total and not r.is_websocket else 0.0,
                "avg_ms": round(self._sum / self._seen, 1) if self._seen else None,
                "p95_ms": histogram_percentile(self._hist, 95), "p99_ms": histogram_percentile(self._hist, 99),
                "vus": int(r.vus[-1][1]) if r.vus else 0, "iterations": r.iterations,
                "status_codes": dict(r.status_codes), "window": "all samples so far"}


def _ep_name(tags: dict) -> str:
    return tags.get("name") or tags.get("url") or "(unknown)"


def _ingest(r: RawResults, m: str, raw_metric: str, ts: float, val: float, tags: dict) -> None:
    if m == "http_req_duration":
        r.durations.append((ts, val))
        ep = r.endpoints[_ep_name(tags)]
        ep.durations.append(val)
        ep.method = ep.method or tags.get("method")
    elif m == "http_reqs":
        n = int(val)
        r.requests += n
        r.req_times.extend([ts] * min(n, 1))
        status = str(tags.get("status", "0"))
        r.status_codes[status] += n
        ep = r.endpoints[_ep_name(tags)]
        ep.requests += n
        ep.statuses[status] += n
        ep.method = ep.method or tags.get("method")
    elif m == "http_req_failed":
        if val:
            r.failed += 1
            r.failed_times.append(ts)
            r.endpoints[_ep_name(tags)].failed += 1
    elif m == "iterations":
        r.iterations += int(val)
    elif m == "iteration_duration":
        r.iteration_durations.append(val)
    elif m == "vus":
        r.vus.append((ts, val))
    elif m == "checks":
        r.checks[tags.get("check", "(unnamed)")][0 if val else 1] += 1
    elif m == "data_sent":
        r.data_sent += val
    elif m == "data_received":
        r.data_received += val
    elif m == "ws_connecting":
        r.is_websocket = True
        r.ws_connecting.append((ts, val))
    elif m == "ws_msg_rtt":
        r.is_websocket = True
        r.ws_rtt.append((ts, val))
    elif m == "ws_sessions":
        r.is_websocket = True
        r.ws_sessions += int(val)
    elif m == "ws_msgs_sent":
        r.ws_msgs_sent += int(val)
    elif m == "ws_msgs_received":
        r.ws_msgs_received += int(val)
    elif m.startswith("browser_web_vital_"):
        r.web_vitals[m.replace("browser_web_vital_", "")].append(val)
