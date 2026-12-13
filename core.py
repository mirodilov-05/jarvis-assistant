"""Jarvis core: skill registry, plugin loader, language helpers, router.

Adding a new ability = dropping a .py file into plugins/ (see plugins/_template.py).
Each skill declares regex patterns per language ("ru", "uz") and a handler that
receives a Ctx and returns the reply text (or None to let other skills try).
"""

from __future__ import annotations

import datetime as dt
import importlib.util
import json
import logging
import re
import sys
import threading
import time
import traceback
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Optional

import verifiers as _verifiers  # Jarvis 2.0: проверка результата вне Nova (окна, звук, ТВ); из core ничего не берёт

BASE = Path(__file__).resolve().parent
DATA = BASE / "data"
PLUGINS_DIR = BASE / "plugins"
for d in (DATA, DATA / "log", DATA / "dictations"):
    d.mkdir(exist_ok=True)

log = logging.getLogger("jarvis")
file_lock = threading.Lock()
LANGS = ("ru", "uz", "en", "ja")

# The reply language: "auto" = answer in the language that was spoken, or a fixed code
# after «переключи на английский» / "switch to english" / 「日本語にして」 — until «авто» turns it back.
_REPLY_LANG: dict = {}

# how each language calls itself in the switching replies
LANG_TITLES = {
    "ru": {"ru": "по-русски", "uz": "rus tilida", "en": "Russian", "ja": "ロシア語で"},
    "uz": {"ru": "по-узбекски", "uz": "o'zbek tilida", "en": "Uzbek", "ja": "ウズベク語で"},
    "en": {"ru": "по-английски", "uz": "ingliz tilida", "en": "English", "ja": "英語で"},
    "ja": {"ru": "по-японски", "uz": "yapon tilida", "en": "Japanese", "ja": "日本語で"},
}


def reply_lang() -> str:
    """The fixed answer language or "auto" (answer in whatever was spoken)."""
    if not _REPLY_LANG:
        _REPLY_LANG["code"] = setting("assistant", "reply_lang", "auto")
    return _REPLY_LANG.get("code", "auto")


def set_reply_lang(code: str) -> None:
    """Fix the language of every answer ("auto" = follow what was spoken)."""
    _REPLY_LANG["code"] = code
    save_setting("assistant", "reply_lang", code)
    emit({"type": "lang", "lang": code})


def user_lang(heard: str) -> str:
    """The language to ANSWER in: the fixed one after a switch, otherwise the one that was spoken."""
    fixed = reply_lang()
    return fixed if fixed in LANGS else heard


def pick(lang: str, **texts: str) -> str:
    """Pick a phrase by language: pick(lang, ru=..., uz=..., en=..., ja=...) — ru is the fallback."""
    return texts.get(lang) or texts.get("ru", next(iter(texts.values()), ""))


# ---------------------------------------------------------------------------
# Language helpers
# ---------------------------------------------------------------------------

_UZ_CYR = str.maketrans({
    "а": "a", "б": "b", "в": "v", "г": "g", "д": "d", "е": "e", "ё": "yo", "ж": "j", "з": "z",
    "и": "i", "й": "y", "к": "k", "л": "l", "м": "m", "н": "n", "о": "o", "п": "p", "р": "r",
    "с": "s", "т": "t", "у": "u", "ф": "f", "х": "x", "ц": "ts", "ч": "ch", "ш": "sh", "щ": "sh",
    "ъ": "", "ы": "i", "ь": "", "э": "e", "ю": "yu", "я": "ya", "ў": "o", "қ": "q", "ғ": "g",
    "ҳ": "h",
})


def detect_lang(text: str) -> str:
    """Guess the language of typed text (speech gets its language from Whisper)."""
    low = text.lower()
    if re.search(r"[ぁ-んァ-ヶ一-龯]", low):        # kana or kanji -> Japanese
        return "ja"
    if re.search(r"[ўқғҳ]", low):
        return "uz"
    if re.search(r"[а-яё]", low):
        return "ru"
    if re.search(r"[a-z]", low):
        # Latin letters: English by its service words, otherwise Uzbek in Latin script
        if re.search(r"\b(?:the|what|when|open|close|please|time|date|hello|thank|switch|speak|language|"
                     r"now|today|tomorrow|plan|homework|my|write|send)\b", low):
            return "en"
        return "uz"
    return "ru"


def normalize(text: str, lang: str) -> str:
    """Lowercase, unify apostrophes (o'/g'), strip punctuation.

    Uzbek is converted to Latin without apostrophes: "qo'sh" -> "qosh".
    """
    t = text.lower().replace("ё", "е")
    if lang == "uz":
        t = t.translate(_UZ_CYR)
        t = re.sub(r"[ʻʼ'’‘`´]", "", t)
    t = re.sub(r"[^\w\s:]", " ", t)
    return re.sub(r"\s+", " ", t).strip()


def plural_ru(n: int, one: str, few: str, many: str) -> str:
    n10, n100 = n % 10, n % 100
    if n10 == 1 and n100 != 11:
        return one
    if 2 <= n10 <= 4 and not 12 <= n100 <= 14:
        return few
    return many


_NUMS = {
    # ru
    "ноль": 0, "один": 1, "одну": 1, "одна": 1, "одно": 1, "первое": 1, "первую": 1, "первый": 1,
    "два": 2, "две": 2, "второе": 2, "вторую": 2, "второй": 2, "три": 3, "третье": 3, "третью": 3,
    "четыре": 4, "четвертое": 4, "четвертую": 4, "пять": 5, "пятое": 5, "пятую": 5, "шесть": 6,
    "шестое": 6, "семь": 7, "седьмое": 7, "восемь": 8, "восьмое": 8, "девять": 9, "девятое": 9,
    "десять": 10, "десятое": 10, "одиннадцать": 11, "двенадцать": 12, "пятнадцать": 15,
    "двадцать": 20, "тридцать": 30, "сорок": 40, "пятьдесят": 50, "шестьдесят": 60,
    "полчаса": 30, "пару": 2, "пара": 2,
    # uz
    "bir": 1, "birinchi": 1, "ikki": 2, "ikkinchi": 2, "uch": 3, "uchinchi": 3, "tort": 4,
    "tortinchi": 4, "besh": 5, "beshinchi": 5, "olti": 6, "oltinchi": 6, "yetti": 7,
    "yettinchi": 7, "sakkiz": 8, "sakkizinchi": 8, "toqqiz": 9, "toqqizinchi": 9, "on": 10,
    "oninchi": 10, "yigirma": 20, "ottiz": 30, "qirq": 40, "ellik": 50, "oltmish": 60,
}


def parse_number(text: str) -> Optional[int]:
    """'25', 'двадцать пять', 'yigirma besh', '3-chi' -> int."""
    text = text.strip()
    m = re.match(r"^(\d+)", text)
    if m:
        return int(m.group(1))
    total, found = 0, False
    for w in text.split():
        w = re.sub(r"(chi|nchi|inchi)$", "", w) if w not in _NUMS else w
        if w in _NUMS:
            total += _NUMS[w]
            found = True
        elif found:
            break
    return total if found else None


NUM_RE = r"(\d+|(?:[a-zа-я]+(?:\s+[a-zа-я]+)?))"


def now() -> dt.datetime:
    return dt.datetime.now()


_WEEKDAYS = {
    "понедельник": 0, "вторник": 1, "среду": 2, "среда": 2, "четверг": 3, "пятницу": 4, "пятница": 4,
    "субботу": 5, "суббота": 5, "воскресенье": 6,
    "dushanba": 0, "seshanba": 1, "chorshanba": 2, "payshanba": 3, "juma": 4, "shanba": 5, "yakshanba": 6,
}
_PARTS_OF_DAY = {"утром": 9, "днем": 14, "днём": 14, "вечером": 19, "ночью": 23,
                 "ertalab": 9, "tushda": 13, "kechqurun": 19, "kechasi": 23}


def parse_when(text: str) -> tuple[Optional[dt.datetime], str]:
    """Find a date/time in normalized ru/uz text.

    Returns (datetime or None, text with the date words removed).
    "купить хлеб завтра в 10" -> (tomorrow 10:00, "купить хлеб")
    "ertaga soat 9 da non olish" -> (tomorrow 09:00, "non olish")
    """
    t = f" {text} "
    base = now()
    day: Optional[dt.date] = None
    hour = minute = None

    def cut(pattern: str) -> Optional[re.Match]:
        nonlocal t
        m = re.search(pattern, t)
        if m:
            t = t[:m.start()] + " " + t[m.end():]
        return m

    m = cut(r" через (\d+|[а-я]+(?: [а-я]+)?)? ?(минут\w*|час\w*|дн\w*|день|недел\w*) ")
    m = m or cut(r" (\d+|[a-z]+(?: [a-z]+)?) (daqiqa|minut|soat|kun|hafta)\w* ?(?:dan|tan)? (?:keyin|song) ")
    if m:
        n = parse_number(m.group(1) or "1") or 1
        unit = m.group(2)
        delta = (dt.timedelta(minutes=n) if unit.startswith(("минут", "daqiqa", "minut"))
                 else dt.timedelta(hours=n) if unit.startswith(("час", "soat"))
                 else dt.timedelta(weeks=n) if unit.startswith(("недел", "hafta"))
                 else dt.timedelta(days=n))
        when = base + delta
        return when.replace(second=0, microsecond=0), re.sub(r"\s+", " ", t).strip()

    if cut(r" (сегодня|bugun) "):
        day = base.date()
    elif cut(r" (послезавтра|индинга|indinga) "):
        day = base.date() + dt.timedelta(days=2)
    elif cut(r" (завтра|ertaga) "):
        day = base.date() + dt.timedelta(days=1)
    else:
        m = cut(r" (?:в |во )?(" + "|".join(_WEEKDAYS) + r")(?: kuni)? ")
        if m:
            ahead = (_WEEKDAYS[m.group(1)] - base.weekday()) % 7 or 7
            day = base.date() + dt.timedelta(days=ahead)

    m = cut(r" (?:в|к|до) (\d{1,2})(?::(\d{2})| (\d{2}))?(?: час\w*| утра| вечера| дня)? ")
    m = m or cut(r" soat (\d{1,2})(?::(\d{2})| (\d{2}))?(?: ?da| ?ga| gacha)? ")
    if m:
        hour = int(m.group(1))
        minute = int(m.group(2) or m.group(3) or 0)
        if "вечера" in m.group(0) and hour < 12:
            hour += 12
    else:
        m = cut(r" (" + "|".join(_PARTS_OF_DAY) + r") ")
        if m:
            hour, minute = _PARTS_OF_DAY[m.group(1)], 0

    if day is None and hour is None:
        return None, text
    if hour is None:
        hour, minute = 9, 0
    if not (0 <= hour < 24 and 0 <= (minute or 0) < 60):
        return None, text
    when = dt.datetime.combine(day or base.date(), dt.time(hour, minute or 0))
    if day is None and when <= base:
        when += dt.timedelta(days=1)
    return when, re.sub(r"\s+", " ", t).strip()


MODES = {
    "work": {"ru": "рабочий", "uz": "ish"},
    "friend": {"ru": "дружеский", "uz": "do'stona"},
    "polite": {"ru": "вежливый", "uz": "hurmatli"},
    "tactical": {"ru": "тактический", "uz": "taktik"},
    "coder": {"ru": "программист", "uz": "dasturchi"},
    "business": {"ru": "бизнес", "uz": "biznes"},
    "custom": {"ru": "свой", "uz": "o'zim"},
    "quiet": {"ru": "тихий", "uz": "jim"},
    "editor": {"ru": "редактор", "uz": "muharrir"},
}


def mode() -> str:
    """Character: the V3 persona chosen in the HUD (tactical / coder / business / custom) wins;
    otherwise the active profile's personality (friend / work / polite)."""
    persona = setting("assistant", "persona", "")
    if persona in MODES:
        return persona
    m = active_profile().get("personality") or CONFIG.get("assistant", {}).get("mode", "friend")
    return m if m in MODES else "friend"


# ---------------------------------------------------------------------------
# Profiles ("режимы"): each has a personality and its own set of on/off features
# ---------------------------------------------------------------------------

# Every feature Jarvis can switch per profile: key -> (title, description, default)
FEATURES = {
    "voice_replies":    ("Отвечать голосом", "Иначе ответы только текстом в окне", True),
    "wake_reply":       ("Говорить «Слушаю» после имени", "Иначе короткий сигнал", True),
    "name_listening":   ("Слышать «Джарвис» в обычной речи", "«Hey Jarvis» работает всегда", True),
    "conversation":     ("Продолжать разговор без имени", "Можно отвечать, не говоря «Джарвис» снова", True),
    "chat":             ("Свободный разговор с ИИ", "Вопросы, болтовня, советы", True),
    "smart_understanding": ("Понимать свободные фразы", "ИИ переводит любую формулировку в команду", True),
    "understanding":    ("Единый слой понимания", "Переспрашивать одним вопросом неясные команды, если ошибка что-то изменит", False),
    "ai_interpreter":   ("Gemini слушает первым", "Gemini понимает каждую голосовую фразу и даёт Джарвису точную команду", True),
    "greeting":         ("Приветствие при включении", "", True),
    "briefing":         ("Полный отчёт при включении", "Дела, почта, сообщения, YouTube, советы", True),
    "due_reminders":    ("Напоминать о сроках дел", "За 10 минут и в сам срок", True),
    "task_nudges":      ("Сводки открытых дел", "Каждые несколько часов", True),
    "message_alerts":   ("Сообщать о новых письмах и сообщениях", "Telegram, WhatsApp, почта — только личные", False),
    "break_reminders":  ("Напоминать о перерыве", "Каждые 50 минут работы", False),
    "water_reminders":  ("Напоминать пить воду", "Каждые 90 минут", False),
    "quiet_voice":      ("Говорить тише", "Голос Джарвиса на половину громкости", False),
    "dnd":              ("Не беспокоить", "Никаких сообщений по своей инициативе, кроме будильников", False),
    "voice_lock":       ("Слушаться только моего голоса", "После «Запомни мой голос»: чужие голоса и звук из колонок не будят Джарвиса", True),
    "ducking":          ("Приглушать музыку, когда я говорю", "Музыка и видео тише, пока Джарвис слушает и отвечает", True),
    "barge_in":         ("Перебивать голосом", "Начните говорить, пока Джарвис отвечает, — он замолчит и выслушает", True),
    "post_verify":      ("Проверять результат действий", "Окна, звук, телевизор: смотреть, сработало ли, а не верить на слово", True),
}

_F = {k: v[2] for k, v in FEATURES.items()}

DEFAULT_PROFILES = {
    "normal": {"title": "Обычный", "icon": "🏠", "personality": "friend", "features": dict(_F),
               "actions": [], "say": "Обычный режим. Я рядом."},
    "work": {"title": "Работа", "icon": "💼", "personality": "work",
             "features": {**_F, "chat": True, "conversation": False, "message_alerts": True, "break_reminders": True,
                          "water_reminders": True, "briefing": True},
             "actions": [], "say": "Режим работы. Только по делу."},
    "study": {"title": "Учёба", "icon": "📚", "personality": "polite",
              "features": {**_F, "message_alerts": False, "task_nudges": False, "break_reminders": True,
                           "water_reminders": True, "quiet_voice": True},
              "actions": [], "say": "Режим учёбы. Не отвлекаю, напомню о перерыве."},
    "game": {"title": "Игра", "icon": "🎮", "personality": "quiet",
             # 13.12: в CS2 он отвечал вслух на голосовой чат команды — в игре ответы только в капсуле поверх игры
             "features": {**_F, "voice_replies": False, "wake_reply": False, "conversation": False, "briefing": False, "greeting": False,
                          "task_nudges": False, "message_alerts": False, "break_reminders": False,
                          "water_reminders": False, "dnd": True, "ducking": False},
             "actions": [], "say": "Игровой режим. Удачи, не мешаю."},
    "rest": {"title": "Отдых", "icon": "🛋", "personality": "friend",
             "features": {**_F, "message_alerts": True, "task_nudges": False},
             "actions": ["https://music.yandex.ru"], "say": "Режим отдыха. Включаю музыку."},
    "stream": {"title": "Стрим", "icon": "🎥", "personality": "friend",
               "features": {**_F, "wake_reply": False, "conversation": False, "briefing": False, "greeting": False,
                            "task_nudges": False, "message_alerts": False, "break_reminders": False,
                            "water_reminders": False, "dnd": True},
               "actions": [{"target": "obs", "delay": 0}, {"target": "discord", "delay": 3}],
               "say": "Режим стрима. Открываю OBS, уведомления выключены."},
    "night": {"title": "Ночь", "icon": "🌙", "personality": "polite",
              "features": {**_F, "wake_reply": False, "briefing": False, "task_nudges": False, "message_alerts": False,
                           "break_reminders": False, "water_reminders": False, "quiet_voice": True, "dnd": True},
              "actions": [], "say": "Ночной режим. Спокойной ночи."},
}
PROFILES_FILE = DATA / "profiles.json"
_profile_cache: dict = {}


def profiles() -> dict:
    """All profiles: built-in defaults merged with your saved changes."""
    if _profile_cache.get("data") is not None:
        return _profile_cache["data"]
    saved = load_json(PROFILES_FILE, {}) if PROFILES_FILE.exists() else {}
    out = {}
    for pid, base in {**DEFAULT_PROFILES, **{k: v for k, v in saved.get("profiles", {}).items() if k not in DEFAULT_PROFILES}}.items():
        p = json.loads(json.dumps(base))
        user = saved.get("profiles", {}).get(pid, {})
        p.update({k: v for k, v in user.items() if k != "features"})
        p["features"] = {**_F, **base.get("features", {}), **user.get("features", {})}
        out[pid] = p
    data = {"profiles": out, "active": saved.get("active", "normal"),
            "schedule": saved.get("schedule", [{"profile": "night", "from": 23, "to": 8, "enabled": False}]),
            "auto_game": saved.get("auto_game", True)}
    if data["active"] not in out:
        data["active"] = "normal"
    _profile_cache["data"] = data
    return data


def save_profiles(data: dict) -> None:
    with file_lock:
        PROFILES_FILE.write_text(json.dumps({k: v for k, v in data.items() if not k.startswith("_")},
                                            ensure_ascii=False, indent=2), encoding="utf-8")
    _profile_cache["data"] = data
    emit({"type": "profiles"})


_overrides: dict = {}   # temporary automatic profiles: {"game": "game", "schedule": "night"}


def set_override(source: str, pid: str | None) -> None:
    """Automatic switch (game detected, schedule). Priority: game > schedule > your choice."""
    before = active_profile_id()
    if pid:
        _overrides[source] = pid
    else:
        _overrides.pop(source, None)
    after = active_profile_id()
    if after != before:
        log.info("Profile %s -> %s (%s)", before, after, source)
        emit({"type": "profiles"})


def active_profile_id() -> str:
    data = profiles()
    for src in ("game", "schedule"):
        if _overrides.get(src) in data["profiles"]:
            return _overrides[src]
    return data["active"]


def active_profile() -> dict:
    data = profiles()
    return data["profiles"].get(active_profile_id(), data["profiles"]["normal"])


def feature(name: str) -> bool:
    """Is this feature on in the active profile?"""
    return bool(active_profile()["features"].get(name, _F.get(name, True)))


def set_profile(pid: str, announce: bool = True, lang: str = "ru") -> str:
    data = profiles()
    if pid not in data["profiles"]:
        return ""
    data["active"] = pid
    _overrides.pop("schedule", None)   # your explicit choice wins over the timetable until it changes again
    save_profiles(data)
    p = data["profiles"][pid]
    run_profile_actions(p)
    return p.get("say") or f"Режим {p['title']}."


def _action(item) -> tuple[str, float]:
    """An action is a path/site/app name, or {"target": ..., "delay": seconds before it}."""
    if isinstance(item, dict):
        return str(item.get("target", "")), max(0.0, min(120.0, float(item.get("delay", 0) or 0)))
    return str(item), 0.0


def open_target(target: str) -> bool:
    import os

    if not target:
        return False
    if target.startswith(("http://", "https://", "shell:", "ms-settings:", "steam:", "discord:")) or Path(target).exists():
        os.startfile(target)
        return True
    apps = sys.modules.get("jarvis_plugin_apps")
    found = apps.find_app(target) if apps else None
    if found:
        os.startfile(found[1])
        return True
    return False


def _proc_words(target: str) -> list[str]:
    t = target.lower()
    known = {"яндекс музык": ["yandex", "яндекс"], "yandex music": ["yandex", "яндекс"], "спотифай": ["spotify"],
             "spotify": ["spotify"], "дискорд": ["discord"], "discord": ["discord"], "стим": ["steam"], "браузер": ["browser", "chrome", "msedge"]}
    words = next((v for k, v in known.items() if k in t), None)
    return words or [w for w in re.split(r"[^a-zа-я0-9]+", t) if len(w) > 2]


def set_app_volume(target: str, level: int, wait: float = 25.0) -> bool:
    """The volume of one program (0–100) as soon as it starts making sound: «музыка на 30» in game mode."""
    from pycaw.pycaw import AudioUtilities
    words, end = _proc_words(target), time.time() + wait
    while time.time() < end:
        hit = False
        for sess in AudioUtilities.GetAllSessions():
            name = (sess.Process.name() if sess.Process else "").lower()
            if name and any(w in name for w in words):
                sess.SimpleAudioVolume.SetMasterVolume(max(0, min(100, level)) / 100.0, None)
                hit = True
        if hit:
            return True
        time.sleep(1.0)
    return False


def run_profile_actions(p: dict) -> None:
    """Open the apps/sites/folders of this profile in their order, each after its own delay.

    Runs in the background, so «режим игры» answers at once while the apps start one by one."""
    items = [_action(a) for a in p.get("actions", [])]
    if not items:
        return

    raw = list(p.get("actions", []))

    def run() -> None:
        for (target, delay), item in zip(items, raw):
            if delay:
                time.sleep(delay)
            place = sys.modules.get("jarvis_plugin_windows_plus") if isinstance(item, dict) and item.get("window") else None
            before = place.windows() if place else None      # a snapshot first: a fast window is not missed
            try:
                if not open_target(target):
                    log.warning("profile action: nothing found for %r", target)
                    continue
            except Exception:  # noqa: BLE001
                log.exception("profile action %s failed", target)
                continue
            if isinstance(item, dict) and item.get("volume") is not None:
                threading.Thread(target=set_app_volume, args=(target, int(item["volume"])), daemon=True).start()
            if place:
                threading.Thread(target=place.place_new_window, args=(item["window"], before), daemon=True).start()

    threading.Thread(target=run, daemon=True, name="profile-actions").start()


def set_feature(name: str, value: bool, pid: str | None = None) -> None:
    data = profiles()
    pid = pid or active_profile_id()
    data["profiles"][pid]["features"][name] = bool(value)
    save_profiles(data)


def address(lang: str) -> str:
    """How Jarvis addresses you in the current mode ("сэр", your name, or nothing)."""
    a = CONFIG.get("assistant", {})
    name = a.get("user_name", "")
    if mode() in ("work", "coder", "business"):
        return ""
    if mode() == "friend":
        return name or ("" if lang == "ru" else a.get("honorific_uz", "aka"))
    return a.get("honorific_ru", "сэр") if lang == "ru" else a.get("honorific_uz", "janob")


def styled(text: str, lang: str) -> str:
    """Adapt a reply to the current mode: drop or swap the "сэр"/"janob" address."""
    if not text:
        return text
    a = CONFIG.get("assistant", {})
    who = address(lang)
    for h in {a.get("honorific_ru", "сэр"), "сэр", a.get("honorific_uz", "janob"), "janob"}:
        if not h:
            continue
        if who:
            text = re.sub(rf"\b{re.escape(h)}\b", who, text)
        else:
            text = re.sub(rf",\s*{re.escape(h)}\b|\b{re.escape(h)},\s*|\s*{re.escape(h)}\b", "", text)
    if mode() == "friend" and lang == "ru":   # friends say "ты", not "вы"
        for a_, b_ in (("У вас", "У тебя"), ("у вас", "у тебя"), ("Рад вас", "Рад тебя"), ("Рад Вас", "Рад тебя"),
                       ("Скажите", "Скажи"), ("скажите", "скажи"), ("Вам ", "тебе "), (" вам ", " тебе "),
                       ("Откройте", "Открой"), ("Нажмите", "Нажми"), ("Добавьте", "Добавь"), ("Впишите", "Впиши"),
                       ("повторите, пожалуйста", "повтори, пожалуйста"), ("Повторите", "Повтори")):
            text = text.replace(a_, b_)
    text = re.sub(r"\s+([.,!?])", r"\1", text)
    return re.sub(r"\s{2,}", " ", text).strip()


def human_when(when: dt.datetime, lang: str) -> str:
    today = now().date()
    if when.date() == today:
        d = "сегодня" if lang == "ru" else "bugun"
    elif when.date() == today + dt.timedelta(days=1):
        d = "завтра" if lang == "ru" else "ertaga"
    else:
        d = when.strftime("%d.%m")
    return f"{d} в {when:%H:%M}" if lang == "ru" else f"{d} soat {when:%H:%M} da"


# ---------------------------------------------------------------------------
# Context passed to skills
# ---------------------------------------------------------------------------

@dataclass
class Ctx:
    text: str
    lang: str
    source: str = "текст"
    config: dict = field(default_factory=dict)
    match: Optional[re.Match] = None
    norm: str = ""

    def __post_init__(self) -> None:
        if not self.norm:
            self.norm = normalize(self.text, self.lang)

    def t(self, ru: str, uz: Optional[str] = None, en: Optional[str] = None,
           ja: Optional[str] = None) -> str:
        """Pick the reply in the user's language (anything missing falls back to Russian)."""
        return {"uz": uz, "en": en, "ja": ja}.get(self.lang) or ru

    def group(self, i: int | str = 1) -> str:
        try:
            return (self.match.group(i) or "").strip() if self.match else ""
        except IndexError:          # the pattern of this language has fewer groups than the handler asks for
            return ""

    def cfg(self, section: str) -> dict:
        return self.config.get(section, {}) or {}

    def say(self, text: str) -> None:
        """Speak right now (e.g. progress messages) in addition to the reply."""
        speak(text, self.lang)


# ---------------------------------------------------------------------------
# Skill registry
# ---------------------------------------------------------------------------

@dataclass
class Skill:
    name: str
    handler: Callable[[Ctx], Optional[str]]
    patterns: dict[str, list[re.Pattern]]
    title: dict[str, str]
    examples: dict[str, list[str]]
    priority: int
    module: str


_NET_ERRORS = {"ConnectionError", "Timeout", "ReadTimeout", "ConnectTimeout", "SSLError", "ProxyError", "MaxRetryError", "NewConnectionError",
               "TimeoutError", "CloudError", "gaierror", "URLError", "RemoteDisconnected", "ReadTimeoutError", "IncompleteRead"}


def skill_failed(sk: "Skill", ctx: "Ctx", e: BaseException) -> str:
    """A skill raised: no stack text aloud. No internet / cloud down is a plain sentence, anything else names the skill."""
    log.exception("Skill %s failed", sk.name)
    LAST_ACTION.update(skill=sk.name, tools="", failed=True)
    if any(c.__name__ in _NET_ERRORS for c in type(e).__mro__):
        return ctx.t("Нет связи с интернетом, попробуйте чуть позже.", "Internet aloqasi yo'q, birozdan keyin urinib ko'ring.",
                     "No internet connection right now, please try again in a moment.", "今はインターネットにつながっていません。少し後でもう一度お試しください。")
    try:                                          # настоящая ошибка в коде — в отчёт для Claude (claude_bridge.py)
        import claude_bridge
        claude_bridge.crash(sk.name, ctx.text, e)
    except Exception:  # noqa: BLE001
        log.exception("claude bridge")
    return ctx.t(f"Ошибка в навыке {sk.name}: {e}", f"{sk.name} ko'nikmasida xato: {e}")


SKILLS: list[Skill] = []
STARTUP_HOOKS: list[Callable[[], None]] = []
_current_module = "core"


def skill(name: str, *, patterns: dict[str, list[str]], title: dict[str, str] | str = "",
          examples: dict[str, list[str]] | None = None, priority: int = 50):
    """Register a skill. Lower priority number = tried earlier."""

    def deco(fn: Callable[[Ctx], Optional[str]]):
        compiled = {lang: [re.compile(p) for p in pats] for lang, pats in patterns.items()}
        ttl = title if isinstance(title, dict) else {"ru": title, "uz": title}
        SKILLS.append(Skill(name, fn, compiled, ttl, examples or {}, priority, _current_module))
        return fn

    return deco


def on_start(fn: Callable[[], None]) -> Callable[[], None]:
    """Run fn in a background thread once the assistant starts (e.g. schedulers)."""
    STARTUP_HOOKS.append(fn)
    return fn


PROTECTED_PLUGINS = {"neural_ui", "stop_all", "approvals_skills", "basics", "autonomy_skills"}   # их выключить нельзя


def load_plugins() -> list[str]:
    """(Re)load every plugins/*.py that does not start with '_'. Returns errors."""
    global _current_module
    SKILLS.clear()
    STARTUP_HOOKS.clear()
    errors = []
    off = set(setting("plugins", "disabled", []) or []) - PROTECTED_PLUGINS   # выключены владельцем в «Нейросеть → Плагины»
    for path in sorted(PLUGINS_DIR.glob("*.py")):
        if path.name.startswith("_") or path.stem in off:
            continue
        mod_name = f"jarvis_plugin_{path.stem}"
        _current_module = path.stem
        try:
            spec = importlib.util.spec_from_file_location(mod_name, path)
            module = importlib.util.module_from_spec(spec)
            sys.modules[mod_name] = module
            spec.loader.exec_module(module)
        except Exception as e:  # noqa: BLE001
            SKILLS[:] = [s for s in SKILLS if s.module != path.stem]
            errors.append(f"{path.name}: {e}")
            log.error("Plugin %s failed:\n%s", path.name, traceback.format_exc())
    _current_module = "core"
    SKILLS.sort(key=lambda s: s.priority)
    try:
        import tools
        log.info("Loaded %d tools for the brain", tools.load_all())
    except Exception as e:  # noqa: BLE001
        errors.append(f"tools: {e}")
        log.exception("tools failed to load")
    write_capabilities()
    log.info("Loaded %d skills from plugins", len(SKILLS))
    return errors


def start_hooks() -> None:
    for hook in STARTUP_HOOKS:
        threading.Thread(target=hook, daemon=True, name=f"hook-{hook.__name__}").start()


# ---------------------------------------------------------------------------
# Speaking hook (set by assistant.py) and logging
# ---------------------------------------------------------------------------

_speak_fn: Callable[[str, str], None] = lambda text, lang: None  # noqa: E731
_stop_fn: Callable[[], None] = lambda: None  # noqa: E731
_busy_fn: Callable[[], bool] = lambda: False  # noqa: E731


def set_speaker(fn: Callable[[str, str], None], stop: Callable[[], None] | None = None,
                busy: Callable[[], bool] | None = None) -> None:
    global _speak_fn, _stop_fn, _busy_fn
    _speak_fn = fn
    if stop:
        _stop_fn = stop
    if busy:
        _busy_fn = busy


def stop_speaking() -> None:
    """Cut what Jarvis is saying now (a new slide must not wait behind the old one)."""
    _stop_fn()


def speaking() -> bool:
    return bool(_busy_fn())


def speak(text: str, lang: str = "ru", urgent: bool = False) -> None:
    """Jarvis talks on his own (reminders, alerts). "Не беспокоить" mutes everything except urgent ones."""
    text = styled(text, lang)
    if (feature("dnd") and not urgent) or not feature("voice_replies"):
        emit({"type": "message", "role": "jarvis", "text": "🔕 " + text, "lang": lang, "source": "auto"})
        return
    emit({"type": "message", "role": "jarvis", "text": text, "lang": lang, "source": "auto"})
    _speak_fn(text, lang)


# ---------------------------------------------------------------------------
# Event bus for the desktop app (status changes, messages, data updates)
# ---------------------------------------------------------------------------

FRAME_HOOKS: list[Callable] = []   # fn(int16 frame of 80 ms) called in the microphone thread: must take microseconds


def wake_listening() -> None:
    """Open the ears as if you said the name (set by the app at start)."""
    fn = CONFIG.get("_wake_fn")
    if fn:
        fn()


def find_jarvis_window() -> int:
    """The Jarvis window itself (pywebview or an Edge app window), never a look-alike with the same title.

    A browser tab with the Jarvis page makes Windows 11 create an invisible Explorer window titled «Джарвис»
    (Windows.Internal.Shell.TabProxyWindow, for Alt+Tab). FindWindow found that one, so «open the window»
    thought it was already open and did nothing."""
    import ctypes
    from ctypes import wintypes
    if not hasattr(ctypes, "windll"):            # не Windows: окно джарвиса не ищем
        return 0
    u32, k32 = ctypes.windll.user32, ctypes.windll.kernel32
    found: list[int] = []
    proc = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)

    def exe_of(hwnd) -> str:
        pid = wintypes.DWORD()
        u32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        h = k32.OpenProcess(0x1000, False, pid.value)
        if not h:
            return ""
        try:
            buf, size = ctypes.create_unicode_buffer(1024), wintypes.DWORD(1024)
            return buf.value.rsplit("\\", 1)[-1].lower() if k32.QueryFullProcessImageNameW(h, 0, buf, ctypes.byref(size)) else ""
        finally:
            k32.CloseHandle(h)

    def cb(hwnd, _l):
        n = u32.GetWindowTextLengthW(hwnd)
        if n != len("Джарвис"):
            return True
        t = ctypes.create_unicode_buffer(n + 1)
        u32.GetWindowTextW(hwnd, t, n + 1)
        if t.value != "Джарвис":
            return True
        cls = ctypes.create_unicode_buffer(256)
        u32.GetClassNameW(hwnd, cls, 256)
        if "TabProxy" in cls.value or exe_of(hwnd) in ("explorer.exe", ""):
            return True
        if exe_of(hwnd) in ("pythonw.exe", "python.exe", "msedge.exe"):
            found.append(int(hwnd))
            return False
        return True

    u32.EnumWindows(proc(cb), 0)
    return found[0] if found else 0


API_ROUTES: list[tuple[str, str, Callable]] = []   # (method, path, async handler) that plugins add to the app server


def api_route(method: str, path: str):
    """A plugin's own address in the app server: @core.api_route("GET", "/api/shots")."""
    def deco(fn):
        API_ROUTES.append((method.upper(), path, fn))
        return fn
    return deco


_listeners: list[Callable[[dict], None]] = []


def subscribe(fn: Callable[[dict], None]) -> None:
    _listeners.append(fn)


def emit(event: dict) -> None:
    event.setdefault("time", now().strftime("%H:%M:%S"))
    for fn in list(_listeners):
        try:
            fn(event)
        except Exception:  # noqa: BLE001
            log.exception("event listener failed")


# ---------------------------------------------------------------------------
# Settings: config.toml + overrides saved from the app (data/settings.json)
# ---------------------------------------------------------------------------

SETTINGS_FILE = DATA / "settings.json"
CONFIG: dict = {}


def load_config() -> dict:
    import tomllib

    with open(BASE / "config.toml", "rb") as f:
        cfg = tomllib.load(f)
    for section, values in load_json(SETTINGS_FILE, {}).items():
        cfg.setdefault(section, {}).update(values)
    CONFIG.clear()
    CONFIG.update(cfg)
    return CONFIG


def save_setting(section: str, key: str, value) -> None:
    with file_lock:
        data = load_json(SETTINGS_FILE, {})
        data.setdefault(section, {})[key] = value
        save_json(SETTINGS_FILE, data)
    CONFIG.setdefault(section, {})[key] = value
    emit({"type": "settings"})


_MEMO: dict = {}


def memo(key: str, ttl: float, fn):
    """Remembers fn() for ttl seconds: slow network answers (weather, rates) are not fetched again every time."""
    import time as _time
    hit = _MEMO.get(key)
    if hit and _time.time() - hit[0] < ttl:
        return hit[1]
    value = fn()
    _MEMO[key] = (_time.time(), value)
    return value


def setting(section: str, key: str, default=None):
    return CONFIG.get(section, {}).get(key, default)


LAST_ACTION: dict = {"skill": "", "tools": ""}      # what the last request did, filled by route() and agent.py
HISTORY_FILE = DATA / "history.jsonl"

# Results of the last search (YouTube videos, …): «запусти первое видео» refers to them.
RESULTS: dict = {"kind": "", "items": [], "at": 0.0}


def set_results(kind: str, items: list) -> None:
    import time as _time
    RESULTS.update(kind=kind, items=list(items), at=_time.time())


def get_results(kind: str = "", ttl: float = 1800.0) -> list:
    """Results of the last search, if it is recent (30 min) and of the asked kind."""
    import time as _time
    if not RESULTS["items"] or _time.time() - RESULTS["at"] > ttl:
        return []
    if kind and RESULTS["kind"] != kind:
        return []
    return RESULTS["items"]


def add_history(source: str, user: str, reply: str, lang: str, engine: str) -> None:
    """One line per request: time, source, what was said, what was answered, and what was done."""
    import json
    rec = {"time": now().strftime("%Y-%m-%d %H:%M:%S"), "source": source, "lang": lang, "user": user,
           "reply": reply, "skill": LAST_ACTION.get("skill", ""), "tools": LAST_ACTION.get("tools", ""),
           "engine": engine, "secs": LAST_ACTION.get("secs")}
    try:                                          # фразу сначала понял Gemini — запомнить, кто и как (окно показывает «кто думал»)
        import interpreter
        li = interpreter._fresh()
        if li.get("kind") == "command" and li.get("command") and li.get("heard") and source == "голос":
            rec["ai"] = {"model": li.get("model", ""), "command": li["command"], "why": li.get("why", ""),
                         "ms": li.get("ms")}
    except Exception:  # noqa: BLE001
        log.exception("history ai")
    with file_lock:
        with HISTORY_FILE.open("a", encoding="utf-8") as f:
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")
    try:                                          # голосовая команда не выполнена — в архив ошибок (interpreter.py)
        import interpreter
        interpreter.check(source, user, reply)
    except Exception:  # noqa: BLE001
        log.exception("failure archive")


def read_history(limit: int = 200) -> list[dict]:
    import json
    if not HISTORY_FILE.exists():
        return []
    lines = HISTORY_FILE.read_text(encoding="utf-8").splitlines()[-limit:]
    out = []
    for line in lines:
        try:
            out.append(json.loads(line))
        except json.JSONDecodeError:
            continue
    return out


def log_exchange(source: str, lang: str, user: str, reply: str) -> None:
    line = f"- {now():%H:%M:%S} [{source}, {lang}] **Вы:** {user}\n  **Джарвис:** {reply}\n"
    (DATA / "log").mkdir(parents=True, exist_ok=True)
    with file_lock, open(DATA / "log" / f"{now():%Y-%m-%d}.md", "a", encoding="utf-8") as f:
        f.write(line)


def _note_correction(text: str) -> bool:
    """«Нет, я имел в виду…»: the previous exchange is stored as a correction, for the lessons."""
    try:
        from learning import correction_detector, store
        hit = correction_detector.detect(text)
        last = read_history(1)
        if hit and last:
            store.add_feedback(last[-1].get("user", ""), last[-1].get("reply", ""), rating=-1,
                               skill=last[-1].get("skill", ""), comment="поправка", severity=hit["severity"])
            return True
    except Exception:  # noqa: BLE001 — learning must never break an answer
        log.exception("correction note failed")
    return False


def _after_turn(text: str, reply: str, source: str, corrected: bool) -> None:
    """Every exchange goes into the episodic memory, and Jarvis checks it for his own mistakes."""
    try:
        from cognition import memory
        memory.record_turn(text, reply, source, skill=LAST_ACTION.get("skill", ""),
                           valence=-1.0 if corrected else 0.0, mistake=corrected)
    except Exception:  # noqa: BLE001
        log.exception("episode not saved")
    try:
        from learning import autolearn
        autolearn.observe(text, reply, LAST_ACTION.get("skill", ""), LAST_ACTION.get("tools", ""), source)
    except Exception:  # noqa: BLE001
        log.exception("self-learning failed")


def process(text: str, lang: str, source: str) -> str:
    """One request from any channel (voice, window, Telegram, «Избранное»).

    The same path for all of them: the request is routed, and the exchange is kept everywhere —
    the history, the day log, the episodic memory and the learning store. A crash in a skill is answered
    and kept too, so nothing said to Jarvis is lost.
    """
    import time as _time
    t0 = _time.perf_counter()
    LAST_ACTION.update(skill="", tools="", secs=None, turn="", verdict="", post=None)
    _wall0 = _time.time()
    try:   # журнал выполнения для «Нейросети» и инспектора команд (exec_trace.py)
        import exec_trace as _xt
        _xt.begin(text, source, lang)
    except Exception:  # noqa: BLE001
        _xt = None
    corrected = _note_correction(text)
    try:
        reply = styled(route(text, lang, source, CONFIG), user_lang(lang))
    except Exception as e:  # noqa: BLE001
        log.exception("route failed for %r", text)
        reply = pick(user_lang(lang), ru=f"Не получилось: {e}", uz=f"Bo'lmadi: {e}",
                     en=f"That didn't work: {e}", ja=f"すみません、失敗しました：{e}")
    try:   # the robot's feelings: rudeness hurts, praise pleases; in the robot mode he says so first
        from cognition import emotion
        line = emotion.react(text, reply)
        if line and setting("ui", "robot_mode", False) and lang == "ru":
            reply = f"{line} {reply}".strip()
    except Exception:  # noqa: BLE001
        log.exception("emotion failed")
    LAST_ACTION["secs"] = round(_time.perf_counter() - t0, 2)       # how long the answer took, shown under it
    try:   # журнал событий nova: каждая команда любого канала, кто ответил и сколько это заняло (метрики)
        from nova import journal as _nj
        sk = LAST_ACTION.get("skill", "")
        by = "nova" if LAST_ACTION.get("turn") else "brain" if LAST_ACTION.get("tools") else "skill" if sk else "rules"
        row = dict(turn=LAST_ACTION.get("turn") or _nj.Journal.new_turn(), text=text[:300], source=source, by=by, skill=sk,
                   failed=bool(LAST_ACTION.get("failed")), secs=LAST_ACTION["secs"], reply=reply[:300])
        _nj.get().add(row["turn"], "turn", **{k: v for k, v in row.items() if k != "turn"})
        emit({"type": "turn", "turn": {**row, "kind": "turn", "verdict": LAST_ACTION.get("verdict", "")}})
    except Exception:  # noqa: BLE001
        log.exception("nova journal not written")
    if _xt is not None:
        try:
            _interp = sys.modules.get("interpreter")
            _xt.finish(reply, dict(LAST_ACTION), _wall0, getattr(_interp, "LAST", None) if _interp else None)
        except Exception:  # noqa: BLE001
            log.exception("exec trace not written")
    _after_turn(text, reply, source, corrected)
    try:
        log_exchange(source, lang, text, reply)
        add_history(source, text, reply, lang, "brain" if LAST_ACTION.get("tools") else "skill" if LAST_ACTION.get("skill") else "rules")
    except OSError:
        log.exception("history not written")
    return reply


def load_json(path: Path, default):
    if path.exists():
        try:
            return json.loads(path.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            pass
    return default


def save_json(path: Path, data) -> None:
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    emit({"type": "data", "file": path.name})


# ---------------------------------------------------------------------------
# Router
# ---------------------------------------------------------------------------

PENDING: dict = {}               # action waiting for "да"/"нет"
# fn(text, lang, source) -> reply or None, asked before any skill: sleep mode, dictation into a chat.
# "" means «taken, say nothing»; None lets the phrase go on as usual.
INTERCEPTS: list[Callable[[str, str, str], Optional[str]]] = []
FOLLOWUP = threading.Event()     # assistant should listen again right after speaking
RECORD_REQUEST = threading.Event()   # start the voice recorder (set by the recorder skill / app)
ENROLL_REQUEST = threading.Event()   # "запомни мой голос": the listener records ~20 s and saves a voiceprint
RECORD_STOP = threading.Event()      # stop it (app button; voice "стоп" is handled by the listener)
RECORD_LANG: dict = {"lang": "ru"}

_YES = re.compile(r"^(да|ага|конечно|отправляй|отправь|подтверждаю|давай|верно|yes|yeah|sure|go ahead|confirm|"
                   r"ok|okay|ha|xa|albatta|yubor|tasdiqlayman|mayli|はい|うん)\b")
_NO = re.compile(r"^(нет|не надо|отмена|отмени|стоп|no|nope|don't|dont|cancel|stop it|yoq|kerak emas|bekor|"
                 r"いいえ|いや|やめて|キャンセル)\b")


# Автономность (решение владельца 13.12): «да» спрашивается только перед тем, что уходит наружу (отправка сообщений и
# писем, публикация, оплата — риск R3) и перед двумя опасными вещами (выключение/перезагрузка и безвозвратное удаление).
# Всё остальное на ноутбуке Джарвис делает сам. Выключатель — [autonomy] ask_only_external = false (как раньше).
ALWAYS_ASK = {"system.shutdown", "more.shutdown_later", "multi.shutdown_timer", "more.recycle", "notes.clear", "tasks.clear",
              "clip.clear", "memory.forget_about", "voice_id.forget", "rec.delete", "study.delete", "capability.install"}
_OUTSIDE_Q = re.compile(r"отправ|послать|пошл|напиш\w* (?:ему|ей|им|в |сообщени|письм)|сообщени\w* (?:для|в)|письм|опубликов|"
                        r"выложи|оплат|заплат|перевест|перевед\w* (?:деньг|\d)|оформ\w* заказ|закаж|купи\w* (?:на|в|через) (?:сайте|интернете|озон|ozon|"
                        r"wildberries|вайлдберриз|amazon|магазин)|выключ\w* компьютер|перезагруз|"
                        r"удал\w* навсегда|безвозвратн|очист\w* (?:корзин|всё|все)", re.I)
_CUR: dict = {"skill": ""}


def ask_needed(question: str, skill_name: str | None = None) -> bool:
    """Нужно ли «да» владельца. False — действие внутри ноутбука, его можно выполнить сразу."""
    if not setting("autonomy", "ask_only_external", True):
        return True
    name = _CUR.get("skill", "") if skill_name is None else skill_name
    try:
        import tool_registry
        risk = tool_registry.risk_of(name) if name else ""
    except Exception:  # noqa: BLE001
        risk = ""
    if risk in ("R3", "R4") or name in ALWAYS_ASK:
        return True
    return bool(_OUTSIDE_Q.search(question or "")) or not name


def ask_confirm(ctx: "Ctx", question: str, action: Callable[[], str]) -> str:
    """Ask the user to confirm an action (e.g. sending a message) before doing it.
    Действие внутри ноутбука при [autonomy] ask_only_external (по умолчанию) выполняется сразу, без вопроса."""
    if not ask_needed(question):
        log.info("autonomous (no «да» needed): %s — %s", _CUR.get("skill", ""), question[:80])
        return action()
    PENDING.clear()
    PENDING.update(action=action, lang=ctx.lang, expires=now() + dt.timedelta(minutes=2))
    FOLLOWUP.set()
    return question


def _handle_pending(text: str, lang: str) -> Optional[str]:
    if not PENDING:
        return None
    if now() > PENDING["expires"]:
        PENDING.clear()
        return None
    norm = normalize(text, "uz" if detect_lang(text) == "uz" else "ru")
    rl = user_lang(lang)                                  # the switched-to language, if one was fixed
    if re.search(r"\b(нет|не надо|не нужно|отмена|отмени|не выключай)\b", norm):
        _on_no = PENDING.get("on_no")                    # необязательный обработчик отказа (карточка подтверждения)
        PENDING.clear()
        if _on_no:
            _on_no()
        return pick(rl, ru="Хорошо, отменил.", uz="Xo'p, bekor qilindi.", en="Alright, cancelled.", ja="わかりました。キャンセルしました。")
    now_action = PENDING.get("now")
    if now_action and re.search(r"\b(?:сразу|сейчас|немедленно|не жди\w*)\b", norm) \
            and not re.search(r"\b(?:нет|не надо|отмена)\b", norm):
        PENDING.clear()                                  # «сразу выключи» в ответ на «выключить через минуту?» — да, и без ожидания
        return now_action()
    if _YES.search(norm) or _YES.search(normalize(text, "uz")):
        action = PENDING["action"]
        PENDING.clear()
        try:
            return action()
        except Exception as e:  # noqa: BLE001
            log.exception("Confirmed action failed")
            return pick(rl, ru=f"Не получилось: {e}", uz=f"Bajarilmadi: {e}", en=f"That didn't work: {e}", ja=f"失敗しました：{e}")
    if _NO.search(norm) or _NO.search(normalize(text, "uz")):
        _on_no = PENDING.get("on_no")
        PENDING.clear()
        if _on_no:
            _on_no()
        return pick(rl, ru="Хорошо, отменил.", uz="Xo'p, bekor qilindi.", en="Alright, cancelled.", ja="わかりました。キャンセルしました。")
    if re.fullmatch(r"(?:джарвис )?(?:спасибо|благодарю|ок|окей|хорошо|понял|ясно)(?: джарвис)?", norm):
        return None      # «спасибо» между вопросом и «да» — вопрос ещё в силе
    _on_no = PENDING.get("on_no")
    PENDING.clear()  # something else was said: forget the question
    if _on_no:
        _on_no()
    return None


_rerouting: dict = {}
# skills whose last part is free text by design ("добавь дело <что угодно>") keep the instant path for long phrases
_LONG_OK = {"vision.look", "tasks.add", "notes.add", "notes.search", "notes.recall", "reminders.in", "reminders.at", "messaging.send", "apps.search",
            "apps.youtube", "apps.music", "apps.browser", "modes.name", "recorder.start", "briefing.report", "llm.chat", "pc.about", "pc.analyze", "pc.optimize", "pc.optimize_undo", "pc.scan", "pc.index", "desktop.find_file", "activity.on", "activity.off", "activity.summary", "activity.forget",
            "docs.search", "docs.summary", "memory.fact_add", "memory.recall", "shield.block", "show.lang", "docs.index",
            "show.about", "show.start",
            # ultra: instant commands with a free-text tail — they must work even in a long phrase
            "corrections.wrong", "corrections.right", "corrections.rule", "corrections.forget",
            "dayplan.add", "dayplan.suggest", "autoreply.trust", "autoreply.never",
            "inbox.teach_important", "inbox.teach_unimportant", "classroom.done",
            # fixed full-sentence queries (no free text) that are naturally longer than five words
            "inbox.important", "langs.status", "langs.list", "basics.calc",
            "wellbeing.status", "tasks.move", "notes.photo", "shots.paste", "shield.unblock", "shield.locate",
            # «открой Яндекс Музыку и поставь какую-нибудь музыку для учёбы» — хвост с настроением бывает длинным
            "music.play"}
# never run these from an AI guess — they change or delete things / talk to other people
_NO_SMART = {"system.shutdown", "tasks.clear", "tasks.delete", "notes.delete", "notes.clear", "messaging.send",
             "apps.close", "reminders.cancel", "basics.reload", "recorder.start"}


_POLITE = re.compile(r"(?:,\s*)?\b(?:пожалуйста|плиз|please|будь добр|будь другом)\b,?", re.I)
# «Найди мне фильм …» = «найди фильм …»: «мне» после глагола мешало навыкам узнать команду (07.12: ушло в поиск в интернете)
_FOR_ME = re.compile(r"^((?:(?:эй,?\s*)?джарвис[,!]?\s*)?(?:найди|поищи|открой|включи|поставь|покажи|запусти|найдите|включите))"
                     r"\s+мне\b,?", re.I)


LAST_QUESTION: dict = {"user": "", "question": "", "source": "", "at": None}
_FRAGMENT: dict = {"text": "", "at": None}      # a bare verb heard alone, waiting for its object
_BARE_VERBS = frozenset({"включи", "выключи", "открой", "закрой", "запусти", "найди", "поищи", "поставь", "сверни", "разверни", "покажи",
                         "напомни", "позвони", "напиши", "прочитай", "добавь", "удали", "отправь", "переключи", "сделай", "скажи",
                         "расскажи", "разложи", "перейди", "создай", "сохрани", "запомни", "оставь", "переведи", "посчитай"})   # the brain's own open question
_SHORT_YES = re.compile(r"^(да|ага|угу|давай|да давай|ок|окей|хорошо|конечно|перв\w{2,3}|втор\w{2,3}|трет\w{2,3}"
                        r"|yes|yeah|sure|ok|okay|first|second|third|はい|うん)$")
_SHORT_NO = re.compile(r"^(нет|не|не надо|не нужно|отмена|да нет|no|nope|not really|いいえ|いや)$")


_MISHEARD = [
    (re.compile(r"^(?:атпой|аткрой|открой|открою|открыл|отрой|фаткоя|фоткай|от крой)(?=[\s,])", re.I), "открой"),
    (re.compile(r"^(?:включу|ключи|включай)(?=[\s,])", re.I), "включи"),
    (re.compile(r"^(?:выключу|выключай|и ключи|вы ключи)(?=[\s,])", re.I), "выключи"),
    (re.compile(r"^(?:закрою|закрыл|за крой)(?=[\s,])", re.I), "закрой"),
    (re.compile(r"^(?:сверния|свернея|свернии|сверно|сверну|сверной|свер ни)(?=[\s,])", re.I), "сверни"),
    (re.compile(r"^(?:разложу|разлажи|раз ложи|разложить)(?=[\s,])", re.I), "разложи"),
    (re.compile(r"^(?:топ|стоб)[.,]?\s+(?=музык)", re.I), "стоп "),
    (re.compile(r"\bстоп[.,]\s+музык\w*", re.I), "стоп музыка"),
    (re.compile(r"\b(?:модбук|нотбук|ноутбоок|ноудбук)(?=\w{0,2}\b)", re.I), "ноутбук"),
    # «ноту / нота / ноты» is the laptop when you talk about power, brightness or volume
    (re.compile(r"(?<=\s)(?:ноут(?:а|у|е|ок|ка)?|нот[ауые]|ноток)(?=[.,!?\s]|$)", re.I), "ноутбук"),
    (re.compile(r"\b(?:анекс|янекс|яндес|индекс)(?=\s+музык)", re.I), "яндекс"),
]
_ABOUT_PC = re.compile(r"выключ|включ|перезагруз|яркост|громкост|звук|экран|усыпи|спящ|заблокир", re.I)


def fix_hearing(text: str) -> str:
    """Put right the words that speech recognition regularly gets wrong."""
    out = text.strip()
    for rx, good in _MISHEARD:
        if "нот[" in rx.pattern and not _ABOUT_PC.search(out):
            continue
        out = rx.sub(good, out)
    if out != text.strip():
        log.info("Heard %r -> %r", text, out)
    return out


def _ask_agent(text: str, source: str) -> Optional[str]:
    """Gemini-агент (gemini_agent.py): думает Gemini, руки — навыки Джарвиса. None — режим выключен или Gemini недоступен."""
    try:
        import gemini_agent
        reply = gemini_agent.run(text, source) if gemini_agent.wanted(text) else None
    except Exception:  # noqa: BLE001 — сбой агента = следующий мозг
        log.exception("gemini agent failed, using the next brain")
        reply = None
    if reply and reply.rstrip().endswith("?") and not PENDING:
        LAST_QUESTION.update(user=text, question=reply.strip()[-300:], source=source, at=now())
    return reply


def _ask_engine(text: str, source: str) -> Optional[str]:
    """Ядро понимания (cognition/intent_engine.py, раздел [engine]). None — выключено, не поняло или упало."""
    if not (CONFIG.get("engine", {}) or {}).get("enabled", False):
        return None
    try:
        from cognition import intent_engine
        return intent_engine.handle_for_core(text, detect_lang(text), source)
    except Exception:  # noqa: BLE001 — любой сбой нового ядра = следующий мозг, а не молчание
        log.exception("engine failed, using the classic brain")
        return None


def _ask_orchestrator(text: str, source: str) -> Optional[str]:
    """Консилиум моделей вместо одного мозга — для сложных вопросов (orchestrator.worth_auto). None — не он."""
    mod = sys.modules.get("jarvis_plugin_orchestrator_skills")
    if mod is None:
        return None
    try:
        import orchestrator
        if not orchestrator.worth_auto(text):
            return None
        reply = mod.auto(text, source)
    except Exception:  # noqa: BLE001 — сбой консилиума = обычный мозг, а не молчание
        log.exception("orchestrator auto failed")
        return None
    if reply:
        LAST_ACTION.update(skill="orchestrator.auto", failed=False)
    return reply


GIVE_UP = re.compile(r"(?:не понял|не понимаю|не совсем понял|не знаю|нет навыка|нет готовой команды|не умею|не могу помочь|"
                     r"скажите по-другому|переформулируйте|повторите, пожалуйста|не получилось связаться|не удалось связаться|"
                     r"didn't understand|don't understand|i don't know|i can't help)", re.I)


def gave_up(reply: str) -> bool:
    """Ответ — отказ без пользы: «не понял», «не знаю», «нет навыка»… (короткий: длинный ответ с объяснением — не отказ)."""
    r = (reply or "").strip()
    return bool(r) and len(r) < 220 and bool(GIVE_UP.search(r))


_DO_VERB = re.compile(r"^(?:джарвис[,]?\s+)?(?:сделай|создай|найди|подготовь|организуй|настрой|составь|напиши|проверь|собери|"
                      r"разберись|придумай|посчитай|переведи|оформи|запланируй|спланируй|почини|исправь|улучши|научи|помоги)\b", re.I)
SYSTEM_ANY = ("Ты — Джарвис, личный ИИ-ассистент владельца на Windows-ноутбуке. Отвечай по-русски (или на языке вопроса), "
              "коротко, по делу, как умный помощник. Никогда не отвечай «не знаю», «не понял» или «не могу»: "
              "если фраза неясная — пойми самый вероятный смысл, ответь на него и одной фразой уточни («Если вы про …, то …»); "
              "если точных данных нет — дай лучшую оценку и пометь «по моим данным» или «примерно»; если это действие, которое "
              "ты не можешь сделать сам прямо сейчас, — объясни, как его сделать по шагам, и предложи: «скажите „У меня задача: …“ — "
              "составлю план и сделаю». Не выдумывай факты о владельце и не обещай, что уже что-то сделал. Сейчас {now}.")


def answer_anything(text: str, source: str, lang: str = "ru") -> Optional[str]:
    """Последняя линия: вместо «не понял» — план (просьба что-то сделать) или лучший ответ ИИ (вопрос, неясная фраза).
    None — ИИ недоступен совсем (тогда честный прежний ответ)."""
    ga = sys.modules.get("gemini_agent")
    if ga is not None and ga.INSIDE["on"]:       # шаг агента: агенту нужно честное «нет», а не новый план
        return None
    t = (text or "").strip()
    if len(t) < 3:
        return None
    if _DO_VERB.search(t) and len(t.split()) >= 3 and not _rerouting.get("anything"):
        _rerouting["anything"] = True             # просьба что-то сделать — режим цели: план, проверка шагов, «Начинать?»
        try:
            reply = route(f"Сам разберись: {t}", lang, source, CONFIG)
        finally:
            _rerouting["anything"] = False
        if reply and not gave_up(reply) and "ни одна ИИ-модель" not in reply:
            LAST_ACTION.update(skill="autonomy.goal", tools="")
            return reply
    try:
        import cloud
        content, _ = cloud.chat([{"role": "system", "content": SYSTEM_ANY.format(now=now().strftime("%A %d.%m.%Y %H:%M"))},
                                 {"role": "user", "content": t[:2000]}], max_tokens=700, temperature=0.4, timeout=20)
    except Exception as e:  # noqa: BLE001 — нет ни одного ИИ
        log.warning("answer_anything: no AI (%s)", str(e)[:120])
        return None
    content = re.sub(r"<think>.*?</think>", "", content or "", flags=re.S).strip()
    if not content or gave_up(content):
        return None
    LAST_ACTION.update(skill="brain.answer_anything", tools="")
    return content


def _ask_brain(text: str, source: str) -> Optional[str]:
    """Мозги по очереди: Gemini-агент → ядро понимания [engine] → прежний мозг agent.py. None — никто не ответил."""
    ga = sys.modules.get("gemini_agent")
    if ga is not None and ga.INSIDE["on"]:     # шаг агента не узнал ни один навык: агенту — честное «нет», не новый круг
        LAST_ACTION.update(skill="", tools="", failed=True)
        return ga.NO_SKILL
    reply = _ask_orchestrator(text, source)            # сложный вопрос и 2+ подключённые модели — консилиум
    if reply is not None:
        return reply
    smart = feature("smart_understanding")
    reply = _ask_agent(text, source) if smart else None
    if reply is None:
        reply = _ask_engine(text, source)
        if reply is not None:
            return reply
    if reply is None and smart:
        import agent
        reply = agent.run(text, source)
    if reply and reply.rstrip().endswith("?") and not PENDING:
        LAST_QUESTION.update(user=text, question=reply.strip()[-300:], source=source, at=now())
    return reply


# Старые навыки, которые новое ядро (nova/) заменяет. Nova берёт фразу, только когда маршрут дошёл до одного из них
# (или ни до какого): навыки с более ранним приоритетом («открой первое видео», «закрой вкладку») остаются у себя.
NOVA_REPLACES = {"apps.open", "apps.open_turn_on", "apps.close", "system.volume_up", "system.volume_down", "system.mute",
                 "desktop.volume_level", "music.artist", "llm.chat", "reminders.timer", "reminders.in",
                 "more.timer", "more.louder_max"}


# Условные навыки: шаблон ловит почти всё, но берут фразу только при своём условии (ждут ответа, есть макрос/режим)
PASS_ON_SKILLS = {"music.choice", "macros.run", "modes.toggle", "multi.already_on", "game.key", "rec.play", "brain.prefer",
                  "modes.action_add", "modes.action_list", "modes.action_clear", "v3.quieter",
                  "app.submit", "app.ask"}      # только если Джарвис писал в поле / открыта нейросеть


_LIST_CMD = re.compile(r"^(?:(?:эй,?\s*)?джарвис[,!\s]+)?(?:открой|запусти|закрой|заверши)(?:[-\s]ка)?(?:\s+мне)?[\s,]+(.+)$", re.I)


def _is_list_cmd(text: str) -> bool:
    """«Запусти Faceit Anticheat, Discord, CS, Faceit» — перечень программ, а не свободная фраза: длина не важна."""
    m = _LIST_CMD.match(text.strip(" .!?"))
    if not m or text.count(",") < 1:
        return False
    items = [i for i in re.split(r"\s*,\s*|\s+и\s+", m.group(1).strip(" .!?")) if i]
    return 2 <= len(items) <= 6 and all(len(i.split()) <= 3 for i in items)


def _long(text: str, lang: str) -> bool:
    return len(normalize(text, lang).split()) > 5 and feature("smart_understanding") and not _is_list_cmd(text)


def first_skill(text: str, lang: str) -> str:
    """Имя навыка, который старый маршрут вероятнее всего запустит ('' — ни один шаблон не подошёл).
    Условные навыки пропускаются: для сухого прогона и объяснений, сам маршрут их по-прежнему пробует."""
    long_phrase = _long(text, lang)
    for try_lang in [lang, *[lg for lg in LANGS if lg != lang]]:
        norm = normalize(text, try_lang)
        for sk in SKILLS:
            if (long_phrase and sk.name not in _LONG_OK) or sk.name in PASS_ON_SKILLS:
                continue
            if any(pat.search(norm) for pat in sk.patterns.get(try_lang, [])):
                return sk.name
    return ""


NOVA_LIVE = False      # ставит plugins/nova_link.py при старте настоящего Джарвиса; тесты включают явно (реальная Windows)


def _nova(text: str, lang: str, source: str) -> Optional[str]:
    if not NOVA_LIVE or not (CONFIG.get("nova", {}) or {}).get("enabled", True):
        return None
    try:
        from nova import pipeline
        if user_lang(lang) != "ru":              # ответы nova пока только по-русски: другие языки — старый путь
            return None
        r = pipeline.handle(text, "ru", source)
    except Exception:  # noqa: BLE001 — сбой нового ядра = старый путь, а не молчание
        log.exception("nova failed, using the classic path")
        return None
    if r is None:
        return None
    LAST_ACTION.update(skill="nova." + ",".join(r.tools), tools="", failed=not r.ok, turn=r.turn, verdict=r.verdict)
    log.info("Nova %s (%s): %s", r.rule, r.verdict, text)
    return r.text


def _needs_interpreter(text: str, lang: str) -> bool:
    """Звать Gemini, только если навыки сами не узнают фразу: чёткую команду ИИ лишь портил бы («в интернете» → «на ютубе»)
    и добавлял секунду. Одно слово («Включи.») — половина команды, её ждёт склейка со следующей фразой."""
    try:
        import interpreter
        if not interpreter.LIVE:                      # тесты и скрипты: ответы живого ИИ непредсказуемы
            return False
    except Exception:  # noqa: BLE001
        return False
    norm = normalize(text, lang)
    if len(norm.split()) < 2:
        return False
    if re.match(r"^(?:почему|зачем|не то|нет[, ]|я же|я сказал|ты не|ты опять|не так|не в )", norm):
        return True                                   # жалоба на прошлое действие: пусть ИИ поймёт, что исправить
    sk = _taker(text, lang)
    if sk in FREE_TEXT_SKILLS:
        return True                                   # «найди фильм Куанчико»: команда ясна, но название могло исказиться
    return sk is None


# Навыки, где после команды идёт свободный текст — название, имя, запрос. Распознавание искажает именно его
# («Куанчико» вместо «Квантико»); Gemini поправляет название, но команда обязана остаться той же (см. route).
FREE_TEXT_SKILLS = {"apps.search", "apps.youtube", "music.artist", "yt.play_saved", "v3.movie"}
# Навыки, чей шаблон ловит шире, чем они берут: без этих слов навык фразу отдаёт дальше («найди …» → поиск в интернете)
_TAKES_ONLY = {"notes.search": re.compile(r"заметк|запис")}


_PLACES = re.compile(r"на ютуб\w*|в ютуб\w*|в интернете|в гугле|в яндексе|на телевиз\w*|в заметках|в документах|"
                     r"в телеграм\w*|в ватсап\w*|в яндекс музык\w*|на компьютере|на ноутбуке")


def _fix_title(text: str, lang: str, interpreter) -> Optional[str]:
    """Команда со свободным текстом («найди фильм куанчико»): Gemini правит ТОЛЬКО название, команда остаётся дословно.
    None — это не такая команда (её понимает обычный интерпретатор); иначе исправленная фраза (или та же)."""
    norm = normalize(text, lang)
    name = _taker(text, lang)
    if name not in FREE_TEXT_SKILLS:
        return None
    sk = next(s for s in SKILLS if s.name == name)
    m = next((m for m in (p.search(norm) for p in sk.patterns.get(lang, [])) if m and m.lastindex), None)
    if not m:
        return norm
    query = (m.group(m.lastindex) or "").strip()
    if not query:
        return norm
    fixed = interpreter.fix_title(text, query)
    if not fixed or fixed.lower() == query.lower():
        return norm
    return norm[:m.start(m.lastindex)] + fixed + norm[m.end(m.lastindex):]


def _same_command(text: str, cmd: str, lang: str) -> bool:
    """Тот же глагол и то же место («найди … на ютубе»): Gemini поправил только название."""
    a, b = normalize(text, lang), normalize(cmd, lang)
    return a.split()[:1] == b.split()[:1] and set(_PLACES.findall(a)) == set(_PLACES.findall(b))


def _taker(text: str, lang: str) -> Optional[str]:
    """Какой навык возьмёт фразу (без запуска). None — ни один: фраза уйдёт мозгу."""
    norm = normalize(text, lang)
    long_phrase = _long(text, lang)
    for sk in SKILLS:
        if sk.name in PASS_ON_SKILLS or sk.name.startswith("llm.") or (long_phrase and sk.name not in _LONG_OK):
            continue
        if sk.name in _TAKES_ONLY and not _TAKES_ONLY[sk.name].search(norm):
            continue
        if any(pat.search(norm) for pat in sk.patterns.get(lang, [])):
            if sk.name in ("apps.open", "apps.open_turn_on"):     # «открой …» ловит любое имя: узнана, только если имя известно
                apps = sys.modules.get("jarvis_plugin_apps")
                if apps is None or apps.recognizes(norm):
                    return sk.name
                continue
            return sk.name
    return None


def _understand_gate(text: str, lang: str, source: str, config: dict) -> Optional[str]:
    """Jarvis 2.0, этап 1: единый слой понимания (understanding.py). Один вопрос — только если фраза неясна И ошибка
    что-то изменит (R1+). None — понимание не вмешивается, маршрут идёт дальше как раньше."""
    try:
        import understanding
        und = understanding.understand(text, lang, dict(understanding.gather_context(), source=source, pending=bool(PENDING)))
        log.info("Понимание: %s", understanding.explain(und))
    except Exception:  # noqa: BLE001 — сбой понимания = прежний путь
        log.exception("understanding failed")
        return None
    if und.kind == "noise" and und.asr_reasons:              # галлюцинация Whisper / не речь — молчим
        LAST_ACTION.update(skill="understanding.noise", tools="")
        return ""
    if not und.clarify:
        return None
    LAST_ACTION.update(skill="understanding.clarify", tools="")
    prog = und.entity("program")
    fixed = text.replace(prog.raw, prog.suggest) if prog and prog.suggest and prog.raw in text else ""
    if fixed:                                                # «Открыть телеграм?» → «да» выполняет исправленную фразу

        def _run_fixed() -> str:
            _rerouting["und"] = True
            try:
                return route(fixed, lang, source, config)
            finally:
                _rerouting["und"] = False
        PENDING.clear()
        PENDING.update(action=_run_fixed, lang=lang, expires=now() + dt.timedelta(minutes=2))
        FOLLOWUP.set()
    else:                                                    # «Что именно удалить?» → ответ склеится с глаголом
        first = normalize(text, lang).split()[:1]
        if first and first[0] in _BARE_VERBS:
            _FRAGMENT.update(text=first[0], at=now())
            FOLLOWUP.set()
    return und.clarify


_OPEN_STEP = re.compile(r"^(?:джарвис\s+)?(?:открой|запусти|включи|зайди в|перейди в)\s+(.+)$", re.I)
_TYPE_AFTER_OPEN = re.compile(r"^(?:джарвис\s+)?(напиши|введи|впиши|набери|вбей)\s+(?!здесь|тут|в )", re.I)
_TO_PERSON = re.compile(r"^\S+\s+[^«\"\s]+\s+(?:что|:)|\s(?:в|во) (?:телеграм\w*|ватсап\w*|whatsapp)", re.I)


def _wait_front(name: str, limit: float = 8.0) -> None:
    """Перед вводом в только что открытую программу: дождаться, пока её окно встанет спереди (до 8 с)."""
    try:
        import time as _t
        import appctl
        words = [w for w in re.findall(r"\w{3,}", name.lower())]
        end = _t.time() + limit
        while _t.time() < end:
            hwnd = appctl.target_window()
            title = appctl.snapshot(hwnd).title.lower() if hwnd else ""
            if title and (not words or any(w[:4] in title for w in words) or "claude" in title and "клод" in name.lower()):
                _t.sleep(1.0)                           # окно есть, страница дорисовывает поле
                return
            _t.sleep(0.5)
    except Exception:  # noqa: BLE001
        log.exception("wait for the opened window")


_OWN_SCRIPT = re.compile(r"[A-Za-zА-Яа-яЁё\u3040-\u30ff\u4e00-\u9fff]{2,}")


_FOREIGN_CYR = re.compile(r"[әңөұүһіїєґ]", re.I)          # казахский, украинский…: в русском и узбекском их нет
# концовки роликов и «галлюцинации» распознавания речи на тишине / музыке
_VIDEO_PHRASE = re.compile(
    r"^(?:подпишись|подписывайтесь|подпишитесь|ставьте лайк|ставь лайк|не забудьте подписаться|жмите на колокольчик|"
    r"спасибо за просмотр|всем спасибо за просмотр|продолжение следует|до новых встреч|всем пока|увидимся в следующем видео|"
    r"субтитры|редактор субтитров|корректор|thanks for watching|please subscribe|like and subscribe)\b", re.I)
_TO_OTHER = re.compile(r"^(?P<w>[A-Za-zА-Яа-яЁё]{2,}),\s+(?:ты|вы|брат|бро)\b", re.I)   # «Маньяк, ты…» — не Джарвису
_NOT_A_NAME = {"джарвис", "jarvis", "слушай", "смотри", "ну", "так", "ладно", "кстати", "короче", "а", "эй", "окей", "ok",
               "давай", "да", "нет", "стоп", "пожалуйста", "вот", "блин", "слушайте", "скажи"}
_CMD_VERB = re.compile(r"\b(?:открой|закрой|включи|выключи|поставь|запусти|найди|покажи|напиши|отправь|скажи|сделай|добавь|"
                       r"запиши|напомни|удали|перейди|прочитай|переведи|сколько|какая|какой|который|что у меня|громче|тише|"
                       r"пауза|дальше|следующ)\w*", re.I)


STOP_WORDS = {"стоп", "хватит", "замолчи", "тихо", "отмена", "стой", "умолкни", "замолкни", "молчи", "умолки", "заткнись",
              "toxta", "toxtat", "jim", "bas", "yetarli", "stop"}
_NAME_STOP = re.compile(r"^(?:(?:джарвис|дарвис|джарвиз|jarvis)[,!. ]+)?(?P<w>\w+)[,!. ]*(?:(?:джарвис|дарвис|джарвиз|jarvis))?[.!]?$", re.I)


def stop_speaking() -> bool:
    """Остановить голос работающего Джарвиса (speaker живёт в assistant.py — запущенном как __main__)."""
    main = sys.modules.get("__main__")
    sp = getattr(main, "speaker", None)
    try:
        if sp is not None and hasattr(sp, "stop"):
            sp.stop()
            return True
    except Exception:  # noqa: BLE001
        log.exception("stop speaking")
    return False


def speaking() -> bool:
    """Джарвис сейчас говорит (speaker из assistant.py). Иначе «стоп» достаётся навыкам: викторине, диктовке…"""
    sp = getattr(sys.modules.get("__main__"), "speaker", None)
    try:
        return bool(sp is not None and sp.speaking.is_set())
    except Exception:  # noqa: BLE001
        return False


def is_stop(text: str) -> bool:
    """«Стоп», «Стоп, Джарвис», «Дарвис, умолки» — остановить речь."""
    m = _NAME_STOP.match((text or "").strip().lower().replace("ё", "е"))
    return bool(m) and m.group("w") in STOP_WORDS


def is_noise(text: str, source: str) -> bool:
    """Голос, который не Джарвису (13.12 — по настоящему журналу: казахская речь из видео, «Подпишись на канал.»,
    «Маньяк, ты что делаешь? Маньяк?…» ушли в Gemini-агента, пока Gemini был на лимите):
      • нет букв ваших языков (12.12: «მაშიგე…»);
      • буквы чужой кириллицы (ә ң ө ұ ү һ і …) — казахский, украинский;
      • концовки роликов и галлюцинации распознавания («Подпишись на канал», «Продолжение следует…»);
      • обращение к другому человеку («Маньяк, ты…», «Мэн, ты…») без команды и без «Джарвис»;
      • чужой разговор: три фразы и больше, из них хотя бы две — вопросы, и ни одной команды."""
    t = (text or "").strip()
    if source != "голос" or not t:
        return False
    if not _OWN_SCRIPT.search(t) or _FOREIGN_CYR.search(t) or _VIDEO_PHRASE.search(t):
        return True
    if is_stop(t):                             # «Дарвис, умолки» — никогда не шум (и в игре)
        return False
    low = t.lower()
    if CONFIG.get("_game_mode") and not _CMD_VERB.search(low):
        # в игре — только настоящие команды: «Джарвис не шляпкет-то» из голосового чата не ответ (13.12, CS2)
        rest = re.sub(r"^(?:джарвис|дарвис|jarvis)[,!. ]*", "", low).strip()
        if not rest or _taker(rest, "ru") is None:
            return True
    if "джарвис" in low or "jarvis" in low or _CMD_VERB.search(low):
        return False
    m = _TO_OTHER.match(t)
    if m and m.group("w").lower() not in _NOT_A_NAME:
        return True
    sentences = [x for x in re.split(r"(?<=[.!?])\s+", t) if x.strip()]
    return len(sentences) >= 3 and sum(1 for x in sentences if x.rstrip().endswith("?")) >= 2


def route(text: str, lang: str, source: str, config: dict) -> str:
    if source == "голос" and is_stop(text) and speaking():   # Джарвис говорит: «Стоп, Джарвис» / «Дарвис, умолки» — сразу
        stop_speaking()
        LAST_ACTION.update(skill="voice.stop", tools="")
        return "Хорошо."
    if is_noise(text, source):
        log.info("noise, not a command: %r", text[:60])
        return ""
    text = re.sub(r"\s{2,}", " ", _POLITE.sub("", text)).strip(" ,")   # «открой, пожалуйста, телеграм» = «открой телеграм»
    text = _FOR_ME.sub(r"\1", text)
    if not text:
        return ""
    LAST_ACTION["failed"] = False              # skill_failed() ставит True: цепочка шагов видит, что навык упал
    pending_reply = _handle_pending(text, lang)
    if pending_reply:
        return pending_reply
    if source == "голос" and _FRAGMENT.get("text"):
        frag, fresh = _FRAGMENT["text"], now() - _FRAGMENT["at"] < dt.timedelta(seconds=10)
        _FRAGMENT.clear()
        first = normalize(text, lang).split()[:1]
        if fresh and first and first[0] not in _BARE_VERBS:
            log.info("Voice: %r + %r", frag, text)
            text = f"{frag} {text}"
    for hook in INTERCEPTS:
        try:
            taken = hook(text, lang, source)
        except Exception:  # noqa: BLE001
            log.exception("intercept failed")
            taken = None
        if taken is not None:
            return taken
    if source == "голос":
        text = fix_hearing(text)
    if source == "голос" and not _rerouting.get("interp") and feature("ai_interpreter") and _needs_interpreter(text, lang):
        # Gemini понимает то, что навыки сами не узнали: искажённое, свободное, жалобы, шум (interpreter.py)
        got = None
        try:
            import interpreter
            fixed_cmd = _fix_title(text, lang, interpreter)
            if fixed_cmd is None:
                got = interpreter.interpret(text, lang)
            elif fixed_cmd != normalize(text, lang):
                got = {"kind": "command", "command": fixed_cmd, "confidence": 1.0}
        except Exception:  # noqa: BLE001 — любой сбой понимания = прежний путь
            log.exception("interpreter failed")
            got = None
        if got:
            if got["kind"] == "noise" and got["confidence"] >= 0.8:
                LAST_ACTION.update(skill="interpreter.noise", tools="")
                log.info("Gemini: не обращение к Джарвису, молчу: %r", text)
                return ""
            cmd = got["command"].strip()
            if _taker(text, lang) in FREE_TEXT_SKILLS and not _same_command(text, cmd, lang):
                # поправить можно только название: «найди в интернете …» не должно стать поиском на ютубе
                log.info("Gemini сменил саму команду, оставляю сказанное: %r → %r", text, cmd)
                cmd = text
            if got["kind"] == "command" and cmd and cmd.lower().strip(" .!?") != text.lower().strip(" .!?"):
                _rerouting["interp"] = True
                try:
                    return route(cmd, lang, source, config)
                finally:
                    _rerouting["interp"] = False
    if not _rerouting.get("alias"):
        # a wording Jarvis learned himself: earlier it failed, then you said it in other words and that worked
        try:
            from learning import autolearn
            means = autolearn.resolve(text)
        except Exception:  # noqa: BLE001
            log.exception("learned wordings unavailable")
            means = None
        if means and autolearn.norm(means) != autolearn.norm(text):
            log.info("Learned wording %r -> %r", text, means)
            _rerouting["alias"] = True
            try:
                return route(means, lang, source, config)
            finally:
                _rerouting["alias"] = False
    if source == "голос" and feature("understanding") and not any(_rerouting.values()) and not PENDING:
        asked = _understand_gate(text, lang, source, config)
        if asked is not None:
            return asked
    import agent
    # «да» / «нет» to a question the BRAIN asked (skills that ask, like music, wait for their own answer).
    # The answer goes straight to the brain: pasted into the request it would trigger a skill even on «нет».
    q = dict(LAST_QUESTION)
    LAST_QUESTION.update(question="", at=None)          # any next phrase closes the question
    if q["question"] and q["source"] == source and now() - q["at"] < dt.timedelta(minutes=3):
        short = normalize(text, lang).strip(" .!?,")
        if _SHORT_NO.match(short):
            return pick(user_lang(lang), ru="Хорошо, не делаю.", uz="Xo'p, qilmayman.",
                         en="Alright, not doing it.", ja="わかりました。やめます。")
        if _SHORT_YES.match(short):
            return _ask_brain(f"{q['user']} (на твой вопрос «{q['question']}» отвечаю: {text})", source) or "Не понял, повторите, пожалуйста."
    # several actions in one phrase: do them one by one, each through the reliable path
    parts = agent.split_chain(text)
    if len(parts) > 1 and not _rerouting.get("chain"):
        _rerouting["chain"] = True
        try:
            replies = []
            tv_ctx = False
            opened = ""
            for p in parts[:5]:
                if tv_ctx and not re.search(r"(?<!\w)(?:телев[ие]?з\w*|телеиз\w*|телик\w*|телек\w*|тв)(?!\w)", p) \
                        and re.search(r"музык|песн|трек|клип|видео|ролик|ютуб|youtube", p):
                    p = p + " на телевизоре"          # «…и поставь музыку» after «…в телевизоре» means the TV
                if opened and _TYPE_AFTER_OPEN.match(p) and not _TO_PERSON.search(p):
                    p = _TYPE_AFTER_OPEN.sub(r"\1 здесь ", p, count=1)   # «открой Claude и напиши X» — X в Claude, не в Telegram
                    _wait_front(opened)
                replies.append(route(p, lang, source, config))
                o = _OPEN_STEP.match(p)
                opened = o.group(1) if o else ""
                if re.search(r"(?<!\w)(?:телев[ие]?з\w*|телеиз\w*|телик\w*|телек\w*|тв)(?!\w)", p):
                    tv_ctx = True
        finally:
            _rerouting["chain"] = False
        return " ".join(r for r in replies if r)
    nova_tried = False
    other = [lg for lg in LANGS if lg != lang]
    long_phrase = _long(text, lang)
    # 1st pass: patterns of the detected language; 2nd pass: the other language
    for try_lang in [lang, *other]:
        norm = normalize(text, try_lang)
        for sk in SKILLS:
            # instant shortcuts take long free-form phrases only where the tail is meant to be free text
            if long_phrase and sk.name not in _LONG_OK:
                continue
            for pat in sk.patterns.get(try_lang, []):
                m = pat.search(norm)
                if not m:
                    continue
                if sk.name in NOVA_REPLACES and not nova_tried:
                    # новое ядро вступает ровно там, где старый путь запустил бы заменяемый навык: условные навыки
                    # раньше него (макросы, режимы, ответ на вопрос музыки, «тише» в игре) уже получили свою очередь
                    nova_tried = True
                    nova_reply = _nova(text, lang, source)
                    if nova_reply is not None:
                        return nova_reply
                ctx = Ctx(text=text, lang=user_lang(lang), source=source, config=config, match=m, norm=norm)
                # одна точка проверки для голоса, текста и агента (агент тоже идёт через route); навыки без
                # проверки (verifiers.VERIFIERS) получают None и ничего не платят
                snap = _verifiers.snapshot(sk.name, text) if feature("post_verify") else None
                _CUR["skill"] = sk.name                 # ask_confirm знает, какой навык спрашивает (автономность)
                try:
                    reply = sk.handler(ctx)
                except Exception as e:  # noqa: BLE001
                    return skill_failed(sk, ctx, e)
                finally:
                    _CUR["skill"] = ""
                if reply is not None:  # "" = handled silently (e.g. the recorder announces itself)
                    LAST_ACTION.update(skill=sk.name, tools="")
                    if snap is not None:
                        _verifiers.record(LAST_ACTION, _verifiers.verify(sk.name, text, reply, snap))
                    log.info("Skill %s handled: %s", sk.name, text)
                    return reply
    # Voice: a one-word fragment that no skill understood. A bare verb («включи…») is the first half of a sentence cut by a
    # pause: stay silent and glue the next phrase to it. Anything else is noise or a stray word: never answer it aloud.
    if source == "голос" and len(normalize(text, lang).split()) < 2:
        word = normalize(text, lang).strip()
        if word in STOP_WORDS:                 # «Стоп джарвиз» → ИИ понял «Стоп» (08.12 его выбрасывало как случайное слово)
            stop_speaking()
            return "Хорошо."
        if word in _BARE_VERBS:
            _FRAGMENT.update(text=word, at=now())
            FOLLOWUP.set()
            log.info("Voice: %r is half a command, waiting for the rest", word)
        else:
            log.info("Voice: %r is a stray word, ignored", text)
        return ""
    if not nova_tried:                       # ни один навык не взял фразу: у нового ядра свой шанс до ИИ
        nova_reply = _nova(text, lang, source)
        if nova_reply is not None:
            return nova_reply
    # Anything else: the brain decides — call tools (any wording, chains) or just talk.
    ga = sys.modules.get("gemini_agent")
    if ga is not None and ga.INSIDE["on"]:      # шаг Gemini-агента не узнал ни один навык — так агенту и сказать
        LAST_ACTION.update(skill="", tools="", failed=True)
        return ga.NO_SKILL
    # Мозги: Gemini-агент — главный; ядро понимания и прежний мозг — запасные (см. _ask_brain)
    brain = None
    if feature("smart_understanding") or (CONFIG.get("engine", {}) or {}).get("enabled", False):
        brain = _ask_brain(text, source)
        if brain is not None and not gave_up(brain):
            return brain
    if brain is None:
        # The brain is not available: the offline rules (timers, tasks, notes, expenses, calculator, …) still act —
        # точные и без сети, поэтому раньше общего ответа ИИ
        try:
            import offline_rules
            offline = offline_rules.answer(text)
        except Exception:  # noqa: BLE001
            log.exception("offline rules unavailable")
            offline = None
        if offline:
            LAST_ACTION.update(skill="offline.rules", tools="")
            log.info("Offline rules handled: %s", text)
            return offline
    if source != "процесс":                    # шаг процесса должен честно не получиться, а не уйти в план
        better = answer_anything(text, source, lang)
        if better:
            return better
    if brain is not None:
        return brain
    fallback = next((s for s in SKILLS if s.name == "llm.chat"), None)
    if fallback:
        return fallback.handler(Ctx(text=text, lang=lang, source=source, config=config)) or ""
    return pick(user_lang(lang), ru="Не понял команду.", uz="Buyruqni tushunmadim.",
                en="I didn't understand the command.", ja="コマンドがわかりませんでした。")


# ---------------------------------------------------------------------------
# Capabilities list (data/../CAPABILITIES.md, regenerated on every load)
# ---------------------------------------------------------------------------

def capabilities(lang: str) -> list[tuple[str, list[str]]]:
    seen = []
    for sk in sorted(SKILLS, key=lambda s: (s.module, s.priority)):
        title = sk.title.get(lang) or sk.title.get("ru") or sk.name
        if title and sk.name != "llm.chat":
            seen.append((title, sk.examples.get(lang, [])))
    return seen


def write_capabilities() -> None:
    lines = ["# Что умеет Джарвис / Jarvis nima qila oladi",
             "",
             "Файл создаётся автоматически при запуске из папки plugins/. "
             "Fayl plugins/ papkasidan avtomatik yaratiladi.", ""]
    by_module: dict[str, list[Skill]] = {}
    for sk in SKILLS:
        by_module.setdefault(sk.module, []).append(sk)
    for module, items in sorted(by_module.items()):
        lines.append(f"## {module}")
        lines.append("")
        lines.append("| Навык / Ko'nikma | Примеры (ru) | Misollar (uz) |")
        lines.append("|---|---|---|")
        for sk in items:
            ru = "; ".join(f"«{e}»" for e in sk.examples.get("ru", []))
            uz = "; ".join(f"«{e}»" for e in sk.examples.get("uz", []))
            ttl = sk.title.get("ru", sk.name)
            if sk.title.get("uz") and sk.title.get("uz") != ttl:
                ttl += f" / {sk.title['uz']}"
            lines.append(f"| {ttl} | {ru} | {uz} |")
        lines.append("")
    (BASE / "CAPABILITIES.md").write_text("\n".join(lines), encoding="utf-8")
