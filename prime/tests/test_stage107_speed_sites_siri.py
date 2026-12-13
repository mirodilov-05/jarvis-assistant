"""Stage 107: быстрее (модель на лимите не зовётся 10 минут), любой сайт по имени, Siri с iPhone.

Скорость: после 429 модель пропускается, ответ сразу от следующей; если на лимите все — пробуется первая.
Сайты: адрес открывается сразу; известный и выученный — без поиска; найденный официальный — запоминается; не нашлось —
поиск в браузере (не «не нашёл»); «открой <программа/файл/окно>» сайтом не перехватывается.
Siri: облако без ключа — 401; ноутбук на связи — ответ ноутбука (подпись проверяется на ноутбуке); выключен — команды
в очередь, вопросы — ИИ облака; ключ Siri одинаков в облаке и на ноутбуке.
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


class R:
    def __init__(self, code, data=None):
        self.status_code, self._d, self.headers, self.text = code, data or {}, {}, json.dumps(data or {})

    def json(self):
        return self._d


def speed():
    import cloud
    cloud._COOL.clear()
    calls = []

    def post(url, headers=None, json=None, timeout=None):
        calls.append(json["model"])
        return R(429, {"error": "rate"}) if json["model"] == "m1" else R(200, {"choices": [{"message": {"content": "ок"}}]})
    with mock.patch.object(cloud, "_providers", lambda vision, prefer: [("gemini", "g", "m1"), ("groq", "q", "m2")]), \
         mock.patch.object(cloud, "key", lambda n: "k"), mock.patch.object(cloud._http, "post", post):
        cloud.chat([{"role": "user", "content": "привет"}])
        first = list(calls)
        calls.clear()
        cloud.chat([{"role": "user", "content": "ещё"}])
        second = list(calls)
        cloud._COOL["groq/m2"] = time.time() + 600
        calls.clear()
        try:
            cloud.chat([{"role": "user", "content": "все на лимите"}])
        except Exception:  # noqa: BLE001
            pass
        third = list(calls)
    check("модель на лимите (429) пропускается 10 минут — ответ сразу от следующей", first == ["m1", "m2"] and second == ["m2"], (first, second))
    check("если на лимите все — всё равно пробуется первая (без молчания)", third == ["m1"], third)
    cloud._COOL.clear()


def sites():
    w = sys.modules["jarvis_plugin_web_any"]
    opened = []
    with mock.patch.object(w, "_open", lambda url: opened.append(url)), mock.patch.object(w, "LEARNED", Path(os.environ["TEMP"]) / "jv107_sites.json"):
        if w.LEARNED.exists():
            w.LEARNED.unlink()
        r = core.route("открой hh.uz", "ru", "текст", core.CONFIG)
        check("адрес открывается сразу", opened[-1] == "https://hh.uz" and "hh.uz" in r, (opened, r))
        with mock.patch.object(w, "find_official", lambda n, http=None: (_ for _ in ()).throw(AssertionError("поиск не нужен"))):
            r = core.route("открой сайт кинопоиск", "ru", "текст", core.CONFIG)
        check("известный сайт — без поиска", opened[-1] == "https://www.kinopoisk.ru", (opened[-1], r))
        with mock.patch.object(w, "find_official", lambda n, http=None: "https://tuit.uz"):
            r = core.route("открой сайт ташкентского университета информационных технологий", "ru", "текст", core.CONFIG)
        check("найденный официальный сайт открыт и запомнен", opened[-1] == "https://tuit.uz" and "запомнил" in r
              and w.known("ташкентского университета информационных технологий") == "https://tuit.uz", r)
        with mock.patch.object(w, "find_official", lambda n, http=None: (_ for _ in ()).throw(AssertionError("уже выучен"))):
            core.route("открой сайт ташкентского университета информационных технологий", "ru", "текст", core.CONFIG)
        check("второй раз — из выученного, без поиска", opened[-1] == "https://tuit.uz")
        with mock.patch.object(w, "find_official", lambda n, http=None: ""):
            r = core.route("открой сайт госуслуги узбекистана", "ru", "текст", core.CONFIG)
        check("«открой сайт …» не нашлось — открыт поиск, а не «не нашёл»", "yandex.ru/search" in opened[-1] and "открыл поиск" in r, (opened[-1], r))
        with mock.patch.object(w, "find_official", lambda n, http=None: "https://my.gov.uz"):
            r = core.route("открой госуслуги узбекистана", "ru", "текст", core.CONFIG)
        check("«открой <нет такой программы>» — открыт её сайт вместо «не нашёл программу»", opened[-1] == "https://my.gov.uz"
              and "нет — открыл её сайт" in r, (opened[-1], r))
        with mock.patch.object(w, "find_official", lambda n, http=None: threading.Event().wait(3) or "https://slow.example"), mock.patch.object(w, "FIND_LIMIT", 0.5):
            t0 = time.time()
            r = core.route("открой сайт очень медленный сайт", "ru", "текст", core.CONFIG)
        check("поиск не дольше предела — дальше сразу поиск в браузере", time.time() - t0 < 2.5 and "yandex.ru/search" in opened[-1], round(time.time() - t0, 1))
        n0 = len(opened)
        for t in ("открой калькулятор", "открой папку загрузки", "открой настройки звука", "открой первое видео", "открой файл отчёт"):
            core.route(t, "ru", "текст", core.CONFIG)
        check("программы, папки, настройки, файлы — сайтом не перехватываются", len(opened) == n0, opened[n0:])
        r = core.route("забудь сайт ташкентского университета информационных технологий", "ru", "текст", core.CONFIG)
        check("«забудь сайт» убирает выученный адрес", "Забыл" in r and not w.known("ташкентского университета информационных технологий"), r)


def siri():
    os.environ.update(TELEGRAM_BOT_TOKEN=TOK, OWNER_ID="42", KV_REST_API_URL="https://kv.example", KV_REST_API_TOKEN="kv")
    J = load("_jarvis")
    sys.modules["_jarvis"] = J
    import cloud_link as CL
    check("ключ Siri одинаков в облаке и на ноутбуке, и он не равен ключу подписи", J.siri_key() == CL.siri_key(TOK) and len(J.siri_key()) == 32
          and J.siri_key() != CL.webhook_secret(TOK)[:32])
    sv = load("siri")
    h = sv.handler.__new__(sv.handler)
    out = []
    h._reply = lambda code, obj: out.append((code, obj))
    body = json.dumps({"text": "открой ютуб"}).encode()
    h.headers, h.rfile = {"Authorization": "Bearer wrong", "Content-Length": str(len(body))}, io.BytesIO(body)
    h.do_POST()
    check("без ключа — 401", out[-1][0] == 401)
    asked = []
    with mock.patch.object(J, "laptop", lambda: {"online": True, "url": "https://t.trycloudflare.com"}), \
         mock.patch.object(J, "http", lambda url, data=None, headers=None, timeout=10: asked.append((url, data, headers)) or (200, json.dumps({"reply": "Открыл YouTube."}).encode())):
        h.headers, h.rfile = {"Authorization": f"Bearer {J.siri_key()}", "Content-Length": str(len(body))}, io.BytesIO(body)
        h.do_POST()
    url, data, hdr = asked[-1]
    check("ноутбук на связи — выполняет он, подпись верная, Siri получает его ответ",
          out[-1] == (200, {"reply": "Открыл YouTube."}) and url.endswith("/cloud/siri") and CL.verify(data, hdr["X-Jarvis-Ts"], hdr["X-Jarvis-Sig"], TOK), out[-1])
    q = []
    with mock.patch.object(J, "laptop", lambda: {"online": False}), mock.patch.object(J, "queue_add", lambda u: q.append(u)), \
         mock.patch.object(J, "ai", lambda text, hist: "Небо голубое из-за рассеяния света."), mock.patch.object(J, "history", lambda: []), \
         mock.patch.object(J, "remember", lambda *a: None):
        r1 = J.handle_siri("открой ютуб")
        r2 = J.handle_siri("почему небо голубое")
    check("ноутбук выключен: команда — в очередь, вопрос — ответ облака", "включится" in r1 and q and q[0]["message"]["text"] == "открой ютуб"
          and r2.startswith("Небо"), (r1, r2))

    core.load_plugins()
    import remote_bot
    mini = sys.modules["jarvis_plugin_tg_miniapp"]
    with mock.patch.object(remote_bot, "token", lambda: TOK), \
         mock.patch.object(core, "setting", lambda sec, key, default=None: "https://my-jarvis.vercel.app" if (sec, key) == ("cloud_bot", "url") else default), \
         mock.patch.object(core, "process", lambda text, lang, source: f"сделал: {text} ({source})"):
        app = mini.make_app()
        hnd = next(r.handler for r in app.router.routes() if r.resource.canonical == "/cloud/siri")

        class Req:
            def __init__(self, b, ts, sig): self._b, self.headers = b, {"X-Jarvis-Ts": ts, "X-Jarvis-Sig": sig}
            async def read(self): return self._b

        ts = str(int(time.time()))
        b = json.dumps({"text": "открой ютуб"}).encode()

        async def to_thread(fn, *a):
            return fn(*a)

        async def wait_for(aw, timeout=None):
            return await aw

        def drive(coro):
            try:
                coro.send(None)
            except StopIteration as stop:
                return stop.value
        with mock.patch.object(mini.asyncio, "to_thread", to_thread), mock.patch.object(mini.asyncio, "wait_for", wait_for):
            bad = drive(hnd(Req(b, ts, "nope")))
            good = drive(hnd(Req(b, ts, CL.sign(b, ts, TOK))))
        check("ноутбук: без подписи облака — 401, с подписью — команда выполнена, ответ для Siri",
              bad.status == 401 and json.loads(good.body)["reply"] == "сделал: открой ютуб (siri)", good.body)
        ui = sys.modules["jarvis_plugin_neural_ui"]
        info = ui.siri_info()
        check("окно показывает адрес и ключ Siri, когда облако подключено", info["ready"] and info["url"].endswith("/api/siri")
              and info["key"] == CL.siri_key(TOK), info)


def main():
    core.load_plugins()
    speed()
    sites()
    siri()
    print("stage 107:", "FAIL" if FAILS else "OK")
    sys.exit(1 if FAILS else 0)


if __name__ == "__main__":
    main()
