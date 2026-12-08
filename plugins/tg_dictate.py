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


def _deep_link(who: str) -> tuple[str, str]:
    """(ссылка tg://resolve, имя чата как оно записано) через подключённый аккаунт Telegram. Ссылки нет у групп
    без @username — тогда хотя бы точное имя для поиска в приложении. ("", "") — аккаунта нет или чат не найден."""
    tg = sys.modules.get("jarvis_plugin_telegram")
    if not tg or not tg.connected():
        return "", ""

    async def go(c):
        d = await tg.find_dialog(c, who)
        if not d:
            return "", ""
        e = d.entity
        if getattr(e, "is_self", False):
            return "", "Избранное"
        user = getattr(e, "username", None) or next((u.username for u in (getattr(e, "usernames", None) or [])
                                                     if getattr(u, "active", False)), None)
        if user:
            return f"tg://resolve?domain={user}", d.name
        if getattr(e, "phone", None):
            return f"tg://resolve?phone={e.phone}", d.name
        return "", d.name
    try:
        return tg.run(go, timeout=10) or ("", "")
    except Exception:  # noqa: BLE001 — офлайн: ищем в приложении по сказанному
        return "", ""


def open_chat(who: str) -> str:
    """Telegram: "" — чат открыт и проверен (или открыт, но проверить нечем), иначе честная причина."""
    return open_chat_in("telegram", who)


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


LAST: dict = {"outcome": None}           # подробности последнего открытия чата (для ответа и журнала косяков)


def open_chat_in(app: str, who: str) -> str:
    """Открыть чат и ПРОВЕРИТЬ, что открыт именно он. "" — открыт (или открыт, но проверить нечем); иначе причина.
    Диктовка включается только когда чат действительно открыт: иначе текст ушёл бы не тому человеку."""
    from cognition import action_verifier as av
    import winops
    if not wp():
        return "Нет модуля окон."
    link = ""
    if app == "telegram":
        got = _deep_link(who)
        link, real = got if isinstance(got, tuple) else (got or "", "")    # старый вид — только ссылка
        who = real or who                    # «с мамой» → «Мама ❤️»: проверяем открытый чат по настоящему имени
    if app == "whatsapp":
        phone = _wa_phone(who)
        link = f"whatsapp://send?phone={phone}" if phone else ""
    out = av.open_chat(winops.chat_ops(app, link), who, NAMES[app])
    LAST["outcome"] = out
    if out.ok or out.unverified:
        DICT.update(on=True, who=out.data.get("match") or who, hwnd=out.data.get("hwnd", 0), last=time.time(), typed=0)
        return ""
    return av.chat_reply(out, who, NAMES[app])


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


ASK_WHO: dict = {"until": 0.0}         # «Открой чат» без имени: следующая короткая фраза — это имя
_COMMAND_HEAD = re.compile(r"^(?:открой|закрой|запусти|включи|выключи|поставь|найди|покажи|сделай|напиши|какая|какой|сколько|"
                           r"что|почему|зачем|нет|не надо|отмена|стоп|хватит)\b")


def _who_answer(text: str):
    """Ответ на «С кем открыть чат?»: «с Ахмадом», «Оножоним», «маму» — 1–3 слова и не новая команда."""
    if time.time() > ASK_WHO["until"]:
        return None
    ASK_WHO["until"] = 0.0
    n = core.normalize(text, "ru").strip(" .!?,")
    if not n or len(n.split()) > 3 or _COMMAND_HEAD.match(n):
        return None
    names = sys.modules.get("jarvis_plugin_tg_names")
    who = re.sub(r"^(?:с|со|чат|к)\s+", "", n)
    if names is not None:
        who = " ".join(names.base(w) for w in who.split())
    who = " ".join(w[:1].upper() + w[1:] for w in who.split())
    why = open_chat_in("telegram", who)
    if why:
        return why
    core.FOLLOWUP.set()
    name = (LAST["outcome"].data.get("match") if LAST["outcome"] is not None else "") or who
    return f"Чат «{name}» открыт. Говорите текст, затем «отправь»."


SEND_TEXT = re.compile(r"^(?:джарвис[,!]?\s*)?(?:отправь|отправьте|отправить|напиши и отправь)"
                       r"(?:\s+(?:ему|ей|им|сообщение|в чат|чат|чек|это))?[\s,.:!—-]+(.+)$", re.I | re.S)
_TO_JARVIS = re.compile(r"^(?:(?:эй )?(?:джарвис|джарис|джарри|jarvis)\w*\s*|я (?:же )?(?:сказал|говорю|просил)\w*\s*|"
                        r"(?:открой|закрой|запусти|включи|выключи|сверни|разверни|переключи|сделай (?:громче|тише|погромче|потише)|"
                        r"громче|тише|поставь|найди|покажи|перейди|выйди|отмени|останови|заверши)\b)")


def _intercept(text: str, lang: str, source: str):
    if not DICT["on"]:
        return _who_answer(text) if ASK_WHO["until"] else None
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
    m = SEND_TEXT.match(text.strip())
    if m and m.group(1).strip(" .,!?:"):
        # «Отправь: Ассаламу алейкум. Как вы?» — текст и сразу отправить (07.12: такая фраза целиком печаталась в чат)
        type_phrase(m.group(1).strip())
        _keys("enter")
        DICT["typed"] = 0
        core.FOLLOWUP.set()
        return f"Отправил: «{m.group(1).strip()[:60]}»."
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
    if _TO_JARVIS.match(n):
        # «Закрой калькулятор», «Я сказал, закрой…», «Джарвис, открой чат…» — это команда Джарвису, а не текст сообщения
        # (07.12: три команды подряд напечатались в чат WhatsApp, Джарвис молчал)
        end()
        core.log.info("Dictation ended by a command: %r", text)
        return None
    type_phrase(text)
    core.FOLLOWUP.set()                           # the next phrase comes without the name
    return ""


core.INTERCEPTS.append(_intercept)


APP_RX = r"(?P<app>телеграм\w*|telegram|тг|ватсап\w*|вотсап\w*|вацап\w*|whatsapp|дискорд\w*|discord)"
WHO = r"(?P<w>[а-яёa-z0-9]+(?: [а-яёa-z0-9]+){0,2}?)"


@skill("tg.dictate", title={"ru": "Открыть чат в Telegram, WhatsApp, Discord и диктовать («отправь»)"},
       patterns={"ru": [
           # «открой в телеграме чат Ахмад», «зайди в ватсап в чат с мамой»
           rf"^(?:джарвис )?(?:открой|зайди|перейди|покажи)(?: в| во)? {APP_RX}(?: и| и открой| в)? (?:чат|переписку|диалог|беседу|сообщения)(?: с| со)? {WHO}$",
           # «открой чат с Ахмадом в ватсапе», «открой чат мамы»
           rf"^(?:джарвис )?(?:открой|зайди в|перейди в|покажи) (?:чат|переписку|диалог|беседу)(?: с| со)? {WHO}(?:(?: в| во)? {APP_RX})?$",
           # «открой чат, Telegram, Анвар» — распознавание вставило название приложения посередине
           rf"^(?:джарвис )?(?:открой|зайди в|перейди в|покажи) (?:чат|переписку|диалог|беседу)(?: в| во)? {APP_RX}(?: с| со)? {WHO}$",
           # «продиктуй Ахмаду», «продиктуй в ватсап маме», «напиши Ахмаду в телеграм»
           rf"^(?:джарвис )?(?:продиктуй|диктовка|диктуй|начни диктовку)(?: в| во)?(?: {APP_RX})?(?: для| сообщение)? {WHO}$",
           rf"^(?:джарвис )?(?:напиши|ответь) {WHO} (?:в|во) {APP_RX}$",
           # «открой маму в телеграме», «открой в телеграм Ахмада»
           rf"^(?:джарвис )?(?:открой|найди) {WHO} (?:в|во) {APP_RX}$",
           rf"^(?:джарвис )?(?:открой|найди) (?:в|во) {APP_RX} {WHO}$",
       ]},
       examples={"ru": ["Открой в телеграме чат Ахмад", "Открой чат с мамой в ватсапе", "Продиктуй Ахмаду"]}, priority=5)
def dictate(ctx: Ctx):
    g = ctx.match.groupdict()
    app = app_of(g.get("app") or "")
    who = (g.get("w") or "").strip()
    if not who:
        return "С кем открыть чат?"
    who = re.sub(r"^(?:чат|переписк\w*|диалог|с|со)\s+", "", who)
    lead = re.match(r"(?:в |во )?(телеграм\w*|telegram|тг|ватсап\w*|вотсап\w*|вацап\w*|whatsapp|дискорд\w*|discord)\s+(?:с |со )?", who)
    if lead:                                                      # «открой чат, Telegram, Анвар» — приложение, а не имя
        app, who = app_of(lead.group(1)), who[lead.end():].strip()
    names = sys.modules.get("jarvis_plugin_tg_names")
    if names is not None and (names.NOT_PERSON.search(who) or re.search(r"настройк|ютуб|youtube", who)):
        return None                                               # «открой чат GPT» — это ChatGPT, не человек
    if names is not None:                                         # «Ахмаду» → «Ахмад», «с мамой» → «Мам»: поиск Telegram ищет по началу
        who = " ".join(names.base(w) for w in who.split())
    elif len(who) > 4 and " " not in who:
        who = re.sub(r"(?:у|е|ом|ем|ой|ей)$", "", who)
    who = " ".join(w[:1].upper() + w[1:] for w in who.split())
    why = open_chat_in(app, who)
    if why:
        return why
    core.FOLLOWUP.set()
    out = LAST["outcome"]
    if out is not None and out.unverified:
        from cognition import action_verifier as av
        return av.chat_reply(out, who, NAMES[app]) + " Говорите текст; отправлю только по слову «отправь»."
    name = (out.data.get("match") if out is not None else "") or who
    return f"Чат «{name}» в {NAMES[app]} открыт и проверен. Говорите текст, затем «отправь». Закончить: «закончи диктовку»."


core._LONG_OK.update({"tg.dictate"})


@skill("tg.open_app", title={"ru": "«Открой чат» — Telegram Desktop и вопрос «с кем?»"},
       patterns={"ru": [r"^(?:джарвис )?(?:открой|зайди в|покажи) (?:чат|чаты|переписку|переписки|мессенджер|сообщения)"
                        r"(?: в (?:телеграм\w*|telegram|тг))?$"]},
       examples={"ru": ["Открой чат"]}, priority=5)
def open_app_ask(ctx: Ctx) -> str:
    """Раньше «открой чат» открывало веб-Telegram в браузере; у вас стоит Telegram Desktop — открываем его и спрашиваем имя."""
    hwnd = _wait_window("telegram", start=True, secs=8.0)
    w = wp()
    if hwnd and w:
        w.focus(hwnd)
    ASK_WHO["until"] = time.time() + 40
    core.FOLLOWUP.set()
    return "Открыл Телеграм. С кем открыть чат?" if hwnd else "Запускаю Телеграм. С кем открыть чат?"
