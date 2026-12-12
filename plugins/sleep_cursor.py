"""Sleep mode and the mouse cursor by voice.

«Спи» / «молчи пока не позову» / «не слушай» — Jarvis falls asleep: he hears only «Джарвис, просыпайся» (the window and Telegram still
work). «Курсор вверх на 200», «курсор в центр», «клик», «двойной клик», «правый клик», «зажми» / «отпусти».
"""
from __future__ import annotations

import ctypes
import re
import time

import core
from core import Ctx, skill

WAKE = re.compile(r"(?:^|\s)(?:просыпайся|проснись|подъём|подъем|вставай|хватит спать|можешь слушать|слушай снова)(?:\s|$)")


HINT = {"at": 0.0}


def asleep() -> bool:
    return bool(core.CONFIG.get("_asleep"))


def _intercept(text: str, lang: str, source: str):
    if not asleep() or source != "голос":
        return None
    if WAKE.search(core.normalize(text, "ru")):
        core.CONFIG["_asleep"] = False
        core.emit({"type": "sleep", "on": False})
        return "Я снова слушаю."
    words = re.findall(r"[а-яёa-z]{2,}", core.normalize(text, "ru"))
    if len(words) >= 2 and time.time() - HINT["at"] > 90:
        HINT["at"] = time.time()               # a real request while asleep: say so once, don't swallow it silently
        return "Я в режиме сна. Скажите: «Джарвис, просыпайся»."
    return ""                                   # asleep: noise or a repeat — silent


core.INTERCEPTS.append(_intercept)


@skill("sleep.on", title={"ru": "Режим сна: не слушать до «просыпайся»"},
       patterns={"ru": [r"^(?:джарвис )?(?:спи|засыпай|усни|не слушай(?: меня)?|режим сна|иди спать|молчи пока (?:я )?не позову|замолчи совсем|помолчи совсем)$"]},
       examples={"ru": ["Спи", "Молчи пока не позову"]}, priority=2)
def sleep_on(ctx: Ctx) -> str:
    core.CONFIG["_asleep"] = True
    core.stop_speaking()
    core.emit({"type": "sleep", "on": True})
    return "Сплю. Разбудить: «Джарвис, просыпайся»."


@skill("sleep.off", title={"ru": "Проснуться"},
       patterns={"ru": [r"^(?:джарвис )?(?:просыпайся|проснись|подъ[её]м)$"]},
       examples={"ru": ["Просыпайся"]}, priority=2)
def sleep_off(ctx: Ctx) -> str:
    was = asleep()
    core.CONFIG["_asleep"] = False
    return "Я снова слушаю." if was else "Я и не спал."


# ------------------------------------------------------------------ cursor

_u32 = ctypes.windll.user32 if hasattr(ctypes, "windll") else None
DIRS = {"вверх": (0, -1), "наверх": (0, -1), "выше": (0, -1), "вниз": (0, 1), "ниже": (0, 1), "влево": (-1, 0),
        "налево": (-1, 0), "левее": (-1, 0), "вправо": (1, 0), "направо": (1, 0), "правее": (1, 0)}
NUMW = {"немного": 60, "чуть": 40, "чуть-чуть": 30, "много": 400, "сильно": 400}


def _mouse():
    from pynput.mouse import Controller
    return Controller()


def screen() -> tuple[int, int]:
    if _u32 is None:                     # не Windows: нейтральный размер, курсор двигает pynput
        return 1920, 1080
    return _u32.GetSystemMetrics(0), _u32.GetSystemMetrics(1)


@skill("cursor.move", title={"ru": "Курсор голосом: вверх, вниз, в центр, в угол"},
       patterns={"ru": [r"^(?:джарвис )?(?:курсор|мышь|мышку|мышка|указатель)(?: на)? (?P<d>вверх|наверх|выше|вниз|ниже|влево|налево|левее|вправо|направо|правее)"
                        r"(?: (?:на )?(?P<n>\d+|немного|чуть|чуть-чуть|много|сильно)(?: пикс\w*| точ\w*)?)?$",
                        r"^(?:джарвис )?(?:курсор|мышь|мышку|указатель) (?:в|на) (?P<w>центр|середину|левый верхний угол|правый верхний угол|"
                        r"левый нижний угол|правый нижний угол)$"]},
       examples={"ru": ["Курсор вверх на 200", "Курсор в центр"]}, priority=4)
def cursor_move(ctx: Ctx) -> str:
    m = _mouse()
    w, h = screen()
    where = ctx.match.groupdict().get("w")
    if where:
        x = w // 2 if where in ("центр", "середину") else 20 if "лев" in where else w - 20
        y = h // 2 if where in ("центр", "середину") else 20 if "верх" in where else h - 20
        m.position = (x, y)
        return ""
    dx, dy = DIRS[ctx.match.group("d")]
    n = ctx.match.group("n")
    step = int(n) if n and n.isdigit() else NUMW.get(n or "", 150)
    x, y = m.position
    m.position = (max(0, min(w - 1, x + dx * step)), max(0, min(h - 1, y + dy * step)))
    return ""


@skill("cursor.click", title={"ru": "Клик голосом: клик, двойной, правый, зажать и отпустить"},
       patterns={"ru": [r"^(?:джарвис )?(?P<k>клик|кликни|нажми мышкой|щелчок|щёлкни|щелкни|двойной клик|двойной щелчок|кликни дважды|"
                        r"правый клик|правой кнопкой|клик правой кнопкой|зажми мышку|зажми|отпусти мышку|отпусти)$"]},
       examples={"ru": ["Клик", "Двойной клик", "Правый клик"]}, priority=4)
def cursor_click(ctx: Ctx) -> str:
    from pynput.mouse import Button
    m, k = _mouse(), ctx.match.group("k")
    if "двой" in k or "дважды" in k:
        m.click(Button.left, 2)
    elif "прав" in k:
        m.click(Button.right, 1)
    elif "зажми" in k:
        m.press(Button.left)
    elif "отпусти" in k:
        m.release(Button.left)
    else:
        m.click(Button.left, 1)
    return ""
