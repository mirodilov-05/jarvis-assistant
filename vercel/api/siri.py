"""POST /api/siri — быстрая команда «Джарвис» на iPhone: {"text": "…"} → {"reply": "…"} (Siri произносит ответ).
Заголовок Authorization: Bearer <ключ Siri> — ключ показан в окне Джарвиса (Настройки → iPhone и Siri)."""
import hmac
import json
import os
import sys
from http.server import BaseHTTPRequestHandler

sys.path.insert(0, os.path.dirname(__file__))
import _jarvis as J  # noqa: E402


class handler(BaseHTTPRequestHandler):
    def do_POST(self):
        got = (self.headers.get("Authorization") or "").removeprefix("Bearer ").strip()
        if not J.token() or not got or not hmac.compare_digest(got, J.siri_key()):
            return self._reply(401, {"reply": "Ключ Siri не подошёл. Скопируйте его заново в окне Джарвиса."})
        try:
            body = json.loads(self.rfile.read(min(int(self.headers.get("Content-Length") or 0), 20000)) or b"{}")
            text = str(body.get("text") or "")[:1000]
            reply = J.handle_siri(text)
        except Exception as e:  # noqa: BLE001
            reply = f"Не получилось: {e.__class__.__name__}"
        return self._reply(200, {"reply": reply})

    def _reply(self, code, obj):
        body = json.dumps(obj, ensure_ascii=False).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)
