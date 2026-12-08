"""Phrase -> plan. A small grammar plus the real catalogs; anything uncertain returns None (the old path answers).

The rule that fixes the «включи блокнот -> музыка» class of bugs: a name is resolved against what really exists
(the program catalog, the running processes) before a verb is given a meaning. «Включи X» opens X only when X is a
known program; otherwise Nova does not guess.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

TV = r"(?:телев[ие]?з\w*|телеиз\w*|телик\w*|телек\w*|тв|tv)"
NUM = {"ноль": 0, "нуль": 0, "десять": 10, "пять": 5, "пятнадцать": 15, "двадцать": 20, "тридцать": 30, "сорок": 40,
       "пятьдесят": 50, "шестьдесят": 60, "семьдесят": 70, "восемьдесят": 80, "девяносто": 90, "сто": 100,
       "половину": 50, "половина": 50, "максимум": 100, "минимум": 10, "полную": 100, "max": 100, "zero": 0}
STEP = 10
PRONOUN = re.compile(r"^(?:его|ее|её|это|эту программу|это окно|ту программу|it|that|this)$")
# never «closed» or «opened» as a program by Nova: other skills own these words
NOT_APP = re.compile(r"(?<!\w)(?:вкладк\w*|окн[оа]|компьютер\w*|ноутбук\w*|ноут|комп|пк|музык\w*|песн\w*|трек\w*|видео|ролик\w*|"
                     r"звук\w*|таймер\w*|будильник\w*|напоминани\w*|режим\w*|все|всё|чат\w*|диалог\w*|переписк\w*|"
                     r"дел[оа]|задач\w*|заметк\w*|игр[уаы]|свет|wi ?fi|вай ?фай|блютуз|bluetooth|tab|window|computer|"
                     r"первое|второе|третье|последнее|результат\w*|ссылк\w*|it all)(?!\w)")


@dataclass
class Step:
    tool: str
    args: dict


@dataclass
class Plan:
    steps: list[Step]
    rule: str                                   # which grammar rule produced it (for the journal and the eval)
    notes: list[str] = field(default_factory=list)


def _num(s: str) -> Optional[int]:
    s = s.strip()
    m = re.match(r"^(\d{1,3})", s)
    if m:
        return int(m.group(1))
    total, found = 0, False
    for w in s.split():
        if w in NUM:
            total += NUM[w]
            found = True
        elif found:
            break
        else:
            return None
    return total if found else None


def _norm(text: str) -> str:
    t = text.lower().replace("ё", "е")
    t = re.sub(r"[^\w\s%,]", " ", t)                      # запятые остаются: они разделяют имена программ
    t = re.sub(r"(?<!\w)(?:пожалуйста|плиз|please|будь добр|будь другом)(?!\w)", " ", t)
    t = re.sub(r"\s*,[\s,]*", ", ", t)
    t = re.sub(r"\s+", " ", t).strip(" ,")
    t = re.sub(r"^(?:джарвис|jarvis),? ", "", t)
    return re.sub(r"^(\w+), ", r"\1 ", t)                   # «открой, телеграм» -> «открой телеграм»


def _split_names(raw: str) -> list[str]:
    parts = [p.strip() for p in re.split(r"\s*,\s*|\s+и\s+|\s+а также\s+|\s+and\s+", raw) if p.strip()]
    return parts if 1 <= len(parts) <= 5 else []


# ---- sound ----------------------------------------------------------------------------------------------------------
_UP = re.compile(r"^(?:сделай |ещ[её] )*(?:по)?громче(?: пожалуйста)?$|^(?:прибавь|увеличь|добавь|подними) (?:звук|громкость)$|"
                 r"^громкость (?:больше|вверх|плюс)$|^(?:volume up|louder|turn (?:it |the volume )?up)$")
_DOWN = re.compile(r"^(?:сделай |ещ[её] )*(?:по)?тише(?: пожалуйста)?$|^(?:убавь|уменьши) (?:звук|громкость)$|"
                   r"^громкость (?:меньше|вниз|минус)$|^(?:volume down|quieter|turn (?:it |the volume )?down)$")
_SET = re.compile(r"^(?:(?:поставь|сделай|установи|выставь) )?(?:громкость|звук)(?: на)? (.+?)(?: процент\w*| %|%)?$|"
                  r"^(максимальн)ая громкость$|"
                  r"^(?:set )?(?:the )?volume (?:to )?(\d{1,3})(?: percent| %|%)?$")
_MUTE = re.compile(r"^(?:выключи|отключи|убери|заглуши) (?:весь )?звук$|^без звука$|^mute(?: the sound)?$")
_UNMUTE = re.compile(r"^(?:включи|верни) звук$|^unmute$")
_AGAIN = re.compile(r"^(?:ещ[её]|ещ[её] раз|еще немного|ещ[её] чуть|more|again)$")


def _sound(n: str, session) -> Optional[Plan]:
    if _UP.match(n):
        return Plan([Step("audio.step", {"delta": STEP})], "sound.up")
    if _DOWN.match(n):
        return Plan([Step("audio.step", {"delta": -STEP})], "sound.down")
    if _MUTE.match(n):
        return Plan([Step("audio.mute", {"on": True})], "sound.mute")
    if _UNMUTE.match(n):
        return Plan([Step("audio.mute", {"on": False})], "sound.unmute")
    m = _SET.match(n)
    if m:
        level = 100 if m.group(2) else _num(m.group(1) or m.group(3) or "")
        if level is not None and 0 <= level <= 100:
            return Plan([Step("audio.set", {"level": level})], "sound.set")
        return None
    last = session.step() if session else None
    if _AGAIN.match(n) and last and last["tool"] == "audio.step":
        return Plan([Step("audio.step", dict(last["args"]))], "sound.again")
    return None


# ---- timers ---------------------------------------------------------------------------------------------------------
_UNIT = {"секунд": 1, "секунду": 1, "секунды": 1, "сек": 1, "минут": 60, "минуту": 60, "минуты": 60, "мин": 60,
         "час": 3600, "часа": 3600, "часов": 3600}
_AMOUNT = r"(?:(\d{1,3}|[а-я]+(?: [а-я]+)?) )?(секунд\w*|минут\w*|мин|сек|час\w*)"
_TIMER = re.compile(rf"^(?:(?:поставь|заведи|запусти|включи) )?таймер на {_AMOUNT}$|^засеки {_AMOUNT}$")
_HALF = re.compile(r"^(?:(?:поставь|заведи|запусти|включи) )?таймер на полчаса$|^засеки полчаса$")
_REMIND = re.compile(rf"^напомни(?: мне)? через (?:{_AMOUNT}|(полчаса)) (?:о том,? что |что |про )?(.+)$")


def _secs(amount: Optional[str], unit: str) -> Optional[int]:
    base = next((v for k, v in _UNIT.items() if unit == k), None)
    if base is None:
        base = 3600 if unit.startswith("час") else 60 if unit.startswith("мин") else 1 if unit.startswith("сек") else None
    if base is None:
        return None
    n = 1 if not amount else _num(amount)
    if n is None:
        from core import parse_number
        n = parse_number(amount)
    return n * base if n and 5 <= n * base <= 7 * 86400 else None      # < 5 с планировщик мог бы сработать раньше проверки


def _timers(n: str) -> Optional[Plan]:
    if _HALF.match(n):
        return Plan([Step("timer.set", {"secs": 1800, "text": ""})], "timer.set")
    m = _TIMER.match(n)
    if m:
        amount, unit = (m.group(1), m.group(2)) if m.group(2) else (m.group(3), m.group(4))
        secs = _secs(amount, unit)
        return Plan([Step("timer.set", {"secs": secs, "text": ""})], "timer.set") if secs else None
    m = _REMIND.match(n)
    if m:
        secs = 1800 if m.group(3) else _secs(m.group(1), m.group(2) or "")
        what = m.group(4).strip()
        return Plan([Step("timer.set", {"secs": secs, "text": what})], "timer.remind") if secs and what else None
    return None


# ---- programs -------------------------------------------------------------------------------------------------------
_OPEN = re.compile(r"^(?:открой|запусти|открыть|запустить|open|launch|start)(?: мне| me)?(?: (?:программу|приложение|сайт|папку|the|app))? (.+)$")
_TURN_ON = re.compile(r"^(?:включи|включить|turn on) (.+)$")
_CLOSE = re.compile(r"^(?:закрой|заверши|закрыть|close|quit|exit)(?: (?:программу|приложение|the|app))? (.+)$")
_OFF = re.compile(r"^(?:выключи|выруби) (?:программу |приложение )?(.+)$")


def _open_plan(raw: str, ports, rule: str) -> Optional[Plan]:
    names = _split_names(raw)
    if not names or any(NOT_APP.search(nm) for nm in names):
        return None
    steps = []
    for nm in names:
        if ports.find_target(nm) is None:
            return None                         # one unknown name: the old path (fuzzy search, the brain) takes the phrase
        steps.append(Step("app.open", {"name": nm}))
    return Plan(steps, rule)


def _close_plan(raw: str, ports, session, rule: str, need_running: bool) -> Optional[Plan]:
    raw = raw.strip()
    if PRONOUN.match(raw):
        app = session.app() if session else None
        if not app:
            return None
        exe = app.get("exe") or ports.running_exe(app["label"])
        if not exe:
            return None                         # не знаем процесс — не утверждаем «не запущен»
        return Plan([Step("app.close", {"exe": exe, "label": app["label"]})], rule + ".pronoun")
    names = _split_names(raw)
    if not names or any(NOT_APP.search(nm) for nm in names):
        return None
    steps = []
    for nm in names:
        exe = ports.running_exe(nm)
        if not exe:
            t = ports.find_target(nm)
            if t is None or t.kind != "app":
                return None
            own = Path(t.launch).name.lower() if t.launch.lower().endswith(".exe") else ""
            if own and own in ports.processes():
                exe = own                       # «проводник» -> explorer.exe: имя процесса из самого каталога
            elif need_running:
                return None                     # «выключи X» without a running X is not about a program
            elif own and not ports.window_of(t.words):
                exe = ""                        # процесс известен, его нет и окна нет: честно «и так не запущен»
            else:
                return None                     # не можем убедиться, что не запущен: решает старый путь
        steps.append(Step("app.close", {"exe": exe, "label": nm}))
    return Plan(steps, rule)


def parse(text: str, lang: str, ports, session=None) -> Optional[Plan]:
    """A plan for the phrase, or None when Nova is not sure (then the old skills and the brain answer)."""
    if lang not in ("ru", "en"):
        return None
    n = _norm(text)
    if not n or re.search(rf"(?<!\w){TV}(?!\w)", n):        # the TV has its own table in Prime
        return None
    plan = _sound(n, session) or _timers(n)
    if plan:
        return plan
    m = _OPEN.match(n)
    if m:
        return _open_plan(m.group(1), ports, "app.open")
    m = _TURN_ON.match(n)
    if m:
        plan = _open_plan(m.group(1), ports, "app.turn_on")
        return plan if plan and all(ports.find_target(s.args["name"]).kind == "app" for s in plan.steps) else None
    m = _CLOSE.match(n)
    if m:
        return _close_plan(m.group(1), ports, session, "app.close", need_running=False)
    m = _OFF.match(n)
    if m:
        return _close_plan(m.group(1), ports, session, "app.off", need_running=True)
    return None
