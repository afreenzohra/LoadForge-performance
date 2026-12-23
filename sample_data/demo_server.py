"""Tiny local target for trying LoadForge safely (no third party is ever hit).

    python sample_data/demo_server.py          # http://127.0.0.1:9000
    (start LoadForge with ALLOW_PRIVATE_TARGETS=true to test localhost)

Endpoints: /health (fast) | /slow (80-400 ms) | /flaky (~15% HTTP 500) | /items (GET/POST)
           /openapi.json (spec describing the above)
"""
import json
import random
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

SPEC = Path(__file__).with_name("demo_openapi.json")


class H(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def send(self, code, obj):
        body = json.dumps(obj).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        p = self.path.split("?")[0]
        if p == "/health":
            self.send(200, {"status": "ok"})
        elif p == "/slow":
            time.sleep(random.uniform(0.08, 0.4))
            self.send(200, {"slow": True})
        elif p == "/flaky":
            self.send(500 if random.random() < 0.15 else 200, {"flaky": True})
        elif p.startswith("/items"):
            self.send(200, [{"id": 1, "name": "widget"}])
        elif p == "/openapi.json":
            self.send(200, json.loads(SPEC.read_text()))
        else:
            self.send(404, {"error": "not found"})

    def do_POST(self):
        n = int(self.headers.get("Content-Length", 0))
        try:
            data = json.loads(self.rfile.read(n) or b"{}")
        except ValueError:
            return self.send(400, {"error": "invalid json"})
        self.send(201, {"id": 2, **data})


if __name__ == "__main__":
    print("Demo target on http://127.0.0.1:9000")
    ThreadingHTTPServer(("127.0.0.1", 9000), H).serve_forever()
