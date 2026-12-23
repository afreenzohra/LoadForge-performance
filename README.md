# LoadForge - Universal Performance Testing Platform

A web UI that lets QA engineers and developers load-test **websites, web apps, REST APIs, WebSockets and mobile-app backends** without writing k6 scripts. LoadForge generates the script, runs the real **[Grafana k6](https://k6.io)** binary, parses k6's own JSON output and shows the results in a dashboard, in downloadable reports and (optionally) with AI insights.

> **Nothing is simulated.** Every number on every screen comes from an actual k6 execution.

![Dashboard](docs/screenshots/dashboard.jpg)

## Problem statement
k6 is excellent but code-first. Teams that just want "hit this endpoint with 50 users for 2 minutes and tell me if p95 < 500 ms" end up copy-pasting scripts, wiring thresholds by hand and parsing summaries. LoadForge turns that into a form, keeps history, and adds guard-rails (limits, SSRF protection, secret redaction).

## Features
| Area | What you get |
|---|---|
| Targets | REST API (GET/POST/PUT/PATCH/DELETE, headers, bearer/basic/API-key auth, JSON bodies), website, web app, mobile backend API, WebSocket |
| Profiles | Smoke, Load, Stress (stepped), Spike, Soak, Custom - mapped to k6 `constant-vus` / `ramping-vus` stages |
| Script generator | Executable k6 JS with thresholds, checks, error handling, tags. **User values never enter the JS source** - they travel as env vars |
| Execution | FastAPI + `subprocess` (fixed argv, no shell), statuses Pending/Running/Completed/Failed/Cancelled, progress, timeouts, cancellation (kills the process tree), concurrency cap, crash recovery |
| Analysis | avg/min/max/median/P90/P95/P99, RPS, error %, iterations, per-endpoint stats, time series, 4xx/5xx, failed thresholds, degradation & breaking-point detection - all from raw k6 samples |
| Reports | PDF, CSV, JSON (config, metrics, errors, thresholds, recommendations) - [example](sample_data/example_report.pdf) |
| OpenAPI import | OpenAPI 3.x / Swagger 2.0 (JSON or YAML) by file, paste or URL -> pick endpoints -> multi-endpoint script with generated bodies |
| AI insights (optional) | Any OpenAI-compatible API or Anthropic. Receives only measured facts; must cite evidence keys; unsupported insights are discarded server-side |
| Browser tests | Optional k6 browser (real Chromium) for websites - returns web vitals (LCP, FCP, TTFB, CLS) |
| Security | URL validation, SSRF/private-IP blocking (+ k6 `blacklistIPs` at connect time), authorization confirmation for external targets, VU/duration caps, secrets redacted in DB/logs/reports |
| UI | Dark/light SaaS dashboard, 8 pages, Recharts, loading/progress/toasts |

![Results](docs/screenshots/results.jpg)

## Architecture
```mermaid
flowchart LR
  UI[React + Vite + Tailwind<br/>Recharts / Axios] -- /api --> API[FastAPI]
  API --> V[Pydantic validation<br/>+ SSRF / limits]
  V --> G[k6_generator<br/>JS script + env]
  G --> R[k6_runner<br/>subprocess, timeout, cancel]
  R -- k6 binary --> K6[(Grafana k6)]
  K6 -- "--out json" --> P[result_parser<br/>stream]
  P --> A[metrics_analyzer<br/>percentiles, thresholds, findings]
  A --> DB[(SQLite via SQLAlchemy)]
  DB --> REP[reports: PDF/CSV/JSON]
  DB --> AI[optional LLM insights]
  API <--> DB
```
Project layout follows `backend/app/{api,core,models,schemas,services,performance,database}`, `frontend/src/{pages,components,charts,hooks,services}`, `generated_scripts/`, `reports/`, `sample_data/`.

## Requirements
* Python 3.11+ (developed on 3.14), Node 18+ (22 recommended), **k6** on `PATH`
* Chrome/Chromium only if you use browser mode (`K6_BROWSER_EXECUTABLE_PATH` to point at it)

### Installing k6
* Windows: `winget install k6` or `choco install k6`
* macOS: `brew install k6`
* Debian/Ubuntu: follow <https://grafana.com/docs/k6/latest/set-up/install-k6/>
* Docker image bundles it (see below). Verify with `k6 version`.

## Quick start (local)
```bash
cd loadforge
python -m venv .venv && . .venv/bin/activate        # Windows: .venv\Scripts\activate
pip install -r requirements.txt
cp .env.example .env                                  # optional

# terminal 1 - API on :8000
cd backend && uvicorn app.main:app --reload

# terminal 2 - UI on :5173 (proxies /api)
cd frontend && npm install && npm run dev
```
Open <http://localhost:5173>. For a single-process setup run `npm run build` in `frontend/`; the API then serves the UI at <http://localhost:8000>.

### Try it safely with the bundled demo target
```bash
python sample_data/demo_server.py                       # http://127.0.0.1:9000
ALLOW_PRIVATE_TARGETS=true uvicorn app.main:app         # (from backend/) allow localhost for this demo
```
In **New Performance Test** choose *Import OpenAPI*, paste `http://127.0.0.1:9000/openapi.json` (or upload `sample_data/demo_openapi.json`), select endpoints and run.

## Docker
```bash
docker compose up --build        # http://localhost:8000, data in the loadforge-data volume
```
The image is multi-stage (Node build -> Python runtime with the k6 binary copied from `grafana/k6`) and runs as a non-root user. SSRF protection stays **on** unless you set `ALLOW_PRIVATE_TARGETS=true` in `.env`. The image was built and run with `docker compose up` (k6 present in the container, UI served, SSRF block confirmed).

## Usage
1. **New Performance Test** - choose application type + profile, enter name/URL (or import OpenAPI).
2. **Test Configuration** - method, headers, auth, body, VUs, duration, ramp-up, think time, timeout, thresholds; preview the generated k6 script; confirm authorization for external hosts; **Run**.
3. **Test Execution** - live progress, elapsed time, cancel.
4. **Results & Analytics** - KPIs, threshold PASS/FAIL, latency/throughput/error charts, per-endpoint table, findings, recommendations, optional AI analysis, PDF/CSV/JSON.
5. **History / Reports / Settings** - search, re-run (credentials must be re-entered), delete, download, view limits.

### Mobile applications
k6 cannot drive native Android/iOS UIs or devices. LoadForge's *Mobile app backend* type load-tests the **HTTP/WebSocket APIs your mobile app calls** (capture them from the app's network traffic / API docs). Use device-farm tools for UI performance.

### Profiles
`vus` is always the **peak**; `duration` is time at/around peak; total = ramp-up + duration + ramp-down (min(ramp-up,15s)).
Smoke: constant VUs. Load/Soak/Custom: ramp, hold, ramp down. Stress: 25/50/75/100 % steps. Spike: 10 % baseline -> peak -> recovery.

## Configuration (`.env`)
See [.env.example](.env.example): `MAX_VUS`, `MAX_BROWSER_VUS`, `MAX_DURATION_SECONDS`, `MAX_CONCURRENT_RUNS`, `ALLOW_PRIVATE_TARGETS`, `ACCESS_TOKEN` (optional; clients send `X-LoadForge-Token`), `K6_BINARY`, and optional `LLM_*` for AI insights. API keys are only read from server environment variables, never from the browser.

## Security model
* The frontend can only send a validated JSON config. The only command ever executed is `k6 run --out json=<file> <script>` with server-generated paths.
* Target URLs: scheme allow-list, no embedded credentials, DNS resolution checked against loopback/private/link-local/reserved ranges (IPv4-mapped IPv6 too); k6 also gets `blacklistIPs` so DNS-rebinding and redirects to internal hosts fail.
* Non-private targets require the authorization checkbox (enforced server-side).
* Secrets: tokens/passwords/sensitive headers are passed via env vars only; DB stores `***`; registered secrets and credential patterns are scrubbed from logs and k6 output.
* Hard caps on VUs, total duration and concurrent runs; runs are killed at planned time + grace.
* There is no user authentication: run LoadForge on a trusted network or behind a reverse proxy with auth.

## API
Interactive docs at `/docs` (Swagger UI).
| Method | Path | Purpose |
|---|---|---|
| GET | `/api/health`, `/api/settings`, `/api/profiles` | k6 status, limits, profile defaults |
| POST | `/api/scripts/preview` | generate k6 script for a config |
| POST | `/api/tests` | validate + start a run (201) |
| GET | `/api/tests?status=&q=&limit=` | history |
| GET | `/api/tests/{id}` | status, progress, full analysis |
| GET | `/api/tests/{id}/script` | exact script executed |
| POST | `/api/tests/{id}/cancel` | cancel pending/running |
| DELETE | `/api/tests/{id}` | delete finished run |
| GET | `/api/tests/{id}/report?format=pdf\|csv\|json` | report download |
| POST | `/api/tests/{id}/insights` | optional AI analysis |
| POST | `/api/openapi/import` | `{spec}` or `{url}` -> endpoints |
| GET | `/api/dashboard` | aggregated stats |

Example:
```bash
curl -X POST localhost:8000/api/tests -H 'Content-Type: application/json' -d '{
  "app_name":"Orders API","target_url":"https://api.example.com/orders","profile":"load",
  "vus":25,"duration_s":120,"ramp_up_s":30,"auth":{"type":"bearer","token":"..."},
  "thresholds":{"p95_ms":500,"p99_ms":1200,"error_rate_pct":1},"authorization_confirmed":true}'
```

## Tests
```bash
cd loadforge && python -m pytest backend/tests -q
```
~100 tests: script generation, config validation, SSRF, API validation, parsing, percentiles, thresholds, runner error handling (subprocess mocked), history persistence, reports, AI guard-rails, OpenAPI import - plus **integration tests that run real k6** against a local HTTP/WebSocket server (auto-skipped if k6 is missing).

## Example report
See [sample_data/example_report.pdf](sample_data/example_report.pdf) (also `.csv`, `.json`), produced from a real run against the bundled demo server (the `/flaky` endpoint intentionally fails ~15 % and `/slow` takes 80-400 ms, so the P95 threshold fails, as the report shows).

## Known limitations
* Live metrics during a run (requests, RPS, VUs, recent avg/P95, error %) are read incrementally from k6's output every ~2 s; their latency figures cover the last 5000 samples. The final report uses every sample.
* Dashboard P95/P99 are computed from merged per-run latency histograms (<=1 % bucket error). Runs stored before histograms existed fall back to a weighted mean.
* Authentication is a single optional shared secret (`ACCESS_TOKEN`); there are no user accounts. Run on a trusted network or behind a reverse proxy.
* SQLite is single-node. "Degradation" and "breaking point" findings are heuristics over time-bucketed samples and show their evidence.

## Future enhancements
Streaming metrics to InfluxDB/Prometheus, distributed/cloud execution, scenario chaining with data extraction, scheduled runs & CI webhooks, baseline comparison between runs, user accounts/RBAC, PostgreSQL.
