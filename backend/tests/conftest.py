import json
import os
import tempfile
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

_TMP = Path(tempfile.mkdtemp(prefix="loadforge_tests_"))
os.environ.update({
    "DATABASE_URL": f"sqlite:///{(_TMP / 'test.db').as_posix()}",
    "SCRIPTS_DIR": str(_TMP / "scripts"), "REPORTS_DIR": str(_TMP / "reports"),
    "ALLOW_PRIVATE_TARGETS": "true", "LLM_API_KEY": "", "MAX_DURATION_SECONDS": "300",
})
(_TMP / "scripts").mkdir(); (_TMP / "reports").mkdir()

import pytest  # noqa: E402

from app.core.config import get_settings  # noqa: E402
from app.database.db import init_db  # noqa: E402


@pytest.fixture(scope="session", autouse=True)
def _db():
    get_settings()
    init_db()


@pytest.fixture
def settings():
    return get_settings()


@pytest.fixture
def base_config():
    return {"app_name": "Demo", "target_url": "http://127.0.0.1:9/health", "app_type": "rest_api", "method": "GET",
            "profile": "load", "vus": 5, "duration_s": 10, "ramp_up_s": 5}


class _Handler(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def _send(self, code, body=b"{}", ctype="application/json"):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if self.path.startswith("/ok"):
            self._send(200, b'{"ok": true}')
        elif self.path.startswith("/err"):
            self._send(500, b'{"error": "boom"}')
        elif self.path.startswith("/missing"):
            self._send(404, b"{}")
        elif self.path.startswith("/auth"):
            ok = self.headers.get("Authorization") == "Bearer s3cret-token-value"
            self._send(200 if ok else 401, b"{}")
        else:
            self._send(200, b"<html>hi</html>", "text/html")

    def do_POST(self):
        n = int(self.headers.get("Content-Length", 0))
        data = self.rfile.read(n)
        try:
            json.loads(data)
            self._send(201, b'{"created": true}')
        except ValueError:
            self._send(400)


@pytest.fixture(scope="session")
def local_server():
    srv = ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{srv.server_address[1]}"
    srv.shutdown()
