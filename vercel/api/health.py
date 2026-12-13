"""GET /api/health — что настроено (без значений): помогает при первой настройке."""
import json
import os
import sys
from http.server import BaseHTTPRequestHandler

sys.path.insert(0, os.path.dirname(__file__))
import _jarvis as J  # noqa: E402


class handler(BaseHTTPRequestHandler):
    def do_GET(self):
        try:
            store = J.store_ping()
        except Exception:  # noqa: BLE001
            store = False
        obj = {"ok": True, "bot_token": bool(J.token()), "owner_id": bool(J.owner()), "storage": store, "storage_kind": J.backend(),
               "ai": bool(J.env("GROQ_API_KEY") or J.env("GEMINI_API_KEY")), "laptop_online": J.laptop()["online"] if store else False}
        body = json.dumps(obj).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)
