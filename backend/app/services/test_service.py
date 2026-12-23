"""Orchestrates a test run: validate -> generate script -> run k6 -> parse -> analyse -> persist."""
from __future__ import annotations

import logging
import threading
from datetime import datetime, timezone
from pathlib import Path

from sqlalchemy import select

from app.core.config import Settings, get_settings
from app.core.logging import register_secret, scrub
from app.core.security import TargetNotAllowed, redact_headers, validate_target_url
from app.database.db import session_factory
from app.models.models import TestRun
from app.performance import k6_runner
from app.performance.k6_generator import build_env, generate_script, secret_values, total_duration_s
from app.performance.metrics_analyzer import analyze
from app.performance.result_parser import LiveTail, parse_k6_json
from app.schemas.schemas import TestConfig

log = logging.getLogger("loadforge.service")

_sem: threading.BoundedSemaphore | None = None
_pending_cancel: set[str] = set()
LIVE: dict[str, dict] = {}  # run_id -> latest live snapshot (in memory)
_lock = threading.Lock()


class ConfigRejected(ValueError):
    """Business-rule rejection (limits, SSRF, missing authorisation) -> HTTP 422/403."""


def _semaphore(settings: Settings) -> threading.BoundedSemaphore:
    global _sem
    if _sem is None:
        _sem = threading.BoundedSemaphore(settings.max_concurrent_runs)
    return _sem


def now():
    return datetime.now(timezone.utc)


def validate_config(cfg: TestConfig, settings: Settings | None = None) -> dict:
    """Server-side policy checks that go beyond field validation."""
    settings = settings or get_settings()
    limit_vus = settings.max_browser_vus if cfg.browser_mode else settings.max_vus
    if cfg.vus > limit_vus:
        raise ConfigRejected(f"Virtual users ({cfg.vus}) exceed the maximum allowed ({limit_vus})")
    total = total_duration_s(cfg) - 10
    if total > settings.max_duration_seconds:
        raise ConfigRejected(f"Total planned duration ({total}s incl. ramps) exceeds the maximum of {settings.max_duration_seconds}s")
    schemes = ("ws", "wss") if cfg.app_type == "websocket" else ("http", "https")
    try:
        info = validate_target_url(cfg.target_url, allowed_schemes=schemes, allow_private=settings.allow_private_targets)
    except TargetNotAllowed as exc:
        raise ConfigRejected(str(exc)) from exc
    if not info["is_private"] and not cfg.authorization_confirmed:
        raise ConfigRejected("You must confirm you are authorised to load-test this target before running against external hosts")
    return info


def redacted_config(cfg: TestConfig) -> dict:
    d = cfg.model_dump()
    d["headers"] = redact_headers(d["headers"])
    for e in d.get("endpoints", []):
        e["headers"] = redact_headers(e["headers"])
    a = d["auth"]
    a["token"] = "***" if a.get("token") else None
    a["password"] = "***" if a.get("password") else None
    return d


def preview_script(cfg: TestConfig) -> str:
    validate_config(cfg)
    return generate_script(cfg, allow_private=get_settings().allow_private_targets)


def create_run(cfg: TestConfig, *, start: bool = True) -> TestRun:
    settings = get_settings()
    validate_config(cfg, settings)
    for s in secret_values(cfg):
        register_secret(s)
    script = generate_script(cfg, allow_private=settings.allow_private_targets)
    run = TestRun(app_name=cfg.app_name, app_type=cfg.app_type, target_url=cfg.target_url, profile=cfg.profile,
                  status="pending", config=redacted_config(cfg), planned_duration_s=total_duration_s(cfg))
    with session_factory()() as db:
        db.add(run)
        db.commit()
        db.refresh(run)
    script_path = settings.scripts_dir / f"{run.id}.js"
    script_path.write_text(script, encoding="utf-8")
    with session_factory()() as db:
        r = db.get(TestRun, run.id)
        r.script_path = str(script_path)
        db.commit()
        db.refresh(r)
        run = r
    if start:
        threading.Thread(target=execute_run, args=(run.id, cfg), name=f"run-{run.id}", daemon=True).start()
    return run


def _update(run_id: str, **fields) -> None:
    with session_factory()() as db:
        r = db.get(TestRun, run_id)
        if r:
            for k, v in fields.items():
                setattr(r, k, v)
            db.commit()


def execute_run(run_id: str, cfg: TestConfig) -> None:
    settings = get_settings()
    sem = _semaphore(settings)
    with sem:
        with _lock:
            if run_id in _pending_cancel:
                _pending_cancel.discard(run_id)
                _update(run_id, status="cancelled", finished_at=now(), error_message="Cancelled before start")
                return
        _update(run_id, status="running", started_at=now(), progress=0.0)
        planned = total_duration_s(cfg)
        script = settings.scripts_dir / f"{run_id}.js"
        out = settings.scripts_dir / f"{run_id}.out.json"
        last = {"p": -1.0, "live": 0.0}
        tail = LiveTail(out)

        def tick(elapsed: float):
            if elapsed - last["live"] >= 2:
                last["live"] = elapsed
                snap = tail.poll()
                if snap:
                    LIVE[run_id] = snap
            p = round(min(elapsed / max(planned, 1), 0.99) * 100, 1)
            if p - last["p"] >= 1:
                last["p"] = p
                _update(run_id, progress=p)

        try:
            outcome = k6_runner.run_k6(run_id, script, out, build_env(cfg), k6_binary=settings.k6_binary,
                                       timeout_s=planned + settings.execution_grace_seconds,
                                       secrets=secret_values(cfg), on_tick=tick)
            _finish(run_id, cfg, outcome, out)
        except Exception as exc:  # last line of defence: never leave a run 'running'
            log.exception("run %s crashed", run_id)
            _update(run_id, status="failed", finished_at=now(), error_message=scrub(f"Internal error: {exc}"))
        finally:
            LIVE.pop(run_id, None)
            out.unlink(missing_ok=True)


def _finish(run_id: str, cfg: TestConfig, outcome: k6_runner.RunOutcome, out: Path) -> None:
    fields: dict = {"finished_at": now(), "exit_code": outcome.exit_code, "log_tail": outcome.log_tail}
    analysis = None
    if out.exists() and out.stat().st_size > 0:
        try:
            analysis = analyze(parse_k6_json(out), cfg.thresholds.model_dump(), profile=cfg.profile)
        except Exception as exc:
            log.exception("parsing failed for %s", run_id)
            fields["error_message"] = f"Could not parse k6 results: {exc}"
    if outcome.cancelled:
        fields.update(status="cancelled", error_message="Cancelled by user")
    elif outcome.error:
        fields.update(status="failed", error_message=outcome.error)
    elif outcome.exit_code in (0, k6_runner.EXIT_THRESHOLDS_CROSSED) and analysis is not None:
        fields.update(status="completed", progress=100.0)
    else:
        tail = " | ".join(outcome.log_tail.strip().splitlines()[-4:]) if outcome.log_tail else ""
        fields.update(status="failed", error_message=fields.get("error_message") or
                      f"k6 exited with code {outcome.exit_code}. {tail}"[:1500])
    if analysis is not None:
        s = analysis["summary"]
        fields.update(analysis=analysis, total_requests=s["total_requests"], avg_ms=s["avg_ms"], p95_ms=s["p95_ms"],
                      p99_ms=s["p99_ms"], rps=s["rps"], error_pct=s["error_pct"],
                      thresholds_passed=int(analysis["thresholds_passed"]))
    _update(run_id, **fields)


def cancel_run(run_id: str) -> str:
    """Returns the resulting state: 'cancelling' | 'cancelled' | 'not_active'."""
    if k6_runner.cancel(run_id):
        return "cancelling"
    with session_factory()() as db:
        r = db.get(TestRun, run_id)
        if r and r.status == "pending":
            with _lock:
                _pending_cancel.add(run_id)
            return "cancelled"
    return "not_active"


def recover_stale_runs() -> int:
    """Runs left pending/running by a previous server process can never finish."""
    with session_factory()() as db:
        rows = db.scalars(select(TestRun).where(TestRun.status.in_(["pending", "running"]))).all()
        for r in rows:
            r.status, r.finished_at = "failed", now()
            r.error_message = "Server restarted while this run was in progress"
        db.commit()
        return len(rows)
