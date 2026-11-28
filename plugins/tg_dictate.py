"""Dictation into Telegram Desktop: Jarvis opens the chat, types what you say, sends on «отправь», and stays in the chat.

«Продиктуй Ахмаду» / «открой чат с мамой» → the chat opens (straight by link when your Telegram account is connected
in Подключения, otherwise through the search of Telegram Desktop). Then just speak, no name needed:
every phrase is typed into the message box · «отправь» sends · «сотри» clears · «сотри последнее слово»
· «закончи диктовку» (or two minutes of silence) ends it. Nothing is ever sent without «отправь».
"""
from __future__ import annotations

import os
import re
import sys
import time

import core
from core import Ctx, skill

TG_EXE = "telegram.exe"
IDLE = 120.0
DICT: dict = {"on": False, "who": "", "hwnd": 0, "last": 0.0, "typed": 0}
SEND = re.compile(r"^(?:джарвис )?(?:отправь|отправляй|отправить|отправил|send|жми отправить|отсылай)(?: сообщение| это| его)?$")
CLEAR = re.compile(r"^(?:джарвис )?(?:сотри|удали|очисти)(?: всё| все| текст| сообщение)?$")
UNDO = re.compile(r"^(?:джарвис )?(?:сотри|удали) последнее слово$")
END = re.compile(r"^(?:джарвис )?(?:закончи|заверши|выйди из|останови|стоп|хватит)(?: диктовк\w*| диктовать| переписк\w*)?$")


def wp():
    return sys.modules.get("jarvis_plugin_windows_plus")


def pc():
    return sys.modules.get("jarvis_plugin_pc_plus")


def tg_window() -> int:
    w = wp()
    return w.find_window(exe=TG_EXE) if w else 0


def _keys(seq: str) -> None:
    import keyboard
    keyboard.send(seq)


def _deep_link(who: str) -> str:
    """tg://resolve for the contact, if your Telegram account is connected (username or phone)."""
    tg = sys.modules.get("jarvis_plugin_telegram")
    if not tg or not tg.connected():
        return ""

    async def go(c):
        d = await tg.find_dialog(c, who)
        if not d:
            return ""
        e = d.entity
        if getattr(e, "username", None):
            return f"tg://resolve?domain={e.username}"
        if getattr(e, "phone", None):
            return f"tg://resolve?phone={e.phone}"
        return ""
    try:
        return tg.run(go) or ""
    except Exception:  # noqa: BLE001
        return ""


def open_chat(who: str) -> str:
    """Opens the chat; returns "" on success or the reason it failed."""
    w = wp()
    if not w:
        return "Нет модуля окон."
    link = _deep_link(who)
    if link:
        os.startfile(link)
        time.sleep(1.5)
    hwnd = tg_window()
    if not hwnd:
        try:
            os.startfile("tg://")
        except OSError:
            return "Telegram Desktop не установлен. Скачать: desktop.telegram.org."
        for _ in range(20):
            time.sleep(0.5)
            hwnd = tg_window()
            if hwnd:
                break
    if not hwnd:
        return "Не дождался окна Telegram."
    w.focus(hwnd)
    if not link:                                  # through the search: Esc closes a chat, typing searches, Enter opens
        _keys("esc")
        time.sleep(0.1)
        _keys("esc")
        time.sleep(0.2)
        _paste(who)
        time.sleep(1.2)
        _keys("enter")
        time.sleep(0.6)
    DICT.update(on=True, who=who, hwnd=hwnd, last=time.time(), typed=0)
    return ""


def _paste(text: str) -> None:
    p = pc()
    if p and p.clip_set(text):
        time.sleep(0.05)
        _keys("ctrl+v")
    else:
        import keyboard
        keyboard.write(text)


def _ready() -> bool:
    w = wp()
    if not DICT["hwnd"] or not w:
        return False
    return w.focus(DICT["hwnd"])


def type_phrase(text: str) -> None:
    text = text.strip()
    if not DICT["typed"]:
        text = text[:1].upper() + text[1:]
    _paste(("" if not DICT["typed"] else " ") + text)
    DICT["typed"] += 1


def end() -> None:
    DICT.update(on=False, who="", hwnd=0, typed=0)


def _intercept(text: str, lang: str, source: str):
    if not DICT["on"]:
        return None
    if time.time() - DICT["last"] > IDLE:
        end()
        return None
    DICT["last"] = time.time()
    n = core.normalize(text, "ru").strip(" .!?,")
    if END.match(n):
        end()
        return "Диктовку закончил."
    if not _ready():
        end()
        return "Окно Telegram закрыто, диктовку закончил."
    if SEND.match(n):
        _keys("enter")
        DICT["typed"] = 0
        core.FOLLOWUP.set()
        return "Отправил. Продолжайте или скажите «закончи диктовку»."
    if UNDO.match(n):
        _keys("ctrl+backspace")
        core.FOLLOWUP.set()
        return ""
    if CLEAR.match(n):
        _keys("ctrl+a")
        _keys("backspace")
        DICT["typed"] = 0
        core.FOLLOWUP.set()
        return "Стёр."
    type_phrase(text)
    core.FOLLOWUP.set()                           # the next phrase comes without the name
    return ""


core.INTERCEPTS.append(_intercept)


@skill("tg.dictate", title={"ru": "Диктовка в Telegram: открыть чат, печатать, «отправь»"},
       patterns={"ru": [r"^(?:джарвис )?(?:продиктуй|диктовка|диктуй|начни диктовку) (?:в телеграм\w* )?(?:для |сообщение )?(?P<w>[а-яёa-z]+(?: [а-яёa-z]+)?)$",
                        r"^(?:джарвис )?(?:открой|зайди в) (?:чат|переписку|диалог) (?:с |со )?(?P<w2>[а-яёa-z]+(?: [а-яёa-z]+)?)(?: в телеграм\w*)?$",
                        r"^(?:джарвис )?(?:напиши|ответь) (?P<w3>[а-яёa-z]+) в телеграм\w*$"]},
       examples={"ru": ["Продиктуй Ахмаду", "Открой чат с мамой"]}, priority=5)
def dictate(ctx: Ctx) -> str:
    g = ctx.match.groupdict()
    who = (g.get("w") or g.get("w2") or g.get("w3") or "").strip()
    who = re.sub(r"(?:у|е|ом|ем|ой|ей)$", "", who) if len(who) > 4 and " " not in who else who   # «Ахмаду» → «Ахмад»
    who = " ".join(w[:1].upper() + w[1:] for w in who.split())
    why = open_chat(who)
    if why:
        return why
    core.FOLLOWUP.set()
    return f"Чат «{who}» открыт. Говорите текст, затем «отправь». Закончить: «закончи диктовку»."


core._LONG_OK.update({"tg.dictate"})
