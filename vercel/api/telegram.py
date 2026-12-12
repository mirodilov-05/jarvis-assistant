"""POST /api/telegram — вебхук бота. Telegram подписывает каждый запрос секретом (заголовок X-Telegram-Bot-Api-Secret-Token)."""
import hmac
import json
import os
import sys
from http.server import BaseHTTPRequestHandler

sys.path.insert(0, os.path.dirname(__file__))
import _jarvis as J  # noqa: E402


class handler(BaseHTTPRequestHandler):
    def do_POST(self):
        got = self.headers.get("X-Telegram-Bot-Api-Secret-Token", "")
        if not J.token() or not hmac.compare_digest(got, J.webhook_secret()):
            return self._reply(401, {"ok": False})
        try:
            update = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)) or b"{}")
            result = J.handle_update(update)
        except Exception as e:  # noqa: BLE001 — Telegram повторяет вебхук при ошибке; отвечаем 200, чтобы не зациклить
            result = f"error: {e.__class__.__name__}"
        print("update:", result)
        return self._reply(200, {"ok": True})

    def _reply(self, code, obj):
        body = json.dumps(obj).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)
