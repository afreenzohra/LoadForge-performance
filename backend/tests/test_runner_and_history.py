"""Runner behaviour with a mocked subprocess + persistence of run history."""
import io
import subprocess
import time
from pathlib import Path
from unittest.mock import MagicMock

import pytest

from app.database.db import session_factory
from app.models.models import TestRun
from app.performance import k6_runner
from app.schemas.schemas import TestConfig
from app.services import test_service


class FakeProc:
    def __init__(self, rc=0, output="", hang=False):
        self.pid, self.returncode, self._rc, self._hang = 4242, None, rc, hang
        self.stdout = io.StringIO(output)
        self._killed = False

    def poll(self):
        if self._killed:
            self.returncode = -9
        elif not self._hang:
            self.returncode = self._rc
        return self.returncode

    def wait(self, timeout=None):
        return self.returncode

    def kill(self):
        self._killed = True


@pytest.fixture
def fake_k6(monkeypatch, tmp_path):
    monkeypatch.setattr(k6_runner, "find_k6", lambda b="k6": "/usr/bin/k6")
    monkeypatch.setattr(k6_runner, "_kill_tree", lambda p: setattr(p, "_killed", True))
    return tmp_path


def run(fake, **kw):
    return k6_runner.run_k6("r1", Path("s.js"), fake / "o.json", {}, k6_binary="k6", timeout_s=kw.pop("timeout_s", 5), **kw)


def test_command_is_fixed_argv_without_shell():
    cmd = k6_runner.build_command("k6", Path("a.js"), Path("o.json"))
    assert cmd[:2] == ["k6", "run"] and cmd[-1] == "a.js" and all(isinstance(c, str) for c in cmd)


def test_missing_k6_binary(monkeypatch, tmp_path):
    monkeypatch.setattr(k6_runner, "find_k6", lambda b="k6": None)
    o = k6_runner.run_k6("x", Path("s.js"), tmp_path / "o", {}, k6_binary="k6", timeout_s=1)
    assert o.exit_code is None and "not installed" in o.error


def test_success_and_threshold_exit_codes(fake_k6, monkeypatch):
    monkeypatch.setattr(subprocess, "Popen", lambda *a, **k: FakeProc(99, "thresholds crossed"))
    o = run(fake_k6)
    assert o.exit_code == 99 and "thresholds" in o.log_tail and not o.timed_out and not o.cancelled


def test_timeout_kills_process(fake_k6, monkeypatch):
    monkeypatch.setattr(subprocess, "Popen", lambda *a, **k: FakeProc(hang=True))
    o = run(fake_k6, timeout_s=1)
    assert o.timed_out and "time limit" in o.error


def test_cancel_active_run(fake_k6, monkeypatch):
    import threading
    monkeypatch.setattr(subprocess, "Popen", lambda *a, **k: FakeProc(hang=True))
    res = {}
    t = threading.Thread(target=lambda: res.setdefault("o", run(fake_k6, timeout_s=30)))
    t.start()
    time.sleep(0.8)
    assert k6_runner.is_active("r1") and k6_runner.cancel("r1")
    t.join(5)
    assert res["o"].cancelled and not k6_runner.is_active("r1")
    assert k6_runner.cancel("r1") is False


def test_secrets_scrubbed_from_log(fake_k6, monkeypatch):
    monkeypatch.setattr(subprocess, "Popen", lambda *a, **k: FakeProc(1, "error calling with Bearer topsecretvalue123 and topsecretvalue123"))
    o = run(fake_k6, secrets=["topsecretvalue123"])
    assert "topsecretvalue123" not in o.log_tail


def _cfg(base):
    return TestConfig(**{**base, "target_url": "http://127.0.0.1:9/h", "auth": {"type": "bearer", "token": "history-secret-token"}})


def _wait(run_id):
    for _ in range(100):
        with session_factory()() as db:
            r = db.get(TestRun, run_id)
            if r.status in ("completed", "failed", "cancelled"):
                return r
        time.sleep(0.1)
    raise AssertionError("timeout")


def _fake_outcome(monkeypatch, outcome, write=None):
    def fake(run_id, script, out, env, **kw):
        if write:
            Path(out).write_text(write)
        kw["on_tick"](5.0)
        return outcome
    monkeypatch.setattr(k6_runner, "run_k6", fake)


def test_history_persistence_completed(base_config, monkeypatch, tmp_path):
    from test_metrics import build_file
    data = build_file(tmp_path, n=30).read_text()
    _fake_outcome(monkeypatch, k6_runner.RunOutcome(99, False, False, "log"), write=data)
    created = test_service.create_run(_cfg(base_config))
    assert created.status == "pending" and created.config["auth"]["token"] == "***"
    r = _wait(created.id)
    assert r.status == "completed" and r.total_requests == 30 and r.p95_ms and r.thresholds_passed == 1
    assert r.exit_code == 99 and Path(r.script_path).exists() and "history-secret-token" not in str(r.config)
    assert "history-secret-token" not in Path(r.script_path).read_text()


def test_history_persistence_failed_run(base_config, monkeypatch):
    _fake_outcome(monkeypatch, k6_runner.RunOutcome(107, False, False, "ERRO[0000] GoError: boom\nline2"))
    r = _wait(test_service.create_run(_cfg(base_config)).id)
    assert r.status == "failed" and "107" in r.error_message and "boom" in r.error_message


def test_history_cancelled_and_timeout(base_config, monkeypatch):
    _fake_outcome(monkeypatch, k6_runner.RunOutcome(1, True, False, ""))
    assert _wait(test_service.create_run(_cfg(base_config)).id).status == "cancelled"
    _fake_outcome(monkeypatch, k6_runner.RunOutcome(None, False, True, "", "Execution exceeded the time limit"))
    r = _wait(test_service.create_run(_cfg(base_config)).id)
    assert r.status == "failed" and "time limit" in r.error_message


def test_executor_crash_marks_failed(base_config, monkeypatch):
    def boom(*a, **k):
        raise RuntimeError("kaboom")
    monkeypatch.setattr(k6_runner, "run_k6", boom)
    r = _wait(test_service.create_run(_cfg(base_config)).id)
    assert r.status == "failed" and "kaboom" in r.error_message


def test_pending_cancel_and_stale_recovery(base_config):
    run = test_service.create_run(_cfg(base_config), start=False)
    assert test_service.cancel_run(run.id) == "cancelled"
    run2 = test_service.create_run(_cfg(base_config), start=False)
    assert test_service.recover_stale_runs() >= 1
    with session_factory()() as db:
        assert db.get(TestRun, run2.id).status == "failed"


def test_api_history_filters_and_delete(base_config, monkeypatch):
    from fastapi.testclient import TestClient
    from app.main import app
    _fake_outcome(monkeypatch, k6_runner.RunOutcome(1, True, False, ""))
    r = test_service.create_run(_cfg({**base_config, "app_name": "UniqueNameXYZ"}))
    _wait(r.id)
    with TestClient(app) as c:
        rows = c.get("/api/tests?q=UniqueNameXYZ").json()
        assert len(rows) == 1 and rows[0]["status"] == "cancelled"
        assert c.get("/api/tests?status=cancelled").status_code == 200
        assert c.get("/api/dashboard").json()["cancelled_runs"] >= 1
        assert c.delete(f"/api/tests/{r.id}").status_code == 204
        assert c.get(f"/api/tests/{r.id}").status_code == 404
