"""GET /app (файл open.py: имя app.py Vercel считает главным приложением) — постоянная ссылка мини-приложения: ноутбук на связи — переход на него (данные Telegram в #… сохраняются),
нет — страница «ноутбук не в сети»."""
import html
import json
import os
import sys
from http.server import BaseHTTPRequestHandler

sys.path.insert(0, os.path.dirname(__file__))
import _jarvis as J  # noqa: E402

OFFLINE = """<!doctype html><html lang="ru"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Джарвис</title><script src="https://telegram.org/js/telegram-web-app.js"></script>
<style>body{margin:0;font:16px/1.5 -apple-system,Segoe UI,Roboto,sans-serif;background:var(--tg-theme-bg-color,#0f1115);color:var(--tg-theme-text-color,#ececee);
display:flex;min-height:100vh;align-items:center;justify-content:center;text-align:center;padding:24px;box-sizing:border-box}
.s{color:var(--tg-theme-hint-color,#8a8d95);font-size:14px}</style></head>
<body><div><div style="font-size:44px">💤</div><h2>Ноутбук не в сети</h2>
<p class="s">Последний раз на связи: {when}.<br>Экран, управление и файлы появятся, когда он включится.<br>
Пишите боту — отвечу из облака, а команды для компьютера выполню позже.</p></div>
<script>window.Telegram&&Telegram.WebApp&&Telegram.WebApp.ready()</script></body></html>"""


class handler(BaseHTTPRequestHandler):
    def do_GET(self):
        lap = J.laptop()
        if lap["online"]:
            self.send_response(302)
            self.send_header("Location", lap["url"].rstrip("/") + "/")
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            return
        body = OFFLINE.replace("{when}", html.escape(J.ago(float(lap.get("seen") or 0)))).encode()
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)
