"""The window's look: falling snow or twinkling stars behind the cards, and the transparency of the whole window.

«Включи снег» / «включи звёзды» / «убери снег». «Прозрачность окна 80» / «сделай окно прозрачным» / «убери прозрачность».
Also in Настройки → Внешний вид. The transparency is applied to the Jarvis window whenever it is open.
"""
from __future__ import annotations

import ctypes
import threading
import time

import core
from core import Ctx, skill

IS_WIN = hasattr(ctypes, "windll")
u32 = ctypes.windll.user32 if IS_WIN else None
GWL_EXSTYLE, WS_EX_LAYERED, LWA_ALPHA = -20, 0x00080000, 0x2
if IS_WIN:
    u32.GetWindowLongW.restype = ctypes.c_long
WINDOW_TITLE = "Джарвис"


def fx() -> str:
    return core.setting("ui", "fx", "") or ""


def opacity() -> int:
    return max(40, min(100, int(core.setting("ui", "opacity", 100) or 100)))


def apply_opacity(hwnd: int | None = None) -> bool:
    if not IS_WIN:            # не Windows: окно джарвиса непрозрачно, настройка сохраняется
        return False
    hwnd = hwnd or core.find_jarvis_window()
    if not hwnd:
        return False
    style = u32.GetWindowLongW(hwnd, GWL_EXSTYLE)
    a = opacity()
    if a >= 100:
        if style & WS_EX_LAYERED:
            u32.SetLayeredWindowAttributes(hwnd, 0, 255, LWA_ALPHA)
        return True
    if not style & WS_EX_LAYERED:
        u32.SetWindowLongW(hwnd, GWL_EXSTYLE, style | WS_EX_LAYERED)
    u32.SetLayeredWindowAttributes(hwnd, 0, int(a * 255 / 100), LWA_ALPHA)
    return True


def _keep_applied() -> None:
    last = None
    while True:
        time.sleep(3)
        try:
            hwnd = core.find_jarvis_window()
            key = (hwnd, opacity())
            if hwnd and key != last and (opacity() < 100 or last is not None):
                apply_opacity(hwnd)
                last = key
        except Exception:  # noqa: BLE001
            pass


@core.on_start
def _start() -> None:
    threading.Thread(target=_keep_applied, daemon=True, name="opacity").start()


def set_fx(v: str) -> None:
    core.save_setting("ui", "fx", v)
    core.emit({"type": "fx", "v": v})


@skill("look.fx", title={"ru": "Снег или звёзды в окне"},
       patterns={"ru": [r"^(?:джарвис )?(?P<on>включи|запусти|сделай|добавь|покажи) (?P<k>снег|снегопад|звёзды|звезды|звёздное небо|звездное небо)(?: в окне| на фоне)?$",
                        r"^(?:джарвис )?(?:убери|выключи|отключи) (?:снег|снегопад|звёзды|звезды|эффекты)$"]},
       examples={"ru": ["Включи снег", "Включи звёзды", "Убери снег"]}, priority=4)
def look_fx(ctx: Ctx) -> str:
    k = ctx.match.groupdict().get("k")
    if not k:
        set_fx("")
        return "Убрал."
    v = "snow" if k.startswith("снег") else "stars"
    set_fx(v)
    return "Пошёл снег." if v == "snow" else "Звёзды зажглись."


@skill("look.opacity", title={"ru": "Прозрачность окна Джарвиса"},
       patterns={"ru": [r"^(?:джарвис )?(?:прозрачность|непрозрачность)(?: окна)? (?P<n>\d+)(?: процент\w*)?$",
                        r"^(?:джарвис )?(?:сделай|включи) (?:окно )?(?P<t>прозрачн\w*|полупрозрачн\w*)(?: окно)?$",
                        r"^(?:джарвис )?(?P<off>убери|выключи|отключи) прозрачность(?: окна)?$"]},
       examples={"ru": ["Прозрачность окна 80", "Сделай окно прозрачным", "Убери прозрачность"]}, priority=4)
def look_opacity(ctx: Ctx) -> str:
    g = ctx.match.groupdict()
    a = 100 if g.get("off") else 80 if g.get("t") else int(g.get("n") or 100)
    a = max(40, min(100, a))
    core.save_setting("ui", "opacity", a)
    apply_opacity()
    return "Окно снова непрозрачное." if a >= 100 else f"Непрозрачность окна {a}%."


@core.api_route("POST", "/api/ui/look")
async def api_look(r):
    from aiohttp import web
    body = await r.json()
    if "fx" in body and body["fx"] in ("", "snow", "stars"):
        set_fx(body["fx"])
    if "opacity" in body:
        core.save_setting("ui", "opacity", max(40, min(100, int(body["opacity"]))))
        apply_opacity()
    return web.json_response({"fx": fx(), "opacity": opacity()})


@core.api_route("GET", "/api/ui/look")
async def api_look_get(_r):
    from aiohttp import web
    return web.json_response({"fx": fx(), "opacity": opacity()})
