"""Report generation (PDF / CSV / JSON) from a stored run. Secrets are already redacted in the DB."""
from __future__ import annotations

import csv
import io
import json
from datetime import datetime

from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import cm
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle
from xml.sax.saxutils import escape

from app.core.logging import scrub
from app.models.models import TestRun


def _fmt(dt: datetime | None) -> str:
    return dt.strftime("%Y-%m-%d %H:%M:%S UTC") if dt else "-"


def run_to_dict(run: TestRun) -> dict:
    return {
        "id": run.id, "application": run.app_name, "application_type": run.app_type, "target_url": run.target_url,
        "profile": run.profile, "status": run.status, "created_at": _fmt(run.created_at),
        "started_at": _fmt(run.started_at), "finished_at": _fmt(run.finished_at),
        "error_message": run.error_message, "configuration": run.config, "results": run.analysis,
        "ai_insights": run.ai_insights,
    }


def to_json(run: TestRun) -> bytes:
    return scrub(json.dumps(run_to_dict(run), indent=2, default=str)).encode()


def to_csv(run: TestRun) -> bytes:
    buf = io.StringIO()
    w = csv.writer(buf)
    a = run.analysis or {}
    s = a.get("summary", {})
    cfg = run.config or {}
    w.writerow(["# LoadForge report"]); w.writerow(["run_id", run.id])
    for k, v in [("application", run.app_name), ("type", run.app_type), ("target_url", run.target_url),
                 ("profile", run.profile), ("status", run.status), ("started", _fmt(run.started_at)),
                 ("finished", _fmt(run.finished_at)), ("virtual_users", cfg.get("vus")),
                 ("duration_s", cfg.get("duration_s")), ("ramp_up_s", cfg.get("ramp_up_s")),
                 ("think_time_s", cfg.get("think_time_s")), ("timeout_s", cfg.get("timeout_s"))]:
        w.writerow([k, v])
    w.writerow([]); w.writerow(["## Summary metrics"]); w.writerow(["metric", "value"])
    for k, v in s.items():
        w.writerow([k, v])
    w.writerow([]); w.writerow(["## Thresholds"]); w.writerow(["name", "observed", "operator", "limit", "unit", "result"])
    for t in a.get("thresholds", []):
        w.writerow([t["name"], t["observed"], t["operator"], t["limit"], t["unit"], "PASS" if t["passed"] else "FAIL"])
    w.writerow([]); w.writerow(["## Endpoints"])
    w.writerow(["name", "method", "requests", "avg_ms", "p95_ms", "p99_ms", "max_ms", "error_pct"])
    for e in a.get("endpoints", []):
        w.writerow([e["name"], e["method"], e["requests"], e["avg_ms"], e["p95_ms"], e["p99_ms"], e["max_ms"], e["error_pct"]])
    w.writerow([]); w.writerow(["## Status codes"]); w.writerow(["status", "count"])
    for c, n in sorted(a.get("status_codes", {}).items()):
        w.writerow([c, n])
    w.writerow([]); w.writerow(["## Findings"]); w.writerow(["severity", "title", "detail"])
    for f in a.get("findings", []):
        w.writerow([f["severity"], f["title"], f["detail"]])
    w.writerow([]); w.writerow(["## Recommendations"]); w.writerow(["title", "detail"])
    for r in a.get("recommendations", []):
        w.writerow([r["title"], r["detail"]])
    w.writerow([]); w.writerow(["## Time series"]); w.writerow(["t_s", "vus", "requests", "rps", "avg_ms", "p95_ms", "errors"])
    for t in a.get("timeseries", []):
        w.writerow([t["t"], t["vus"], t["requests"], t["rps"], t["avg_ms"], t["p95_ms"], t["errors"]])
    return scrub(buf.getvalue()).encode("utf-8-sig")


def to_pdf(run: TestRun) -> bytes:
    a = run.analysis or {}
    s = a.get("summary", {})
    cfg = run.config or {}
    ss = getSampleStyleSheet()
    h1 = ParagraphStyle("h1", parent=ss["Heading1"], textColor=colors.HexColor("#1e3a8a"))
    h2 = ParagraphStyle("h2", parent=ss["Heading2"], textColor=colors.HexColor("#1e40af"), spaceBefore=12)
    body = ParagraphStyle("b", parent=ss["BodyText"], fontSize=9, leading=12)
    P = lambda t, st=body: Paragraph(escape(scrub(str(t))), st)  # noqa: E731

    def table(rows, widths=None, header=True):
        t = Table([[P(c) if not hasattr(c, "wrap") else c for c in r] for r in rows], colWidths=widths, repeatRows=1 if header else 0)
        st = [("GRID", (0, 0), (-1, -1), 0.25, colors.HexColor("#cbd5e1")), ("VALIGN", (0, 0), (-1, -1), "TOP"),
              ("FONTSIZE", (0, 0), (-1, -1), 8)]
        if header:
            st += [("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#e0e7ff"))]
        t.setStyle(TableStyle(st))
        return t

    buf = io.BytesIO()
    doc = SimpleDocTemplate(buf, pagesize=A4, leftMargin=1.6 * cm, rightMargin=1.6 * cm, topMargin=1.5 * cm,
                            bottomMargin=1.5 * cm, title=f"LoadForge report {run.id}")
    el: list = [Paragraph("LoadForge Performance Test Report", h1)]
    verdict = "PASSED" if a.get("thresholds_passed") else ("FAILED" if a else "NO RESULTS")
    el.append(P(f"Run {run.id}  |  Status: {run.status}  |  Threshold verdict: {verdict}"))
    el.append(Paragraph("1. Application & execution", h2))
    el.append(table([
        ["Application", run.app_name], ["Type", run.app_type], ["Target", run.target_url],
        ["Started", _fmt(run.started_at)], ["Finished", _fmt(run.finished_at)],
        ["Measured duration", f"{s.get('duration_s', '-')} s"],
    ], [4 * cm, 13 * cm], header=False))
    el.append(Paragraph("2. Test configuration", h2))
    auth = (cfg.get("auth") or {}).get("type", "none")
    th = cfg.get("thresholds", {})
    el.append(table([
        ["Profile", run.profile], ["Method", cfg.get("method")], ["Peak virtual users", cfg.get("vus")],
        ["Hold duration / ramp-up", f"{cfg.get('duration_s')} s / {cfg.get('ramp_up_s')} s"],
        ["Think time / timeout", f"{cfg.get('think_time_s')} s / {cfg.get('timeout_s')} s"],
        ["Authentication", auth + (" (credentials redacted)" if auth != "none" else "")],
        ["Thresholds", f"P95<{th.get('p95_ms')} ms, P99<{th.get('p99_ms')} ms, errors<{th.get('error_rate_pct')}%"],
    ], [4 * cm, 13 * cm], header=False))
    if not a:
        el.append(Spacer(1, 10)); el.append(P(f"No results were produced. {run.error_message or ''}"))
    else:
        el.append(Paragraph("3. Performance metrics", h2))
        rows = [["Metric", "Value"]] + [[k, v] for k, v in [
            ("Total requests", s["total_requests"]), ("Total iterations", s["total_iterations"]),
            ("Requests / second", s["rps"]), ("Failed requests", f"{s['failed_requests']} ({s['error_pct']}%)"),
            ("Peak VUs", s["peak_vus"])]]
        el.append(table(rows, [8 * cm, 9 * cm]))
        el.append(Paragraph("4. Response time statistics (ms)", h2))
        el.append(table([["Avg", "Min", "Median", "P90", "P95", "P99", "Max"],
                         [s["avg_ms"], s["min_ms"], s["median_ms"], s["p90_ms"], s["p95_ms"], s["p99_ms"], s["max_ms"]]]))
        el.append(Spacer(1, 6))
        eps = a.get("endpoints", [])[:15]
        if eps:
            el.append(table([["Endpoint", "Reqs", "Avg", "P95", "P99", "Max", "Err %"]] +
                            [[e["name"], e["requests"], e["avg_ms"], e["p95_ms"], e["p99_ms"], e["max_ms"], e["error_pct"]] for e in eps],
                            [7 * cm, 1.8 * cm, 1.8 * cm, 1.8 * cm, 1.8 * cm, 1.8 * cm, 1.4 * cm]))
        el.append(Paragraph("5. Error analysis", h2))
        el.append(table([["Status", "Count"]] + [[c, n] for c, n in sorted(a["status_codes"].items())]
                        or [["-", "-"]], [4 * cm, 4 * cm]))
        el.append(P(f"HTTP 4xx: {s['http_4xx']}   HTTP 5xx: {s['http_5xx']}   Transport errors/timeouts: {s['transport_errors']}"))
        for f in a["findings"]:
            el.append(P(f"[{f['severity'].upper()}] {f['title']} - {f['detail']}"))
        el.append(Paragraph("6. Threshold results", h2))
        el.append(table([["Threshold", "Observed", "Required", "Result"]] +
                        [[t["name"], f"{t['observed']} {t['unit']}", f"{t['operator']} {t['limit']} {t['unit']}",
                          "PASS" if t["passed"] else "FAIL"] for t in a["thresholds"]],
                        [5 * cm, 4 * cm, 5 * cm, 3 * cm]))
        el.append(Paragraph("7. Performance recommendations", h2))
        for r in a["recommendations"]:
            el.append(P(f"- {r['title']}: {r['detail']}"))
        ai = run.ai_insights
        if ai and ai.get("summary"):
            el.append(Paragraph("8. AI-generated summary (evidence-checked)", h2))
            el.append(P(ai["summary"]))
    doc.build(el)
    return buf.getvalue()
