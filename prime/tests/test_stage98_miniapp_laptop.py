"""Stage 98: вкладка «Ноутбук» мини-приложения Telegram — экран, состояние, быстрые команды.

Каждая кнопка — обычная команда, которую узнаёт навык Джарвиса (не уходит «в никуда»); опасные — с подтверждением;
экран под запретом приватности не отдаётся; новые адреса закрыты проверкой подписи Telegram, как и старые.
Экран, психутил и сеть подменены — настоящий экран и ноутбук не трогаются.
"""
import asyncio
import sys
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "prime" / "tests"))

import skill_sweep  # noqa: E402,F401
import core  # noqa: E402

FAILS: list[str] = []


def check(name, ok, detail=""):
    print(("OK   " if ok else "FAIL ") + name + (f" — {detail}" if detail and not ok else ""), flush=True)
    if not ok:
        FAILS.append(name)


def main():
    core.load_plugins()
    mini = sys.modules["jarvis_plugin_tg_miniapp"]
    q = mini.quick()
    items = [i for g in q["groups"] for i in g["items"]]
    lost = [i["cmd"] for i in items if not core._taker(i["cmd"], "ru")]
    check("каждую кнопку узнаёт навык Джарвиса", not lost, str(lost))
    danger = {i["cmd"] for i in items if i.get("confirm")}
    check("выключить, перезагрузить, заблокировать, закрыть окно — с подтверждением",
          {"выключи компьютер", "перезагрузи компьютер", "заблокируй компьютер", "закрой окно"} <= danger)
    import screen_privacy
    with mock.patch.object(screen_privacy, "foreground", lambda: ("Вход — пароль", "chrome.exe")), \
         mock.patch.object(screen_privacy, "check", lambda t, e: (False, "в заголовке окна «пароль»")), \
         mock.patch.object(mini, "_grab_screen", lambda: (_ for _ in ()).throw(AssertionError("снимал экран"))):
        png, why = mini.screen()
    check("окно с паролем: экран не снимается, причина понятна", png is None and "пароль" in why)
    import numpy as np
    w, h = 1920, 1080
    raw = np.zeros((h, w, 4), dtype=np.uint8).tobytes()
    with mock.patch.object(screen_privacy, "foreground", lambda: ("Блокнот", "notepad.exe")), \
         mock.patch.object(screen_privacy, "check", lambda t, e: (True, "")), \
         mock.patch.object(mini, "_grab_screen", lambda: (w, h, raw)):
        png, why = mini.screen()
    check("обычное окно: PNG уменьшен для телефона", png is not None and png[:8] == b"\x89PNG\r\n\x1a\n"
          and int.from_bytes(png[16:20], "big") <= mini.SCREEN_SIDE)
    with mock.patch.object(screen_privacy, "foreground", lambda: ("Банк — вход", "x.exe")), \
         mock.patch.object(screen_privacy, "check", lambda t, e: (False, "нет")):
        st = mini.pc()
    check("состояние: скрытое окно не называется", st["window"] == "скрыто настройками приватности" and "battery" in st)

    app = mini.make_app()
    paths = {(r.method, r.resource.canonical) for r in app.router.routes()}
    check("адреса экрана, состояния и кнопок есть", {("GET", "/api/screen"), ("GET", "/api/pc"), ("GET", "/api/quick")} <= paths)

    def call_unsigned():
        from aiohttp.test_utils import make_mocked_request
        bot = type("B", (), {"token": staticmethod(lambda: "123:abc"), "owner_id": staticmethod(lambda: 42)})
        auth = app.middlewares[0]

        async def handler(_r):
            raise AssertionError("обработчик вызван без подписи")
        out = []
        with mock.patch.object(mini, "_bot", lambda: bot):
            for path in ("/api/screen", "/api/pc", "/api/quick"):
                coro = auth(make_mocked_request("GET", path, headers={"X-Init-Data": "user=x&hash=bad"}), handler)
                try:
                    coro.send(None)          # в песочнице нет цикла событий (сокеты закрыты): проходим корутину вручную
                except StopIteration as stop:
                    out.append(stop.value.status)
        return out
    codes = call_unsigned()
    check("без подписи Telegram владельца — 403 на всех новых адресах", codes == [403, 403, 403], str(codes))

    import psutil

    class P:
        def __init__(self, exe): self.info, self.killed = {"exe": exe}, False
        def kill(self): self.killed = True
    ours, other = P(str(mini.CLOUDFLARED.resolve())), P(r"C:\Program Files\cloudflared\cloudflared.exe")
    with mock.patch.object(psutil, "process_iter", lambda attrs=None: [ours, other]):
        n = mini._kill_stale_tunnels()
    check("старый туннель Джарвиса закрывается, чужой cloudflared — нет", n == 1 and ours.killed and not other.killed)

    # --- удалённое управление ---
    clicks = []
    with mock.patch.object(mini, "_mouse", lambda x, y, kind, dy=0: clicks.append((round(x, 2), round(y, 2), kind, dy))):
        ok1, _ = mini.control({"action": "click", "x": 0.5, "y": 0.25})
        ok2, why2 = mini.control({"action": "click", "x": 1.5, "y": 0.2})
        ok3, _ = mini.control({"action": "scroll", "x": 0.5, "y": 0.5, "dy": 99})
        with mock.patch.object(core, "setting", lambda sec, key, default=None: False if key == "remote_control" else default):
            ok4, why4 = mini.control({"action": "click", "x": 0.1, "y": 0.1})
    check("нажатие по экрану доходит до мыши в той же точке", ok1 and clicks[0] == (0.5, 0.25, "click", 0))
    check("точка вне экрана — отказ", not ok2 and len([c for c in clicks if c[2] == "click"]) == 1)
    check("прокрутка ограничена (не 99 щелчков колеса)", ok3 and clicks[-1] == (0.5, 0.5, "scroll", 15))
    check("выключатель удалённого управления запрещает мышь", not ok4 and "выключено" in why4)
    kb = mock.MagicMock()
    with mock.patch.dict(sys.modules, {"keyboard": kb}):
        okt, _ = mini.control({"action": "type", "text": "привет", "enter": True})
        okk, _ = mini.control({"action": "key", "key": "ctrl+c"})
        okx, whyx = mini.control({"action": "key", "key": "ctrl+alt+delete"})
    check("текст печатается и Enter нажимается", okt and kb.write.call_args[0][0] == "привет" and ("enter",) in [c.args for c in kb.send.call_args_list])
    check("клавиши — только из списка (ctrl+alt+del — нет)", okk and not okx)

    # --- файлы ---
    import tempfile
    tmp = Path(tempfile.mkdtemp(prefix="jarvis98_"))
    (tmp / "Папка").mkdir()
    (tmp / "отчёт.txt").write_text("x", encoding="utf-8")
    d = mini.list_dir(str(tmp))
    check("папка: сначала папки, потом файлы, с размером", [i["name"] for i in d["items"]] == ["Папка", "отчёт.txt"] and d["items"][1]["size"] == 1)
    try:
        mini.list_dir("relative/path")
        rel = False
    except ValueError:
        rel = True
    check("относительный путь не принимается", rel)
    sent = {}
    bot = type("B", (), {"owner_id": staticmethod(lambda: 42),
                         "call": staticmethod(lambda m, **kw: sent.update(method=m, chat=kw.get("chat_id"), name=kw["files"]["document"][0]))})
    with mock.patch.object(mini, "_bot", lambda: bot):
        oks, _ = mini.file_action(str(tmp / "отчёт.txt"), "send")
    check("«Прислать в Telegram» — документ владельцу", oks and sent == {"method": "sendDocument", "chat": 42, "name": "отчёт.txt"})
    w1 = mini.save_upload(str(tmp), "../../evil?.txt", b"1")
    w2 = mini.save_upload(str(tmp), "evil_.txt", b"2")
    check("загрузка: имя очищено, путь не выходит из папки, старый файл не перезаписан",
          Path(w1).parent == tmp and Path(w1).name == "evil_.txt" and Path(w2).name == "evil_ (2).txt" and Path(w1).read_bytes() == b"1")

    app2 = mini.make_app()
    paths2 = {(r.method, r.resource.canonical) for r in app2.router.routes()}
    check("адреса управления и файлов есть", {("POST", "/api/control"), ("GET", "/api/files"), ("POST", "/api/file"), ("POST", "/api/upload")} <= paths2)
    from aiohttp.test_utils import make_mocked_request
    auth = app2.middlewares[0]

    async def never(_r):
        raise AssertionError("обработчик вызван без подписи")
    codes2 = []
    with mock.patch.object(mini, "_bot", lambda: type("B", (), {"token": staticmethod(lambda: "1:a"), "owner_id": staticmethod(lambda: 42)})):
        for m, path in (("POST", "/api/control"), ("GET", "/api/files"), ("POST", "/api/file"), ("POST", "/api/upload")):
            coro = auth(make_mocked_request(m, path, headers={"X-Init-Data": "user=x&hash=bad"}), never)
            try:
                coro.send(None)
            except StopIteration as stop:
                codes2.append(stop.value.status)
    check("без подписи владельца — 403 на управление и файлы", codes2 == [403] * 4, str(codes2))

    print("stage 98:", "FAIL" if FAILS else "OK")
    sys.exit(1 if FAILS else 0)


if __name__ == "__main__":
    main()
