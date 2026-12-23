"""Generate executable k6 JavaScript from a TestConfig.

Design rules:
* No user-controlled text is ever interpolated into JS source. All user values
  (headers, body, URL, auth, think time, ...) are passed as JSON through k6
  environment variables (``__ENV.LF_*``) and parsed inside the script.
* Secrets therefore never touch the generated .js file, which is stored on disk
  and can be shown in the UI.
* The set of VU stages is computed in Python (``build_stages``) and embedded as
  JSON numbers only.
"""
from __future__ import annotations

import json
import math
from typing import Any

from app.core.security import BLOCKED_NETWORKS
from app.schemas.schemas import TestConfig

PROFILE_DEFAULTS: dict[str, dict[str, Any]] = {
    "smoke":  {"vus": 2,  "duration_s": 30,  "ramp_up_s": 0,  "think_time_s": 1.0,
               "description": "Minimal load to validate that the system works and baseline latency is sane."},
    "load":   {"vus": 20, "duration_s": 120, "ramp_up_s": 30, "think_time_s": 1.0,
               "description": "Expected normal traffic: ramp up, hold steady, ramp down."},
    "stress": {"vus": 100, "duration_s": 300, "ramp_up_s": 30, "think_time_s": 0.5,
               "description": "Step the load up to 100% of the configured VUs in four stages to find breaking points."},
    "spike":  {"vus": 100, "duration_s": 120, "ramp_up_s": 10, "think_time_s": 0.5,
               "description": "Low baseline, sudden surge to peak VUs, then recovery."},
    "soak":   {"vus": 20, "duration_s": 1800, "ramp_up_s": 60, "think_time_s": 1.0,
               "description": "Sustained moderate traffic for a long time to expose leaks and degradation."},
    "custom": {"vus": 10, "duration_s": 60,  "ramp_up_s": 10, "think_time_s": 1.0,
               "description": "Ramp up, hold, ramp down with your own numbers."},
}


def _ramp_down(cfg: TestConfig) -> int:
    return min(cfg.ramp_up_s, 15) if cfg.ramp_up_s else 0


def build_stages(cfg: TestConfig) -> list[dict[str, Any]]:
    """Return k6 ramping-vus stages [{duration: '10s', target: N}] for the profile.

    ``cfg.vus`` is always the *peak* number of virtual users and
    ``cfg.duration_s`` the time spent at/around peak (excluding ramp up/down), so
    total time = ramp_up + duration + ramp_down.
    """
    peak, hold, ramp = cfg.vus, cfg.duration_s, cfg.ramp_up_s
    s = lambda sec, tgt: {"duration": f"{max(int(round(sec)), 1)}s", "target": int(tgt)}  # noqa: E731
    p = cfg.profile
    if p == "smoke":
        return [s(hold, peak)]
    if p == "stress":
        step = hold / 4
        r = max(ramp, 1)
        stages = []
        for frac in (0.25, 0.5, 0.75, 1.0):
            stages += [s(r, peak * frac), s(step, peak * frac)]
        return stages + [s(_ramp_down(cfg) or 5, 0)]
    if p == "spike":
        base = max(1, math.ceil(peak * 0.1))
        warm = max(hold * 0.3, 1)
        spike_ramp = max(ramp, 1)
        peak_hold = max(hold * 0.2, 1)
        recover = max(hold * 0.5, 1)
        return [s(warm, base), s(spike_ramp, peak), s(peak_hold, peak), s(spike_ramp, base), s(recover, base),
                s(_ramp_down(cfg) or 5, 0)]
    # load / soak / custom: ramp up, hold, ramp down
    stages = []
    if ramp:
        stages.append(s(ramp, peak))
    stages.append(s(hold, peak))
    stages.append(s(_ramp_down(cfg) or 5, 0))
    return stages


def total_duration_s(cfg: TestConfig) -> int:
    """Planned wall-clock duration of the k6 scenario in seconds."""
    total = sum(int(st["duration"][:-1]) for st in build_stages(cfg))
    # graceful stop is set to 10s in the script; browser tests need startup time
    return total + 10


def resolve_endpoints(cfg: TestConfig) -> list[dict[str, Any]]:
    """Flatten the config into a list of requests the script will cycle through."""
    if cfg.endpoints:
        out = []
        for e in cfg.endpoints:
            out.append({
                "name": e.name, "method": e.method,
                "url": cfg.target_url.rstrip("/") + e.path,
                "headers": e.headers, "body": e.body, "expected": e.expected_status,
            })
        return out
    return [{"name": f"{cfg.method} {cfg.target_url}", "method": cfg.method, "url": cfg.target_url,
             "headers": {}, "body": cfg.body, "expected": None}]


def build_auth_headers(cfg: TestConfig) -> dict[str, str]:
    import base64
    a = cfg.auth
    if a.type == "bearer":
        return {"Authorization": f"Bearer {a.token}"}
    if a.type == "basic":
        raw = base64.b64encode(f"{a.username}:{a.password}".encode()).decode()
        return {"Authorization": f"Basic {raw}"}
    if a.type == "api_key":
        return {a.header_name: a.token or ""}
    return {}


def build_env(cfg: TestConfig) -> dict[str, str]:
    """Environment variables handed to k6 (contains secrets - never log or persist)."""
    headers = {**cfg.headers, **build_auth_headers(cfg)}
    return {
        "LF_ENDPOINTS": json.dumps(resolve_endpoints(cfg)),
        "LF_HEADERS": json.dumps(headers),
        "LF_THINK": str(cfg.think_time_s),
        "LF_TIMEOUT": f"{cfg.timeout_s}s",
        "LF_WS_MESSAGES": json.dumps(cfg.ws_messages),
        "LF_THRESHOLDS": json.dumps(cfg.thresholds.model_dump()),
        "LF_BODY_CONTAINS": cfg.body_must_contain or "",
    }


def secret_values(cfg: TestConfig) -> list[str]:
    a = cfg.auth
    vals = [a.token, a.password]
    vals += [v for k, v in cfg.headers.items() if k.lower() in {"authorization", "x-api-key", "cookie"}]
    vals += list(build_auth_headers(cfg).values())
    return [v for v in vals if v]


def _thresholds_js(cfg: TestConfig, app_type: str) -> str:
    t = cfg.thresholds
    th: dict[str, list[str]] = {}
    if app_type == "websocket":
        th["ws_connecting"] = [f"p(95)<{t.p95_ms:g}", f"p(99)<{t.p99_ms:g}"]
        th["ws_msg_rtt"] = [f"p(95)<{t.p95_ms:g}"]
        th["checks"] = [f"rate>{t.min_check_pass_pct / 100:g}"]
    elif cfg.browser_mode:
        th["checks"] = [f"rate>{t.min_check_pass_pct / 100:g}"]
        th["browser_web_vital_lcp"] = [f"p(95)<{max(t.p95_ms, 2500):g}"]
    else:
        d = [f"p(95)<{t.p95_ms:g}", f"p(99)<{t.p99_ms:g}"]
        if t.avg_ms:
            d.append(f"avg<{t.avg_ms:g}")
        th["http_req_duration"] = d
        th["http_req_failed"] = [f"rate<{t.error_rate_pct / 100:g}"]
        th["checks"] = [f"rate>{t.min_check_pass_pct / 100:g}"]
    return json.dumps(th, indent=2)


def _options_js(cfg: TestConfig, allow_private: bool) -> str:
    stages = build_stages(cfg)
    scenario: dict[str, Any] = {
        "executor": "constant-vus" if cfg.profile == "smoke" else "ramping-vus",
        "gracefulStop": "10s",
    }
    if cfg.profile == "smoke":
        scenario.update({"vus": cfg.vus, "duration": stages[0]["duration"]})
    else:
        scenario.update({"startVUs": 0, "stages": stages, "gracefulRampDown": "10s"})
    if cfg.browser_mode:
        scenario["options"] = {"browser": {"type": "chromium"}}
    options: dict[str, Any] = {
        "scenarios": {"main": scenario},
        "discardResponseBodies": not cfg.browser_mode and cfg.app_type != "websocket" and not cfg.body_must_contain,
        "userAgent": "LoadForge/1.0 (k6)",
        "noConnectionReuse": False,
        "summaryTrendStats": ["avg", "min", "med", "max", "p(90)", "p(95)", "p(99)"],
    }
    if not allow_private:
        # Defence in depth against DNS rebinding / redirects to internal hosts
        options["blacklistIPs"] = BLOCKED_NETWORKS
    body = json.dumps(options, indent=2)
    # thresholds are inserted separately so they stay readable
    return body[:-2] + ',\n  "thresholds": ' + _thresholds_js(cfg, cfg.app_type).replace("\n", "\n  ") + "\n}"


HTTP_TEMPLATE = r"""// Generated by LoadForge - do not edit by hand. Profile: __PROFILE__ | App type: __APPTYPE__
// All request data (URL, headers, auth, body) is injected via k6 environment variables.
import http from 'k6/http';
import { check, sleep } from 'k6';
import { Counter } from 'k6/metrics';

export const options = __OPTIONS__;

const ENDPOINTS = JSON.parse(__ENV.LF_ENDPOINTS);
const BASE_HEADERS = JSON.parse(__ENV.LF_HEADERS);
const THINK = parseFloat(__ENV.LF_THINK || '0');
const TIMEOUT = __ENV.LF_TIMEOUT || '30s';
const MAX_MS = JSON.parse(__ENV.LF_THRESHOLDS).p95_ms * 5;
const MUST = __ENV.LF_BODY_CONTAINS || '';
const unexpected = new Counter('lf_unexpected_status');

export default function () {
  for (const ep of ENDPOINTS) {
    const params = {
      headers: Object.assign({}, BASE_HEADERS, ep.headers || {}),
      tags: { name: ep.name },
      timeout: TIMEOUT,
    };
    if (ep.expected) params.responseCallback = http.expectedStatuses(ep.expected);
    let res;
    try {
      res = http.request(ep.method, ep.url, ep.body || null, params);
    } catch (e) {
      console.error(`request error for ${ep.name}: ${e.message}`);
      continue;
    }
    const expected = ep.expected;
    const checks = {
      'status is OK': (r) => expected ? r.status === expected : (r.status >= 200 && r.status < 400),
      'response time acceptable': (r) => r.timings.duration < MAX_MS,
      'no transport error': (r) => !r.error,
    };
    if (MUST) checks['body contains expected text'] = (r) => typeof r.body === 'string' && r.body.includes(MUST);
    check(res, checks);
    if (res.status === 0 || res.status >= 400) {
      unexpected.add(1, { name: ep.name, status: String(res.status) });
    }
    if (THINK > 0) sleep(THINK);
  }
}
"""

WS_TEMPLATE = r"""// Generated by LoadForge - do not edit by hand. Profile: __PROFILE__ | App type: websocket
import ws from 'k6/ws';
import { check, sleep } from 'k6';
import { Trend } from 'k6/metrics';

export const options = __OPTIONS__;

const ENDPOINTS = JSON.parse(__ENV.LF_ENDPOINTS);
const BASE_HEADERS = JSON.parse(__ENV.LF_HEADERS);
const MESSAGES = JSON.parse(__ENV.LF_WS_MESSAGES);
const THINK = parseFloat(__ENV.LF_THINK || '0');
const rtt = new Trend('ws_msg_rtt', true);

export default function () {
  const ep = ENDPOINTS[0];
  const sentAt = [];
  const res = ws.connect(ep.url, { headers: BASE_HEADERS, tags: { name: ep.name } }, function (socket) {
    socket.on('open', () => {
      const payloads = MESSAGES.length ? MESSAGES : ['ping'];
      payloads.forEach((m, i) => {
        socket.setTimeout(() => { sentAt.push(Date.now()); socket.send(m); }, 100 + i * Math.max(THINK, 0.1) * 1000);
      });
      socket.setTimeout(() => socket.close(), 500 + payloads.length * Math.max(THINK, 0.1) * 1000 + 1000);
    });
    socket.on('message', () => {
      const t = sentAt.shift();
      if (t) rtt.add(Date.now() - t);
    });
    socket.on('error', (e) => console.error('ws error: ' + e.error()));
  });
  check(res, { 'ws handshake status is 101': (r) => r && r.status === 101 });
  if (THINK > 0) sleep(THINK);
}
"""

BROWSER_TEMPLATE = r"""// Generated by LoadForge - do not edit by hand. Profile: __PROFILE__ | Browser test (k6 browser / Chromium)
import { browser } from 'k6/browser';
import { check } from 'k6';

export const options = __OPTIONS__;

const ENDPOINTS = JSON.parse(__ENV.LF_ENDPOINTS);
const BASE_HEADERS = JSON.parse(__ENV.LF_HEADERS);
const THINK = parseFloat(__ENV.LF_THINK || '0');

export default async function () {
  const page = await browser.newPage();
  try {
    await page.setExtraHTTPHeaders(BASE_HEADERS);
    for (const ep of ENDPOINTS) {
      const res = await page.goto(ep.url, { waitUntil: 'load', timeout: 60000 });
      check(res, { 'page status is OK': (r) => r && r.status() >= 200 && r.status() < 400 });
      if (THINK > 0) await page.waitForTimeout(THINK * 1000);
    }
  } finally {
    await page.close();
  }
}
"""


def generate_script(cfg: TestConfig, *, allow_private: bool = False) -> str:
    """Return the k6 JavaScript source for ``cfg``."""
    if cfg.app_type == "websocket":
        tpl = WS_TEMPLATE
    elif cfg.browser_mode:
        tpl = BROWSER_TEMPLATE
    else:
        tpl = HTTP_TEMPLATE
    return (tpl.replace("__OPTIONS__", _options_js(cfg, allow_private))
            .replace("__PROFILE__", cfg.profile).replace("__APPTYPE__", cfg.app_type))
