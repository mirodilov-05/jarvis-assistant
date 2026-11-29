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


APPS = {   # app -> (how its window is found: exe or title word, how it is started)
    "telegram": ("telegram.exe", "", "tg://"),
    "whatsapp": ("", "whatsapp", "whatsapp:"),
    "discord": ("discord.exe", "", "discord://"),
}
APP_WORDS = {"телеграм": "telegram", "телеграмм": "telegram", "telegram": "telegram", "тг": "telegram", "ватсап": "whatsapp",
             "вотсап": "whatsapp", "вацап": "whatsapp", "whatsapp": "whatsapp", "дискорд": "discord", "discord": "discord"}
NAMES = {"telegram": "Telegram", "whatsapp": "WhatsApp", "discord": "Discord"}


def app_of(word: str) -> str:
    w = (word or "").lower()
    return next((v for k, v in APP_WORDS.items() if w.startswith(k)), "telegram")


def app_window(app: str) -> int:
    w = wp()
    exe, word, _ = APPS[app]
    return (w.find_window(exe=exe) if exe else w.find_window(in_title=word)) if w else 0


def _wait_window(app: str, start: bool, secs: float = 12.0) -> int:
    hwnd = app_window(app)
    if not hwnd and start:
        try:
            os.startfile(APPS[app][2])
        except OSError:
            return 0
        end = time.time() + secs
        while not hwnd and time.time() < end:
            time.sleep(0.5)
            hwnd = app_window(app)
    return hwnd


def _wa_phone(who: str) -> str:
    """The contact's number from the WhatsApp bridge (only people, not groups)."""
    wa = sys.modules.get("jarvis_plugin_whatsapp")
    if not wa or not wa.connected():
        return ""
    try:
        import requests
        r = requests.get(wa.URL + "/resolve", params={"name": who}, timeout=5)
        jid = r.json().get("jid", "") if r.status_code == 200 else ""
    except Exception:  # noqa: BLE001
        return ""
    return jid.split("@")[0] if jid.endswith("@s.whatsapp.net") else ""


def open_chat_in(app: str, who: str) -> str:
    """Opens the chat with `who` in the app; returns "" or why it failed. The window ends up in front."""
    if app == "telegram":
        return open_chat(who)
    w = wp()
    if app == "whatsapp":
        phone = _wa_phone(who)
        if phone:
            try:
                os.startfile(f"whatsapp://send?phone={phone}")       # WhatsApp Desktop opens exactly this chat
            except OSError:
                os.startfile(f"https://web.whatsapp.com/send?phone={phone}")
                return ""
            hwnd = _wait_window(app, start=False)
            if hwnd:
                w.focus(hwnd)
                DICT.update(on=True, who=who, hwnd=hwnd, last=time.time(), typed=0)
            return "" if hwnd else "WhatsApp открылся в браузере."
        hwnd = _wait_window(app, start=True)
        if not hwnd:
            return "WhatsApp Desktop не установлен: поставьте его из Microsoft Store или подключите WhatsApp в «Связи»."
        w.focus(hwnd)
        _keys("ctrl+f")                                               # WhatsApp Desktop: search the chats
        time.sleep(0.4)
        _paste(who)
        time.sleep(1.2)
        _keys("down")
        _keys("enter")
    elif app == "discord":
        hwnd = _wait_window(app, start=True)
        if not hwnd:
            return "Discord не установлен."
        w.focus(hwnd)
        _keys("ctrl+k")                                               # Discord's quick switcher
        time.sleep(0.5)
        _paste(who)
        time.sleep(1.0)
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


APP_RX = r"(?P<app>телеграм\w*|тг|ватсап\w*|вотсап\w*|вацап\w*|whatsapp|дискорд\w*|discord)"
WHO = r"(?P<w>[а-яёa-z0-9]+(?: [а-яёa-z0-9]+){0,2}?)"


@skill("tg.dictate", title={"ru": "Открыть чат в Telegram, WhatsApp, Discord и диктовать («отправь»)"},
       patterns={"ru": [
           # «открой в телеграме чат Ахмад», «зайди в ватсап в чат с мамой»
           rf"^(?:джарвис )?(?:открой|зайди|перейди|покажи)(?: в| во)? {APP_RX}(?: и| и открой| в)? (?:чат|переписку|диалог|беседу|сообщения)(?: с| со)? {WHO}$",
           # «открой чат с Ахмадом в ватсапе», «открой чат мамы»
           rf"^(?:джарвис )?(?:открой|зайди в|покажи) (?:чат|переписку|диалог|беседу)(?: с| со)? {WHO}(?:(?: в| во)? {APP_RX})?$",
           # «продиктуй Ахмаду», «продиктуй в ватсап маме», «напиши Ахмаду в телеграм»
           rf"^(?:джарвис )?(?:продиктуй|диктовка|диктуй|начни диктовку)(?: в| во)?(?: {APP_RX})?(?: для| сообщение)? {WHO}$",
           rf"^(?:джарвис )?(?:напиши|ответь) {WHO} (?:в|во) {APP_RX}$",
       ]},
       examples={"ru": ["Открой в телеграме чат Ахмад", "Открой чат с мамой в ватсапе", "Продиктуй Ахмаду"]}, priority=5)
def dictate(ctx: Ctx) -> str:
    g = ctx.match.groupdict()
    app = app_of(g.get("app") or "")
    who = (g.get("w") or "").strip()
    if not who:
        return "С кем открыть чат?"
    if len(who) > 4 and " " not in who:
        who = re.sub(r"(?:у|е|ом|ем|ой|ей)$", "", who)            # «Ахмаду» → «Ахмад»
    who = " ".join(w[:1].upper() + w[1:] for w in who.split())
    why = open_chat_in(app, who)
    if why:
        return why
    core.FOLLOWUP.set()
    return f"Чат «{who}» в {NAMES[app]} открыт. Говорите текст, затем «отправь». Закончить: «закончи диктовку»."


core._LONG_OK.update({"tg.dictate"})
