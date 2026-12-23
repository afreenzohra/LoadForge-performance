"""HTTP API. Every endpoint validates input through Pydantic; nothing here builds shell commands."""
from __future__ import annotations

import logging
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.database.db import get_db
from app.models.models import TestRun
from app.performance import k6_runner
from app.performance.k6_generator import PROFILE_DEFAULTS
from app.schemas.schemas import TestConfig, TestRunDetail, TestRunSummary
from app.services import ai_insights, openapi_importer, reports, test_service

log = logging.getLogger("loadforge.api")
router = APIRouter(prefix="/api")


def _get_run(db: Session, run_id: str) -> TestRun:
    run = db.get(TestRun, run_id)
    if not run:
        raise HTTPException(404, "Test run not found")
    return run


@router.get("/health")
def health():
    s = get_settings()
    v = k6_runner.k6_version(s.k6_binary)
    return {"status": "ok", "k6_installed": v is not None, "k6_version": v, "auth_required": bool(s.access_token)}


@router.get("/settings")
def server_settings():
    s = get_settings()
    return {
        "limits": {"max_vus": s.max_vus, "max_browser_vus": s.max_browser_vus,
                   "max_duration_seconds": s.max_duration_seconds, "max_concurrent_runs": s.max_concurrent_runs},
        "security": {"allow_private_targets": s.allow_private_targets, "ssrf_protection": not s.allow_private_targets},
        "ai": {"configured": ai_insights.is_configured(s), "provider": s.llm_provider if ai_insights.is_configured(s) else None,
               "model": s.llm_model if ai_insights.is_configured(s) else None},
        "k6": {"binary": s.k6_binary, "version": k6_runner.k6_version(s.k6_binary)},
    }


@router.get("/profiles")
def profiles():
    return PROFILE_DEFAULTS


@router.post("/scripts/preview")
def script_preview(cfg: TestConfig):
    try:
        return {"script": test_service.preview_script(cfg)}
    except test_service.ConfigRejected as exc:
        raise HTTPException(422, str(exc))


@router.post("/tests", response_model=TestRunSummary, status_code=201)
def start_test(cfg: TestConfig):
    try:
        return test_service.create_run(cfg)
    except test_service.ConfigRejected as exc:
        raise HTTPException(403 if "authorised" in str(exc) else 422, str(exc))


@router.get("/tests", response_model=list[TestRunSummary])
def list_tests(db: Session = Depends(get_db), status: Optional[str] = None, q: Optional[str] = None,
               limit: int = Query(50, ge=1, le=500), offset: int = Query(0, ge=0)):
    stmt = select(TestRun).order_by(TestRun.created_at.desc())
    if status:
        stmt = stmt.where(TestRun.status == status)
    if q:
        like = f"%{q}%"
        stmt = stmt.where(TestRun.app_name.ilike(like) | TestRun.target_url.ilike(like))
    return db.scalars(stmt.limit(limit).offset(offset)).all()


@router.get("/tests/{run_id}", response_model=TestRunDetail)
def get_test(run_id: str, db: Session = Depends(get_db)):
    detail = TestRunDetail.model_validate(_get_run(db, run_id))
    detail.live = test_service.LIVE.get(run_id)
    return detail


@router.get("/tests/{run_id}/script")
def get_script(run_id: str, db: Session = Depends(get_db)):
    run = _get_run(db, run_id)
    from pathlib import Path
    p = Path(run.script_path or "")
    if not p.exists():
        raise HTTPException(404, "Script not found")
    return Response(p.read_text(encoding="utf-8"), media_type="text/javascript")


@router.post("/tests/{run_id}/cancel")
def cancel_test(run_id: str, db: Session = Depends(get_db)):
    run = _get_run(db, run_id)
    if run.status not in ("pending", "running"):
        raise HTTPException(409, f"Run is already {run.status}")
    return {"result": test_service.cancel_run(run_id)}


@router.delete("/tests/{run_id}", status_code=204)
def delete_test(run_id: str, db: Session = Depends(get_db)):
    run = _get_run(db, run_id)
    if run.status in ("pending", "running"):
        raise HTTPException(409, "Cancel the run before deleting it")
    from pathlib import Path
    if run.script_path:
        Path(run.script_path).unlink(missing_ok=True)
    db.delete(run)
    db.commit()


REPORT_TYPES = {"pdf": ("application/pdf", reports.to_pdf), "csv": ("text/csv", reports.to_csv),
                "json": ("application/json", reports.to_json)}


@router.get("/tests/{run_id}/report")
def download_report(run_id: str, format: str = Query("pdf", pattern="^(pdf|csv|json)$"), db: Session = Depends(get_db)):
    run = _get_run(db, run_id)
    if run.status in ("pending", "running"):
        raise HTTPException(409, "Run has not finished yet")
    mime, fn = REPORT_TYPES[format]
    data = fn(run)
    (get_settings().reports_dir / f"loadforge_{run.id}.{format}").write_bytes(data)
    return Response(data, media_type=mime,
                    headers={"Content-Disposition": f'attachment; filename="loadforge_{run.id}.{format}"'})


@router.post("/tests/{run_id}/insights")
def ai_run_insights(run_id: str, db: Session = Depends(get_db)):
    run = _get_run(db, run_id)
    if not run.analysis:
        raise HTTPException(409, "This run has no results to analyse")
    s = get_settings()
    if not ai_insights.is_configured(s):
        raise HTTPException(503, "AI insights are not configured (set LLM_API_KEY). Rule-based findings are still available.")
    try:
        result = ai_insights.generate_insights(run.analysis, s)
    except Exception as exc:
        log.warning("AI insights failed: %s", type(exc).__name__)
        raise HTTPException(502, f"AI analysis failed: {exc}")
    run.ai_insights = result
    db.commit()
    return result


@router.get("/dashboard")
def dashboard(db: Session = Depends(get_db)):
    total = db.scalar(select(func.count(TestRun.id))) or 0
    by_status = dict(db.execute(select(TestRun.status, func.count()).group_by(TestRun.status)).all())
    done = db.scalars(select(TestRun).where(TestRun.status == "completed", TestRun.total_requests.is_not(None))
                      .order_by(TestRun.created_at.desc())).all()
    reqs = sum(r.total_requests or 0 for r in done)

    from app.performance.metrics_analyzer import histogram_percentile, merge_histograms
    hists = [r.analysis["latency_histogram"] for r in done if r.analysis and r.analysis.get("latency_histogram")]
    merged = merge_histograms(hists) if len(hists) == len(done) and done else None

    def wavg(attr):  # request-weighted mean of a per-run metric
        pairs = [(getattr(r, attr), r.total_requests or 0) for r in done if getattr(r, attr) is not None]
        w = sum(n for _, n in pairs)
        return round(sum(v * n for v, n in pairs) / w, 2) if w else None

    runs_with_rps = [r.rps for r in done if r.rps]
    failed_reqs = sum(round((r.error_pct or 0) * (r.total_requests or 0) / 100) for r in done)
    recent = db.scalars(select(TestRun).order_by(TestRun.created_at.desc()).limit(8)).all()
    trend = [{"id": r.id, "name": r.app_name, "p95_ms": r.p95_ms, "p99_ms": r.p99_ms, "avg_ms": r.avg_ms, "rps": r.rps,
              "error_pct": r.error_pct, "at": r.created_at.isoformat()} for r in reversed(done[:20])]
    return {
        "total_tests": total,
        "successful_runs": by_status.get("completed", 0),
        "failed_runs": by_status.get("failed", 0),
        "cancelled_runs": by_status.get("cancelled", 0),
        "running_runs": by_status.get("running", 0) + by_status.get("pending", 0),
        "thresholds_passed_runs": sum(1 for r in done if r.thresholds_passed),
        "thresholds_failed_runs": sum(1 for r in done if r.thresholds_passed == 0),
        "avg_response_ms": wavg("avg_ms"),
        "p95_ms": histogram_percentile(merged, 95) if merged else wavg("p95_ms"),
        "p99_ms": histogram_percentile(merged, 99) if merged else wavg("p99_ms"),
        "requests_per_second": round(sum(runs_with_rps) / len(runs_with_rps), 2) if runs_with_rps else None,
        "error_pct": round(100 * failed_reqs / reqs, 2) if reqs else None,
        "total_requests": reqs,
        "notes": {"percentiles": "P95/P99 are computed over all requests of all completed runs from merged latency histograms (<=1% error)." if merged else "P95/P99 are request-weighted means of per-run percentiles (older runs lack histograms)."},
        "trend": trend,
        "recent": [TestRunSummary.model_validate(r).model_dump(mode="json") for r in recent],
    }


class OpenAPIImport(BaseModel):
    spec: Optional[str] = Field(default=None, max_length=5_000_000)
    url: Optional[str] = Field(default=None, max_length=2048)


@router.post("/openapi/import")
def import_openapi(body: OpenAPIImport):
    try:
        if body.url:
            text = openapi_importer.fetch_spec(body.url, get_settings().allow_private_targets)
        elif body.spec:
            text = body.spec
        else:
            raise HTTPException(422, "Provide either 'spec' (JSON text) or 'url'")
        return openapi_importer.parse_openapi(text)
    except openapi_importer.SpecError as exc:
        raise HTTPException(422, str(exc))
