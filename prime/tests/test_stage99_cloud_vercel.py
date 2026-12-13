"""Stage 99: облачный Джарвис на Vercel (vercel/) + связь с ноутбуком (cloud_link.py).

Облако: чужие сообщения игнорируются; ноутбук на связи — пересылка с подписью; ноутбук выключен — команда в очередь,
разговор — ответ ИИ; вебхук без секрета Telegram — 401; запрос ноутбука без подписи — 401; /app ведёт на ноутбук или
показывает «не в сети». Ноутбук: пересланное из облака принимается только с подписью и выполняется один раз;
бот в облачном режиме не опрашивает Telegram; кнопка мини-приложения — постоянный адрес облака.
Сеть, Telegram, Redis и ИИ подменены.
"""
import importlib.util
import io
import json
import os
import sys
import threading
import time
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "prime" / "tests"))

import skill_sweep  # noqa: E402,F401
import core  # noqa: E402

FAILS: list[str] = []
TOK = "123456:TEST-token"


def check(name, ok, detail=""):
    print(("OK   " if ok else "FAIL ") + name + (f" — {detail}" if detail and not ok else ""), flush=True)
    if not ok:
        FAILS.append(name)


def load(name):
    spec = importlib.util.spec_from_file_location(f"vercel_{name}", ROOT / "vercel" / "api" / f"{name}.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


class FakeRedis:
    def __init__(self):
        self.kv, self.lists = {}, {}

    def __call__(self, *cmd):
        op, *a = cmd
        if op == "GET":
            return self.kv.get(a[0])
        if op == "SET":
            self.kv[a[0]] = a[1]
            return "OK"
        if op == "RPUSH":
            self.lists.setdefault(a[0], []).append(a[1])
            return len(self.lists[a[0]])
        if op == "LTRIM":
            lst = self.lists.get(a[0], [])
            self.lists[a[0]] = lst[a[1]:] if a[2] == -1 else lst[a[1]:a[2] + 1]
            return "OK"
        if op == "LRANGE":
            lst = self.lists.get(a[0], [])
            return lst[a[1]:] if a[2] == -1 else lst[a[1]:a[2] + 1]
        if op == "DEL":
            self.lists.pop(a[0], None)
            return 1
        if op == "PING":
            return "PONG"
        raise AssertionError(op)


def msg(text, frm=42, uid=1, **extra):
    return {"update_id": uid, "message": {"message_id": uid, "from": {"id": frm}, "chat": {"id": frm, "type": "private"},
                                          "text": text, **extra}}


def cloud_side():
    os.environ.update(TELEGRAM_BOT_TOKEN=TOK, OWNER_ID="42", GROQ_API_KEY="gsk_test",
                      KV_REST_API_URL="https://kv.example", KV_REST_API_TOKEN="kv-test")
    J = load("_jarvis")
    sys.modules["_jarvis"] = J                      # обработчики делают import _jarvis
    import cloud_link as CL
    check("секрет вебхука и подпись одинаковы в облаке и на ноутбуке",
          J.webhook_secret() == CL.webhook_secret(TOK) and J.sign(b"x", "1") == CL.sign(b"x", "1", TOK))
    now = str(int(time.time()))
    check("подпись: верная проходит, старая (10 мин) и чужая — нет",
          CL.verify(b"body", now, J.sign(b"body", now), TOK) and not CL.verify(b"body", str(int(time.time()) - 600), J.sign(b"body", str(int(time.time()) - 600)), TOK)
          and not CL.verify(b"body", now, J.sign(b"body", now, "999:other"), TOK))

    R = FakeRedis()
    sent, posted = [], []

    def fake_tg(method, **p):
        sent.append((method, p))
        return {"file_path": "voice/1.oga", "file_size": 10} if method == "getFile" else {}

    def fake_http(url, data=None, headers=None, timeout=10):
        posted.append((url, data, headers or {}))
        if url.endswith("/cloud/update"):
            return (200 if "good-laptop" in url else 502), b'{"ok":true}'
        if "audio/transcriptions" in url:
            return 200, json.dumps({"text": "сколько будет 2+2"}).encode()
        return 200, b"OGG"

    def fake_post_json(url, obj, headers=None, timeout=10):
        posted.append((url, obj, headers or {}))
        if "groq.com" in url:
            return 200, {"choices": [{"message": {"content": "Четыре."}}]}
        return 200, {}

    with mock.patch.object(J, "redis", R), mock.patch.object(J, "tg", fake_tg), mock.patch.object(J, "http", fake_http), \
         mock.patch.object(J, "post_json", fake_post_json):
        check("чужой аккаунт — игнор, ни ответа, ни очереди", J.handle_update(msg("открой ютуб", frm=7)) == "ignored" and not sent and not R.lists)
        R.kv["jarvis:laptop"] = json.dumps({"url": "https://good-laptop.trycloudflare.com", "seen": time.time()})
        r = J.handle_update(msg("открой ютуб", uid=2))
        fwd = [p for p in posted if p[0].endswith("/cloud/update")][-1]
        check("ноутбук на связи — сообщение пересылается ему с подписью", r == "forwarded" and
              CL.verify(fwd[1], fwd[2]["X-Jarvis-Ts"], fwd[2]["X-Jarvis-Sig"], TOK) and json.loads(fwd[1])["update_id"] == 2)
        R.kv["jarvis:laptop"] = json.dumps({"url": "https://dead-laptop.trycloudflare.com", "seen": time.time()})
        sent.clear()
        r = J.handle_update(msg("открой ютуб", uid=3))
        check("туннель не отвечает — команда в очередь, владельцу понятно", r == "queued" and len(R.lists["jarvis:queue"]) == 1
              and "не в сети" in sent[-1][1]["text"])
        R.kv["jarvis:laptop"] = json.dumps({"url": "https://good-laptop.trycloudflare.com", "seen": time.time() - 3600})
        sent.clear()
        r = J.handle_update(msg("сколько будет 2+2", uid=4))
        check("ноутбук давно молчит, вопрос — отвечает ИИ из облака", r == "answered" and sent[-1][1]["text"] == "☁️ Четыре."
              and len(R.lists["jarvis:chat"]) == 2)
        r = J.handle_update(msg("", uid=5, caption="", document={"file_id": "f"}))
        check("файл без ноутбука — в очередь", r == "queued" and len(R.lists["jarvis:queue"]) == 2)
        sent.clear()
        J.handle_update(msg("/status", uid=6))
        check("/status — честно: ноутбук не в сети", "не в сети" in sent[-1][1]["text"])
        r = J.handle_update(msg("", uid=7, voice={"file_id": "v"}))
        check("голосовое без ноутбука — в текст через Groq, потом как обычно", r == "answered"
              and any(s[1].get("text", "").startswith("🎙") for s in sent) and any("audio/transcriptions" in p[0] for p in posted))
        check("очередь отдаётся ноутбуку один раз", len(J.queue_take()) == 2 and J.queue_take() == [])

        tel = load("telegram")
        h = tel.handler.__new__(tel.handler)
        out = []
        h._reply = lambda code, obj: out.append(code)
        body = json.dumps(msg("привет", uid=8)).encode()
        h.headers, h.rfile = {"X-Telegram-Bot-Api-Secret-Token": "wrong", "Content-Length": str(len(body))}, io.BytesIO(body)
        h.do_POST()
        h.headers, h.rfile = {"X-Telegram-Bot-Api-Secret-Token": J.webhook_secret(), "Content-Length": str(len(body))}, io.BytesIO(body)
        h.do_POST()
        check("вебхук без секрета Telegram — 401, с секретом — 200", out == [401, 200], str(out))

        ag = load("agent")
        a = ag.handler.__new__(ag.handler)
        res = []
        a._reply = lambda code, obj: res.append((code, obj))
        R.lists["jarvis:queue"] = [json.dumps(msg("громче", uid=9))]
        body = json.dumps({"action": "hello", "url": "https://new.trycloudflare.com", "name": "pc"}).encode()
        a.headers, a.rfile = {"Content-Length": str(len(body)), "X-Jarvis-Ts": now, "X-Jarvis-Sig": "bad"}, io.BytesIO(body)
        a.do_POST()
        a.headers, a.rfile = {"Content-Length": str(len(body)), "X-Jarvis-Ts": now, "X-Jarvis-Sig": CL.sign(body, now, TOK)}, io.BytesIO(body)
        a.do_POST()
        check("пульс ноутбука: без подписи 401; с подписью — адрес сохранён, очередь выдана",
              res[0][0] == 401 and res[1][0] == 200 and res[1][1]["queue"][0]["update_id"] == 9 and J.laptop()["url"] == "https://new.trycloudflare.com")

        ap = load("open")
        p = ap.handler.__new__(ap.handler)
        got = {}
        p.send_response = lambda code: got.update(code=code)
        p.send_header = lambda k, v: got.update({k: v})
        p.end_headers = lambda: None
        p.wfile = io.BytesIO()
        p.do_GET()
        online = got.get("code") == 302 and got.get("Location") == "https://new.trycloudflare.com/"
        R.kv["jarvis:laptop"] = json.dumps({"url": "https://new.trycloudflare.com", "seen": time.time() - 7200})
        got.clear(); p.wfile = io.BytesIO()
        p.do_GET()
        check("/app: ноутбук на связи — переход на него, нет — страница «не в сети»",
              online and got.get("code") == 200 and "не в сети" in p.wfile.getvalue().decode())
    check("команды для ноутбука узнаются, разговор — нет",
          all(J.LAPTOP_CMD.search(t) for t in ("открой ютуб", "Джарвис, громче", "скинь файл отчёт", "выключи компьютер"))
          and not any(J.LAPTOP_CMD.search(t) for t in ("как дела", "что такое фотосинтез", "переведи hello")))


def blob_side():
    """То же хранилище на Vercel Blob (подменённый пакет vercel.blob.sync): лэптоп, очередь, память разговора."""
    import types
    J = load("_jarvis")
    files: dict[str, bytes] = {}

    class NotFound(Exception):
        pass
    NotFound.__name__ = "BlobNotFoundError"
    sync = types.SimpleNamespace(
        put_blob=lambda path, data, access="private", allow_overwrite=False, content_type="": (
            (_ for _ in ()).throw(RuntimeError("exists")) if path in files and not allow_overwrite else files.__setitem__(path, data)),
        get_blob=lambda path, access="private": types.SimpleNamespace(body=files[path]) if path in files else (_ for _ in ()).throw(NotFound()),
        query_blobs=lambda prefix="": [types.SimpleNamespace(pathname=k) for k in list(files) if k.startswith(prefix)],
        delete_blob=lambda target: [files.pop(t, None) for t in ([target] if isinstance(target, str) else target)])
    vercel_mod, blob_mod = types.ModuleType("vercel"), types.ModuleType("vercel.blob")
    blob_mod.sync = sync
    vercel_mod.blob = blob_mod
    env = {k: v for k, v in os.environ.items() if not k.startswith(("KV_", "UPSTASH_"))}
    env.update(BLOB_READ_WRITE_TOKEN="vercel_blob_rw_test", TELEGRAM_BOT_TOKEN=TOK, OWNER_ID="42")
    with mock.patch.dict(sys.modules, {"vercel": vercel_mod, "vercel.blob": blob_mod, "vercel.blob.sync": sync}), \
         mock.patch.dict(os.environ, env, clear=True):
        check("без Upstash, с Blob — хранилище Blob", J.backend() == "blob" and J.store_ping())
        check("лэптоп не на связи, пока не было пульса", J.laptop()["online"] is False)
        J.set_laptop("https://t.trycloudflare.com", "pc")
        J.set_laptop("https://t2.trycloudflare.com", "pc")              # перезапись того же файла
        check("пульс записан и перезаписывается", J.laptop()["url"] == "https://t2.trycloudflare.com" and J.laptop()["online"])
        for i in range(3):
            J.queue_add(msg(f"команда {i}", uid=100 + i))
            time.sleep(0.002)
        got = J.queue_take()
        check("очередь в Blob: порядок сохранён, выдаётся один раз",
              [u["update_id"] for u in got] == [100, 101, 102] and J.queue_take() == [], got)
        for i in range(J.HISTORY + 5):
            J.remember("user", f"реплика {i}")
            time.sleep(0.002)
        h = J.history()
        check("память разговора в Blob — последние HISTORY реплик", len(h) == J.HISTORY and h[-1]["content"] == f"реплика {J.HISTORY + 4}"
              and len([k for k in files if k.startswith("jarvis/chat/")]) == J.HISTORY)
    with mock.patch.dict(os.environ, {k: v for k, v in os.environ.items() if not k.startswith(("KV_", "UPSTASH_", "BLOB_"))}, clear=True):
        check("нет ни Upstash, ни Blob — честно «нет хранилища»", J.backend() == "" and J.laptop()["online"] is False)


def laptop_side():
    core.load_plugins()
    import cloud_link as CL
    import remote_bot as RB
    mini = sys.modules["jarvis_plugin_tg_miniapp"]
    with mock.patch.object(RB, "token", lambda: TOK), mock.patch.object(core, "setting",
            lambda sec, key, default=None: "https://my-jarvis.vercel.app" if (sec, key) == ("cloud_bot", "url") else default):
        check("адрес облака из настроек → облачный режим", CL.active() and CL.url() == "https://my-jarvis.vercel.app")
        app = mini.make_app()
        h = next(r.handler for r in app.router.routes() if r.resource.canonical == "/cloud/update")
        ran = []

        class Req:
            def __init__(self, body, ts, sig): self._b, self.headers = body, {"X-Jarvis-Ts": ts, "X-Jarvis-Sig": sig}
            async def read(self): return self._b

        def drive(coro):
            try:
                coro.send(None)
            except StopIteration as stop:
                return stop.value
        body = json.dumps(msg("громче", uid=777)).encode()
        ts = str(int(time.time()))
        with mock.patch.object(RB, "safe_dispatch", lambda u: ran.append(u["update_id"])), \
             mock.patch.object(threading.Thread, "start", lambda self: self.run()):
            bad = drive(h(Req(body, ts, "nope")))
            ok1 = drive(h(Req(body, ts, CL.sign(body, ts, TOK))))
            ok2 = drive(h(Req(body, ts, CL.sign(body, ts, TOK))))      # Telegram повторил вебхук
        check("пересланное облаком: без подписи 401, с подписью выполняется ровно один раз",
              bad.status == 401 and ok1.status == 200 and ok2.status == 200 and ran == [777], str(ran))

        calls = []
        with mock.patch.object(RB, "call", lambda m, **kw: calls.append((m, kw)) or {}):
            mini.STATE.pop("menu", None)
            mini.menu("https://tunnel-1.trycloudflare.com")
            mini.menu("https://tunnel-2.trycloudflare.com")
        btn = [c for c in calls if c[0] == "setChatMenuButton"]
        check("кнопка мини-приложения — постоянный адрес облака, без повторных сообщений",
              len(btn) == 1 and btn[0][1]["menu_button"]["web_app"]["url"] == "https://my-jarvis.vercel.app/app"
              and not any(c[0] == "sendMessage" for c in calls))

        stop = threading.Event()
        done = []
        u = msg("пауза", uid=900)

        def dispatch(x):
            done.append(x["update_id"])
            stop.set()
        with mock.patch.object(CL, "set_webhook", lambda: CL.STATE.update(webhook=True)), \
             mock.patch.object(CL, "hello", lambda http=None: [u, u]), mock.patch.dict(sys.modules, {"jarvis_plugin_tg_miniapp": None}):
            CL.run(dispatch, stop)
        check("очередь из облака выполняется, дубликат — нет", done == [900], str(done))

        seen = []
        with mock.patch.object(RB, "call", lambda m, **kw: seen.append(m) or {"username": "b"}), \
             mock.patch.object(CL, "run", lambda d, s: seen.append("cloud.run")):
            RB._stop.clear()
            RB._loop()
        check("облачный режим: бот не опрашивает Telegram (getUpdates)", "cloud.run" in seen and "getUpdates" not in seen, str(seen))

    seen = []

    def fake_call(m, **kw):
        seen.append(m)
        if m == "getUpdates":
            RB._stop.set()
            return []
        return {"username": "b"}
    with mock.patch.object(RB, "call", fake_call), mock.patch.object(RB, "token", lambda: TOK):
        RB._stop.clear()
        RB._loop()
    check("без облака: снимается вебхук, потом обычный опрос", seen[:3] == ["getMe", "deleteWebhook", "getUpdates"], str(seen))


def main():
    cloud_side()
    blob_side()
    laptop_side()
    print("stage 99:", "FAIL" if FAILS else "OK")
    sys.exit(1 if FAILS else 0)


if __name__ == "__main__":
    main()
