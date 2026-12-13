"""Stage 95: мини-приложение Джарвиса в Telegram (plugins/tg_miniapp.py, web/tg).

Проверяется: подпись Telegram initData (верная, поддельная, просроченная, чужой человек, пустая), что каждый
/api/* мини-приложения без подписи владельца получает 403, что у мини-приложения свой сервер только на 127.0.0.1
и только со своими адресами (основной сервер Джарвиса наружу не выходит), что по умолчанию оно выключено,
кнопка меню бота ставится и снимается, одобрение идёт только после показа, команда /app в боте.
Сеть, Telegram и cloudflared подменены; токен — выдуманный.
"""
import asyncio
import hashlib
import hmac
import importlib.util
import json
import sys
import time
import urllib.parse
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "prime" / "tests"))

import skill_sweep  # noqa: E402,F401
import core  # noqa: E402

FAILS: list[str] = []
TOKEN = "123456:TEST-not-a-real-token"
OWNER = 777


def check(name, ok, detail=""):
    print(("OK   " if ok else "FAIL ") + name + (f" — {detail}" if detail and not ok else ""), flush=True)
    if not ok:
        FAILS.append(name)


def sign(fields: dict, token: str = TOKEN) -> str:
    """initData так, как его подписывает Telegram."""
    check_str = "\n".join(f"{k}={v}" for k, v in sorted(fields.items()))
    secret = hmac.new(b"WebAppData", token.encode(), hashlib.sha256).digest()
    h = hmac.new(secret, check_str.encode(), hashlib.sha256).hexdigest()
    return urllib.parse.urlencode({**fields, "hash": h})


def run(coro):
    async def now_(fn, *a, **k):
        return fn(*a, **k)
    with mock.patch.object(asyncio, "to_thread", now_):
        try:
            coro.send(None)
        except StopIteration as e:
            return e.value
    raise RuntimeError("обработчик ждал чего-то внешнего")


def load():
    spec = importlib.util.spec_from_file_location("jarvis_plugin_tg_miniapp", ROOT / "plugins/tg_miniapp.py")
    m = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = m
    spec.loader.exec_module(m)
    return m


def main():
    ma = load()
    t_init_data(ma)
    t_server(ma)
    t_menu(ma)
    t_files()
    print("stage 95:", "OK" if not FAILS else f"FAIL ({len(FAILS)}): {FAILS}")
    return 1 if FAILS else 0


def t_init_data(ma):
    now = time.time()
    user = json.dumps({"id": OWNER, "first_name": "Владелец"}, ensure_ascii=False, separators=(",", ":"))
    good = sign({"auth_date": str(int(now)), "query_id": "AAE", "user": user, "signature": "abc"})
    ok, why, u = ma.check_init_data(good, TOKEN, OWNER, now)
    check("подпись Telegram: владелец проходит", ok and u.get("id") == OWNER, why)
    check("подпись Telegram: другой токен — отказ", not ma.check_init_data(good, "999:OTHER", OWNER, now)[0])
    forged = good.replace("%D0%92%D0%BB%D0%B0%D0%B4%D0%B5%D0%BB%D0%B5%D1%86", "Hacker")
    check("подпись Telegram: подменённые данные — отказ", forged != good and ma.check_init_data(forged, TOKEN, OWNER, now)[1] == "bad signature")
    old = sign({"auth_date": str(int(now - 2 * 24 * 3600)), "user": user})
    check("подпись Telegram: старше суток — отказ", ma.check_init_data(old, TOKEN, OWNER, now)[1] == "expired")
    other = sign({"auth_date": str(int(now)), "user": json.dumps({"id": 1})})
    check("подпись Telegram: верная, но не владелец — отказ", ma.check_init_data(other, TOKEN, OWNER, now)[1] == "not owner")
    check("пусто / без хэша / бот не привязан — отказ", not ma.check_init_data("", TOKEN, OWNER)[0]
          and ma.check_init_data("auth_date=1&user=x", TOKEN, OWNER)[1] == "no hash" and not ma.check_init_data(good, TOKEN, 0, now)[0]
          and not ma.check_init_data(good, "", OWNER, now)[0])


def t_server(ma):
    from aiohttp import web
    from aiohttp.test_utils import make_mocked_request
    app = ma.make_app()
    paths = sorted({(r.method, r.resource.canonical) for r in app.router.routes()})
    check("свой сервер — только адреса мини-приложения", {p for _m, p in paths} == {"/", "/app.js", "/app.css", "/sphere.js", "/api/home",
                                                                                   "/api/command", "/api/task", "/api/approval",
                                                                                   "/api/screen", "/api/pc", "/api/quick",
                                                                                   "/api/control", "/api/files", "/api/file", "/api/upload", "/cloud/update", "/cloud/siri"}, str(paths))
    src = (ROOT / "plugins/tg_miniapp.py").read_text(encoding="utf-8")
    check("свой сервер слушает только 127.0.0.1, туннель ведёт только на него", 'web.TCPSite(runner, "127.0.0.1", PORT)' in src
          and '"--url", f"http://127.0.0.1:{PORT}"' in src and "50778" not in src)
    mw = app.middlewares[0]

    async def inner(_r):
        return web.json_response({"ok": True})

    class Bot:
        @staticmethod
        def token():
            return TOKEN

        @staticmethod
        def owner_id():
            return OWNER
    now = time.time()
    good = sign({"auth_date": str(int(now)), "user": json.dumps({"id": OWNER})})
    with mock.patch.object(ma, "_bot", lambda: Bot):
        for path in ("/api/home", "/api/command", "/api/task", "/api/approval"):
            r = run(mw(make_mocked_request("POST", path, headers={}), inner))
            if r.status != 403:
                break
        check("без подписи каждый /api/* мини-приложения — 403", r.status == 403)
        r = run(mw(make_mocked_request("GET", "/api/home", headers={"X-Init-Data": sign({"auth_date": str(int(now)), "user": json.dumps({"id": 5})})}), inner))
        check("чужой человек с верной подписью — 403 «Нет доступа»", r.status == 403 and json.loads(r.text)["message"] == "Нет доступа")
        r = run(mw(make_mocked_request("GET", "/api/home", headers={"X-Init-Data": good}), inner))
        check("владелец с подписью — пропускается", r.status == 200)
        r = run(mw(make_mocked_request("GET", "/", headers={}), inner))
        check("сама страница открывается без данных (данные — только по подписи)", r.status == 200)

    import approvals
    calls = []
    with mock.patch.object(approvals, "show", lambda n: calls.append(("show", n)) or "превью"), \
            mock.patch.object(approvals, "approve", lambda n, by: calls.append(("approve", n, by)) or (True, "сделано")), \
            mock.patch.object(approvals, "reject", lambda n, by: calls.append(("reject", n, by)) or (True, "отклонено")):
        ma.approval(3, "approve")
    check("одобрение из Telegram: сначала показ, потом выполнение от имени владельца",
          calls[:2] == [("show", 3), ("approve", 3, "владелец (Telegram)")])
    check("неизвестное действие — отказ", ma.approval(3, "delete_all") == (False, "Неизвестное действие."))
    with mock.patch.dict(core.CONFIG, {"miniapp": {}}):
        check("по умолчанию мини-приложение выключено (ничего не открыто в интернет)", ma.enabled() is False and ma.manual_url() == "")
    with mock.patch.dict(core.CONFIG, {"miniapp": {"url": "http://insecure"}}):
        check("свой адрес принимается только https", ma.manual_url() == "")


def t_menu(ma):
    sent = []

    class Bot:
        @staticmethod
        def token():
            return TOKEN

        @staticmethod
        def owner_id():
            return OWNER

        @staticmethod
        def call(method, **kw):
            sent.append((method, kw))
    with mock.patch.object(ma, "_bot", lambda: Bot), mock.patch.object(core, "emit", lambda *a, **k: None):
        ma.set_url("https://abc-def.trycloudflare.com")
        check("адрес готов → кнопка меню бота открывает мини-приложение",
              sent and sent[0][0] == "setChatMenuButton" and sent[0][1]["menu_button"]["web_app"]["url"] == "https://abc-def.trycloudflare.com")
        check("и владельцу приходит кнопка «Открыть Джарвис»", any(m == "sendMessage" and k["chat_id"] == OWNER for m, k in sent))
        sent.clear()
        ma.stop()
        check("выключили → кнопка меню снова «команды», адреса нет", sent == [("setChatMenuButton", {"menu_button": {"type": "commands"}})]
              and ma.STATE["url"] == "")
    check("адрес туннеля распознаётся в выводе cloudflared",
          ma._URL_RX.search("2026 INF |  https://quiet-river-12ab.trycloudflare.com  |").group(0) == "https://quiet-river-12ab.trycloudflare.com")


def t_files():
    html = (ROOT / "web/tg/index.html").read_text(encoding="utf-8")
    js = (ROOT / "web/tg/app.js").read_text(encoding="utf-8")
    check("страница: официальный скрипт Telegram и сфера", "https://telegram.org/js/telegram-web-app.js" in html and "sphere.js" in html)
    check("страница: каждый запрос несёт initData", '"X-Init-Data": tg ? tg.initData : ""' in js)
    check("страница: одобрение — только после подтверждения", "confirmBox(`Одобрить" in js and 'action: "show"' in js)
    check("страница: текст экранируется", "const esc" in js and "innerHTML" in js and "${esc(i.title)}" in js)
    rb = (ROOT / "remote_bot.py").read_text(encoding="utf-8")
    check("бот: команда /app присылает кнопку мини-приложения", '"/app"' in rb and '"web_app": {"url": url}' in rb)
    check("cloudflared не попадает в git", "tools/cloudflared.exe" in (ROOT / ".gitignore").read_text(encoding="utf-8"))
    v4 = (ROOT / "web/v4/app.js").read_text(encoding="utf-8")
    check("окно: переключатель мини-приложения в «Подключениях»", '"/api/miniapp", "POST"' in v4 and 'data-act="miniapp"' in v4)


if __name__ == "__main__":
    sys.exit(main())
