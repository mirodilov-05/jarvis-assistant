"""A desktop pet that shows what Jarvis is doing. «Включи питомца» / «питомец кот» / «выключи питомца».

The pet is its own small process (pet_window.py); it asks /api/pet for Jarvis's state and closes itself when told
to or when Jarvis is gone. Not started during a game: it would sit on top of it.
"""
from __future__ import annotations

import subprocess
import sys

import core
from core import Ctx, skill

PET: dict = {"proc": None, "status": "idle", "event": "", "event_at": 0.0}
HUNGER_MIN = 2.0          # minutes for one point of hunger: hungry (70+) after about two and a half hours
KINDS = {"робот": "bot", "робота": "bot", "бот": "bot", "кот": "cat", "кота": "cat", "котик": "cat", "кошк": "cat",
         "слайм": "slime", "слайма": "slime", "капл": "slime"}
NAMES = {"bot": "робот", "cat": "кот", "slime": "слайм"}


def running() -> bool:
    p = PET["proc"]
    return bool(p and p.poll() is None)


def start() -> None:
    if running():
        return
    py = core.BASE / ".venv" / "Scripts" / "pythonw.exe"
    exe = str(py if py.exists() else sys.executable)
    port = str(core.CONFIG.get("_app_port") or core.setting("ui", "port", 50778))
    kind = core.setting("pet", "kind", "bot")
    color = core.setting("pet", "color", "") or core.setting("ui", "accent", "#4cc9ff") or "#4cc9ff"
    PET["proc"] = subprocess.Popen([exe, str(core.BASE / "pet_window.py"), port, kind, color], cwd=str(core.BASE),
                                   creationflags=0x08000000)          # CREATE_NO_WINDOW


def stop() -> None:
    p = PET["proc"]
    if p and p.poll() is None:
        p.terminate()
    PET["proc"] = None


def on_event(ev: dict) -> None:
    t = ev.get("type")
    if t == "status":
        PET["status"] = ev.get("state", "idle")
    elif t == "game" and core.setting("pet", "enabled", False):
        stop() if ev.get("on") else start()


core.subscribe(on_event)


@core.on_start
def _autostart() -> None:
    if core.setting("pet", "enabled", False) and not core.CONFIG.get("_game_mode"):
        start()


def hunger() -> int:
    import time
    fed = float(core.setting("pet", "fed_at", 0) or 0)
    if not fed:
        fed = time.time()
        core.save_setting("pet", "fed_at", fed)
    return int(min(100, (time.time() - fed) / 60 / HUNGER_MIN))


def care(what: str) -> str:
    """Feed or pet: the pet shows it, Jarvis feels it."""
    import time
    if what == "feed":
        core.save_setting("pet", "fed_at", time.time())
    PET.update(event=what, event_at=time.time())
    try:
        from cognition import emotion
        emotion.poke("praise" if what == "feed" else "pet")
    except Exception:  # noqa: BLE001
        pass
    return {"feed": "Ням! Спасибо.", "pet": "Мур…"}.get(what, "")


@core.api_route("GET", "/api/pet")
async def api_pet(_r):
    import time

    from aiohttp import web
    try:
        from cognition import emotion
        emo = emotion.current().get("emotion", "neutral")
    except Exception:  # noqa: BLE001
        emo = "neutral"
    event = PET["event"] if time.time() - PET["event_at"] < 2 else ""
    return web.json_response({"on": bool(core.setting("pet", "enabled", False)), "status": PET["status"], "emotion": emo,
                              "hunger": hunger(), "event": event, "event_at": PET["event_at"]})


@core.api_route("POST", "/api/pet")
async def api_pet_do(r):
    from aiohttp import web
    body = await r.json()
    if body.get("do") == "open":
        try:
            import tray
            tray.show_window()
        except Exception:  # noqa: BLE001
            core.log.exception("pet: open window")
    elif body.get("do") in ("feed", "pet"):
        care(body["do"])
    elif body.get("do") == "hide":
        core.save_setting("pet", "enabled", False)
        PET["proc"] = None
    return web.json_response({"ok": True})


def _kind(text: str) -> str | None:
    return next((v for k, v in KINDS.items() if k in text), None)


@skill("pet.on", title={"ru": "Питомец на рабочем столе"},
       patterns={"ru": [r"^(?:джарвис )?(?:включи|покажи|верни|запусти) (?:своего |мне )?(?:питомц\w*|питомец|зверушк\w*)(?: (?P<k>\w+))?$",
                        r"^(?:джарвис )?(?:питомец|пусть питомец будет|сделай питомца) (?P<k2>робот\w*|бот|кот\w*|кошк\w*|слайм\w*|капл\w*)$"]},
       examples={"ru": ["Включи питомца", "Питомец кот"]}, priority=5)
def pet_on(ctx: Ctx) -> str:
    want = ctx.match.groupdict().get("k") or ctx.match.groupdict().get("k2") or ""
    kind = _kind(want)
    if want and not kind:
        return "Есть три питомца: робот, кот и слайм."
    if kind:
        core.save_setting("pet", "kind", kind)
        stop()
    core.save_setting("pet", "enabled", True)
    if core.CONFIG.get("_game_mode"):
        return "Питомец появится после игры, чтобы не мешать."
    start()
    k = NAMES.get(core.setting("pet", "kind", "bot"), "робот")
    return f"Ваш {k} на рабочем столе. Двойной щелчок по нему откроет меня, правый — спрячет."


@skill("pet.off", title={"ru": "Убрать питомца"},
       patterns={"ru": [r"^(?:джарвис )?(?:выключи|убери|спрячь|скрой) (?:своего )?(?:питомц\w*|питомец|зверушк\w*)$"]},
       examples={"ru": ["Выключи питомца"]}, priority=5)
def pet_off(ctx: Ctx) -> str:
    core.save_setting("pet", "enabled", False)
    stop()
    return "Питомец спрятан."


@skill("pet.care", title={"ru": "Покормить или погладить питомца"},
       patterns={"ru": [r"^(?:джарвис )?(?P<w>покорми|накорми|погладь|приласкай) (?:моего |своего )?(?:питомц\w*|питомца|кота|котика|робота|слайма|зверушк\w*)$",
                        r"^(?:джарвис )?(?:питомец|кот|робот|слайм) (?P<q>голодн\w*|хочет есть)$"]},
       examples={"ru": ["Покорми питомца", "Погладь питомца"]}, priority=5)
def pet_care(ctx: Ctx) -> str:
    if ctx.match.groupdict().get("q"):
        h = hunger()
        return "Да, проголодался. Скажите «покорми питомца»." if h >= 70 else "Нет, он сыт." if h < 30 else "Немного проголодался."
    what = "feed" if ctx.match.group("w") in ("покорми", "накорми") else "pet"
    care(what)
    return "Покормил. Ему нравится." if what == "feed" else "Погладил. Он доволен."
