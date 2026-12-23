#!/usr/bin/env python3
"""Zero-dependency HTTP demo server for SolScope V0.1.

Serves the web dashboard and live /api/analyze endpoint on http://127.0.0.1:8787
with a short 30-second in-memory cache so repeated lookups during demos are snappy.
"""

from __future__ import annotations

import json
import sys
import time
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

from analyzer import analyze_token  # noqa: E402

INDEX_PATH = HERE / "index.html"
CACHE_TTL_SEC = 30
_CACHE: dict[str, tuple[float, dict[str, Any]]] = {}


class SolScopeHandler(BaseHTTPRequestHandler):
    def _send_json(self, status: int, payload: dict[str, Any]) -> None:
        raw = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(raw)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(raw)

    def do_GET(self) -> None:
        parsed = urllib.parse.urlparse(self.path)
        if parsed.path in ("/", "/index.html"):
            html = INDEX_PATH.read_bytes()
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(html)))
            self.end_headers()
            self.wfile.write(html)
            return

        if parsed.path == "/api/health":
            self._send_json(200, {"ok": True, "service": "SolScope", "version": "0.1.0"})
            return

        if parsed.path == "/api/analyze":
            qs = urllib.parse.parse_qs(parsed.query)
            q = (qs.get("q") or [""])[0].strip()
            if not q:
                self._send_json(400, {"error": "Missing query parameter ?q=<symbol_or_mint>"})
                return
            key = q.lower()
            now = time.time()
            cached = _CACHE.get(key)
            if cached and (now - cached[0]) < CACHE_TTL_SEC:
                data = dict(cached[1])
                data["cached"] = True
                self._send_json(200, data)
                return
            try:
                data = analyze_token(q)
                data["cached"] = False
                _CACHE[key] = (now, data)
                self._send_json(200, data)
            except Exception as e:
                self._send_json(502, {"error": str(e)})
            return

        self._send_json(404, {"error": "Not found"})

    def log_message(self, fmt: str, *args: Any) -> None:
        print(f"[SolScope] {self.address_string()} - {fmt % args}", flush=True)


def main() -> int:
    host = "127.0.0.1"
    port = 8787
    server = ThreadingHTTPServer((host, port), SolScopeHandler)
    print(f"SolScope V0.1 dashboard running at http://{host}:{port}", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nShutting down SolScope server.")
    finally:
        server.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
