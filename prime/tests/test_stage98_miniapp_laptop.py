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

    print("stage 98:", "FAIL" if FAILS else "OK")
    sys.exit(1 if FAILS else 0)


if __name__ == "__main__":
    main()
