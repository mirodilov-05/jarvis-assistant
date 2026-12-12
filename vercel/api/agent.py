"""POST /api/agent — ноутбук на связи: адрес его туннеля + забрать команды, пришедшие, пока он был выключен.
Подпись запроса — HMAC от ключа, выведенного из токена бота (его знают только Vercel и ноутбук)."""
import json
import os
import sys
from http.server import BaseHTTPRequestHandler

sys.path.insert(0, os.path.dirname(__file__))
import _jarvis as J  # noqa: E402


class handler(BaseHTTPRequestHandler):
    def do_POST(self):
        body = self.rfile.read(int(self.headers.get("Content-Length") or 0))
        if not J.token() or not J.verify(body, self.headers.get("X-Jarvis-Ts", ""), self.headers.get("X-Jarvis-Sig", "")):
            return self._reply(401, {"ok": False, "message": "подпись не подошла"})
        try:
            d = json.loads(body or b"{}")
            if d.get("action") == "hello":
                url = str(d.get("url") or "")
                if url and not url.startswith("https://"):
                    return self._reply(400, {"ok": False, "message": "нужен https-адрес"})
                J.set_laptop(url, str(d.get("name") or ""))
                return self._reply(200, {"ok": True, "queue": J.queue_take()})
            if d.get("action") == "bye":
                J.set_laptop("", str(d.get("name") or ""))
                return self._reply(200, {"ok": True})
        except Exception as e:  # noqa: BLE001
            return self._reply(500, {"ok": False, "message": str(e)[:200]})
        return self._reply(400, {"ok": False, "message": "неизвестное действие"})

    def _reply(self, code, obj):
        body = json.dumps(obj, ensure_ascii=False).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)
