"""Run k6 as a managed subprocess (fixed argv, no shell, no user-supplied command text)."""
from __future__ import annotations

import logging
import os
import shutil
import signal
import subprocess
import sys
import threading
import time
from collections import deque
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from app.core.logging import register_secret, scrub

log = logging.getLogger("loadforge.runner")

EXIT_THRESHOLDS_CROSSED = 99  # k6: test finished but thresholds failed (a valid *result*)

_ACTIVE: dict[str, subprocess.Popen] = {}
_CANCELLED: set[str] = set()
_LOCK = threading.Lock()


@dataclass
class RunOutcome:
    exit_code: int | None
    cancelled: bool
    timed_out: bool
    log_tail: str
    error: str | None = None


def find_k6(binary: str = "k6") -> str | None:
    return shutil.which(binary)


def k6_version(binary: str = "k6") -> str | None:
    exe = find_k6(binary)
    if not exe:
        return None
    try:
        out = subprocess.run([exe, "version"], capture_output=True, text=True, timeout=10).stdout.strip()
        return out.splitlines()[0] if out else None
    except (OSError, subprocess.SubprocessError):
        return None


def _kill_tree(proc: subprocess.Popen) -> None:
    try:
        if sys.platform == "win32":
            subprocess.run(["taskkill", "/T", "/F", "/PID", str(proc.pid)], capture_output=True, timeout=15)
        else:
            os.killpg(os.getpgid(proc.pid), signal.SIGKILL)
    except (OSError, subprocess.SubprocessError, ProcessLookupError):
        try:
            proc.kill()
        except OSError:
            pass


def cancel(run_id: str) -> bool:
    with _LOCK:
        proc = _ACTIVE.get(run_id)
        if proc is None:
            return False
        _CANCELLED.add(run_id)
    _kill_tree(proc)
    return True


def is_active(run_id: str) -> bool:
    with _LOCK:
        return run_id in _ACTIVE


def build_command(k6_exe: str, script: Path, json_out: Path) -> list[str]:
    """The only command LoadForge ever executes. All arguments are server-generated."""
    return [k6_exe, "run", "--quiet", "--no-color", "--no-usage-report",
            "--out", f"json={json_out}", str(script)]


def run_k6(run_id: str, script: Path, json_out: Path, env: dict[str, str], *, k6_binary: str,
           timeout_s: int, secrets: list[str] | None = None,
           on_tick: Callable[[float], None] | None = None) -> RunOutcome:
    """Execute k6 and block until it ends, is cancelled or exceeds ``timeout_s``."""
    for s in secrets or []:
        register_secret(s)
    exe = find_k6(k6_binary)
    if not exe:
        return RunOutcome(None, False, False, "", "k6 is not installed or not on PATH. See README for installation.")
    cmd = build_command(exe, script, json_out)
    full_env = {**{k: v for k, v in os.environ.items() if k not in ("LLM_API_KEY",)}, **env}
    kwargs: dict = {}
    if sys.platform == "win32":
        kwargs["creationflags"] = subprocess.CREATE_NEW_PROCESS_GROUP
    else:
        kwargs["start_new_session"] = True
    log.info("starting k6 run %s: %s", run_id, " ".join(cmd))
    try:
        proc = subprocess.Popen(cmd, env=full_env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                stdin=subprocess.DEVNULL, text=True, errors="replace", **kwargs)
    except OSError as exc:
        return RunOutcome(None, False, False, "", f"Could not start k6: {exc}")
    with _LOCK:
        _ACTIVE[run_id] = proc
    tail: deque[str] = deque(maxlen=200)

    def _drain():
        for line in proc.stdout:  # type: ignore[union-attr]
            tail.append(scrub(line.rstrip()))

    t = threading.Thread(target=_drain, daemon=True)
    t.start()
    start, timed_out = time.monotonic(), False
    try:
        while proc.poll() is None:
            elapsed = time.monotonic() - start
            if on_tick:
                try:
                    on_tick(elapsed)
                except Exception:  # progress reporting must never kill a run
                    log.exception("tick callback failed")
            if elapsed > timeout_s:
                timed_out = True
                _kill_tree(proc)
                break
            time.sleep(0.5)
        proc.wait(timeout=20)
    finally:
        t.join(timeout=5)
        with _LOCK:
            _ACTIVE.pop(run_id, None)
            cancelled = run_id in _CANCELLED
            _CANCELLED.discard(run_id)
    text = "\n".join(tail)
    err = None
    if timed_out:
        err = f"Execution exceeded the time limit of {timeout_s}s and was stopped."
    return RunOutcome(proc.returncode, cancelled, timed_out, text, err)


