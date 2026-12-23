"""Real k6 runs against a local test server. Skipped automatically if k6 is not installed."""
import time

import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.performance.k6_runner import find_k6

pytestmark = [pytest.mark.integration, pytest.mark.skipif(find_k6() is None, reason="k6 not installed")]


@pytest.fixture(scope="module")
def client():
    with TestClient(app) as c:
        yield c


def wait_done(client, run_id, timeout=90):
    end = time.time() + timeout
    while time.time() < end:
        r = client.get(f"/api/tests/{run_id}").json()
        if r["status"] in ("completed", "failed", "cancelled"):
            return r
        time.sleep(1)
    raise AssertionError("run did not finish")


def cfg(url, **kw):
    base = {"app_name": "IT", "target_url": url, "profile": "smoke", "vus": 2, "duration_s": 4, "think_time_s": 0.2,
            "thresholds": {"p95_ms": 2000, "p99_ms": 3000, "error_rate_pct": 5}}
    base.update(kw)
    return base


def test_real_run_collects_real_metrics(client, local_server):
    r = client.post("/api/tests", json=cfg(local_server + "/ok"))
    assert r.status_code == 201, r.text
    run = wait_done(client, r.json()["id"])
    assert run["status"] == "completed", run["error_message"]
    s = run["analysis"]["summary"]
    assert s["total_requests"] > 5 and s["p95_ms"] > 0 and s["error_pct"] == 0
    assert run["analysis"]["status_codes"].get("200") == s["total_requests"]
    assert run["analysis"]["thresholds_passed"] is True
    for fmt, magic in (("pdf", b"%PDF"), ("csv", b"\xef\xbb\xbf"), ("json", b"{")):
        rep = client.get(f"/api/tests/{run['id']}/report?format={fmt}")
        assert rep.status_code == 200 and rep.content.startswith(magic)


def test_5xx_detected_and_thresholds_fail(client, local_server):
    run = wait_done(client, client.post("/api/tests", json=cfg(local_server + "/err")).json()["id"])
    assert run["status"] == "completed"  # k6 exit 99 is still a valid result
    a = run["analysis"]
    assert a["summary"]["http_5xx"] > 0 and a["summary"]["error_pct"] == 100
    assert a["thresholds_passed"] is False
    assert any(f["type"] == "http_5xx" for f in a["findings"])


def test_auth_token_used_but_never_stored(client, local_server):
    body = cfg(local_server + "/auth", auth={"type": "bearer", "token": "s3cret-token-value"})
    run = wait_done(client, client.post("/api/tests", json=body).json()["id"])
    assert run["analysis"]["status_codes"].get("200")  # token was really sent
    dump = client.get(f"/api/tests/{run['id']}").text + client.get(f"/api/tests/{run['id']}/script").text
    dump += client.get(f"/api/tests/{run['id']}/report?format=json").text + client.get(f"/api/tests/{run['id']}/report?format=csv").text
    assert "s3cret-token-value" not in dump


def test_multi_endpoint_post(client, local_server):
    body = cfg(local_server, endpoints=[
        {"name": "list", "method": "GET", "path": "/ok"},
        {"name": "create", "method": "POST", "path": "/post", "body": '{"a":1}', "headers": {"Content-Type": "application/json"}, "expected_status": 201},
        {"name": "missing", "method": "GET", "path": "/missing", "expected_status": 404}])
    run = wait_done(client, client.post("/api/tests", json=body).json()["id"])
    names = {e["name"]: e for e in run["analysis"]["endpoints"]}
    assert set(names) == {"list", "create", "missing"}
    assert names["create"]["status_counts"].get("201") and names["missing"]["error_pct"] == 0


def test_cancellation(client, local_server):
    r = client.post("/api/tests", json=cfg(local_server + "/ok", duration_s=60, vus=2)).json()
    time.sleep(4)
    assert client.post(f"/api/tests/{r['id']}/cancel").status_code == 200
    run = wait_done(client, r["id"], timeout=30)
    assert run["status"] == "cancelled"


def test_websocket(client):
    import asyncio, threading, websockets

    async def echo(ws):
        async for m in ws:
            await ws.send(m)

    loop = asyncio.new_event_loop()
    started = threading.Event()
    holder = {}

    def serve():
        async def main():
            async with websockets.serve(echo, "127.0.0.1", 0) as srv:
                holder["port"] = srv.sockets[0].getsockname()[1]
                started.set()
                await asyncio.Event().wait()
        asyncio.set_event_loop(loop)
        try:
            loop.run_until_complete(main())
        except RuntimeError:
            pass

    threading.Thread(target=serve, daemon=True).start()
    started.wait(5)
    body = cfg(f"ws://127.0.0.1:{holder['port']}/", app_type="websocket", ws_messages=["hello", "world"], think_time_s=0.2)
    run = wait_done(client, client.post("/api/tests", json=body).json()["id"])
    loop.call_soon_threadsafe(loop.stop)
    assert run["status"] == "completed", run["error_message"]
    ws = run["analysis"]["websocket"]
    assert ws["sessions"] > 0 and ws["messages_received"] > 0 and ws["message_rtt_ms"]["p95_ms"] is not None


def test_body_check_detects_200_with_failure(client, local_server):
    ok = wait_done(client, client.post("/api/tests", json=cfg(local_server + "/ok", body_must_contain='"ok": true')).json()["id"])
    bad = wait_done(client, client.post("/api/tests", json=cfg(local_server + "/ok", body_must_contain="NOT-THERE")).json()["id"])
    chk = lambda r: {c["name"]: c["pass_pct"] for c in r["analysis"]["checks"]}  # noqa: E731
    assert chk(ok)["body contains expected text"] == 100 and chk(bad)["body contains expected text"] == 0
    assert bad["analysis"]["thresholds_passed"] is False and bad["analysis"]["summary"]["error_pct"] == 0
