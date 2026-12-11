"""Единый слой понимания запроса (Jarvis 2.0, этап 1). Без нового LLM-цикла: только разбор фразы.

understand(text, lang, context) -> Understanding:
    kind        — command / question / chat / followup / cancel / noise;
    intent      — имя навыка, который возьмёт фразу (tool_registry.match), «chat», «cancel» или «» (уйдёт мозгу);
    entities    — программа, человек, файл, время, число (детерминированно: словари программ, шаблоны времени/чисел);
    params      — именованные группы шаблона навыка + сущности;
    expected    — какой результат должен получиться (по паспорту навыка), чтобы потом было с чем сверить;
    uncertainty — 0…1, из чего сложилась — в reasons;
    asr_suspect — похоже на ошибку распознавания речи (fix_hearing сработал, слово вне словаря, но похоже на известное,
                  низкая уверенность Whisper из context, типичная «галлюцинация» Whisper). Отдельно от «не понял смысл»;
    risk        — максимум из риска навыков-кандидатов (tool_registry.risk_for) и риска глагола («удали», «отправь»);
    clarify     — один короткий уточняющий вопрос или «». Задаётся, только если неопределённость высокая И неверный выбор
                  что-то меняет или откроет не то (риск ≥ R1). Справочное (R0) не уточняем — просто отвечаем.

rank_candidates(text, lang, context) — кандидаты-навыки поверх tool_registry.search + candidates/match: шаблон,
общие слова, параметры, контекст (активное окно, недавние навыки).

ИИ — по желанию (use_ai=True) и одним вызовом существующего cloud.chat, только когда правила не уверены. Имена из
примеров навыков, которых владелец не говорил, отбрасываются (interpreter.borrowed_names). Модуль ничего не выполняет.
"""
from __future__ import annotations

import difflib
import json
import logging
import re
import sys
import time
from dataclasses import asdict, dataclass, field
from typing import Optional

log = logging.getLogger("jarvis.understanding")

COMMAND, QUESTION, CHAT, FOLLOWUP, CANCEL, NOISE = "command", "question", "chat", "followup", "cancel", "noise"
KINDS = (COMMAND, QUESTION, CHAT, FOLLOWUP, CANCEL, NOISE)
CLARIFY_AT = 0.5                     # неопределённость, начиная с которой рискованное действие уточняется


@dataclass
class Entity:
    kind: str                        # program / person / file / time / number
    value: str                       # нормальная форма: «telegram», «+300s», «19:00», «5»
    raw: str                         # как сказано
    known: bool = True               # есть в словаре (для программ)
    suggest: str = ""                # похожее известное слово, если сказанное вне словаря


@dataclass
class Candidate:
    name: str
    title: str
    score: float
    risk: str
    reasons: list[str] = field(default_factory=list)


@dataclass
class Understanding:
    text: str
    lang: str = "ru"
    kind: str = CHAT
    intent: str = ""
    entities: list[Entity] = field(default_factory=list)
    params: dict = field(default_factory=dict)
    expected: str = ""
    uncertainty: float = 0.0
    reasons: list[str] = field(default_factory=list)
    asr_suspect: bool = False
    asr_reasons: list[str] = field(default_factory=list)
    risk: str = "R0"
    candidates: list[Candidate] = field(default_factory=list)
    clarify: str = ""
    heard: str = ""                  # исходная фраза до fix_hearing
    source: str = "rules"            # rules / ai

    def entity(self, kind: str) -> Optional[Entity]:
        return next((e for e in self.entities if e.kind == kind), None)

    def to_dict(self) -> dict:
        return asdict(self)


# --- словари ----------------------------------------------------------------------------------------------------
_CANCEL = re.compile(r"^(?:джарвис )?(?:стоп|стой|хватит|отмена|отмени(?:ть)?|не надо|не нужно|прекрати|остановись|"
                     r"останови|забудь|передумал|нет не надо|cancel|stop|nevermind)(?: это| всё| все| пожалуйста)?$")
_CANCEL_SKILLS = {"system.stop_all"}
# типичные «галлюцинации» Whisper на тишине и фоне (видео, ТВ)
_HALLUCINATION = re.compile(r"продолжение следует|субтитры (?:сделал|создавал|делал)|редактор субтитров|dimatorzok|"
                            r"спасибо за просмотр|подписывайтесь на канал|ставьте лайк|amara org|до новых встреч")
_FILLER = {"э", "ээ", "эээ", "мм", "ммм", "хм", "кхм", "ну", "а", "о", "ой", "ах", "эм", "аа", "ааа"}
_GREET = re.compile(r"^(?:привет|здравствуй\w*|добр\w+ (?:утро|день|вечер|ночи)|спасибо|благодарю|пока|"
                    r"доброе утро|хай|салам|ассалому|hello|hi|thanks)\b")
_QUESTION = re.compile(r"^(?:кто|что|где|куда|откуда|когда|почему|зачем|как|какой|какая|какое|какие|каков\w*|сколько|"
                       r"чей|чья|чьё|можно ли|правда ли|расскажи|объясни|подскажи)\b|\bли\b")
_FOLLOW = re.compile(r"^(?:а |и |ещё|еще|снова|опять|тоже|также|теперь|дальше|продолжи|повтори|верни)|"
                     r"\b(?:его|её|ее|их|это|этот|эту|этого|туда|там|тот|той|ту)\b")
_PRONOUN = re.compile(r"\b(?:его|её|ее|их|это|этот|эту|этого|туда|тот|ту)\b")
_YES_NO = re.compile(r"^(?:да|ага|угу|давай|ок|окей|хорошо|конечно|нет|не)$")
_VERBS = ("включи", "выключи", "открой", "закрой", "запусти", "найди", "поищи", "поставь", "сверни", "разверни",
          "покажи", "напомни", "позвони", "напиши", "прочитай", "добавь", "удали", "отправь", "переключи", "сделай",
          "скажи", "разложи", "перейди", "создай", "сохрани", "запомни", "переведи", "посчитай", "сотри", "очисти",
          "перешли", "убери", "останови", "запиши", "смени", "измени", "убавь", "прибавь", "верни", "скачай", "перенеси")
_VERB_RX = re.compile(r"^(?:джарвис )?(" + "|".join(_VERBS) + r")(?:те)?\b")
_VERB_RISK = {"удали": "R2", "сотри": "R2", "очисти": "R2", "убери": "R2", "перенеси": "R2", "измени": "R2",
              "отправь": "R3", "перешли": "R3", "напиши": "R3", "позвони": "R3"}
_PROGRAM_VERBS = {"открой", "закрой", "запусти", "сверни", "разверни", "переключи", "включи", "выключи", "перейди"}
_KIN = {"мама": "мама", "маме": "мама", "мамы": "мама", "маму": "мама", "мамой": "мама",
        "папа": "папа", "папе": "папа", "папы": "папа", "папу": "папа", "папой": "папа",
        "брат": "брат", "брату": "брат", "брата": "брат", "сестра": "сестра", "сестре": "сестра", "сестру": "сестра",
        "бабушка": "бабушка", "бабушке": "бабушка", "дедушка": "дедушка", "дедушке": "дедушка",
        "жена": "жена", "жене": "жена", "муж": "муж", "мужу": "муж", "друг": "друг", "другу": "друг"}
_FILE_EXT = re.compile(r"[\w\-Ѐ-ӿ]+\.(?:docx?|xlsx?|pptx?|pdf|txt|csv|md|png|jpe?g|gif|mp[34]|wav|zip|rar|py|json)\b",
                       re.I)
_FILE_WORD = re.compile(r"\b(?:файл|документ|таблиц\w|презентаци\w|папк\w)\s+(?:с названием |под названием )?«?([\w\-.]+)»?")
_NUM_WORDS = {"ноль": 0, "один": 1, "одну": 1, "одна": 1, "два": 2, "две": 2, "три": 3, "четыре": 4, "пять": 5,
              "шесть": 6, "семь": 7, "восемь": 8, "девять": 9, "десять": 10, "одиннадцать": 11, "двенадцать": 12,
              "тринадцать": 13, "четырнадцать": 14, "пятнадцать": 15, "шестнадцать": 16, "семнадцать": 17,
              "восемнадцать": 18, "девятнадцать": 19, "двадцать": 20, "тридцать": 30, "сорок": 40, "пятьдесят": 50,
              "шестьдесят": 60, "семьдесят": 70, "восемьдесят": 80, "девяносто": 90, "сто": 100}
_UNIT = {"сек": 1, "мин": 60, "час": 3600, "ден": 86400, "дн": 86400, "сут": 86400}
_DAYS = re.compile(r"\b(сегодня|завтра|послезавтра|понедельник|вторник|среду|среда|четверг|пятницу|пятница|субботу|"
                   r"суббота|воскресенье)\b")
_BASE_PROGRAMS = {   # на случай, если плагин apps не загружен; основной словарь — plugins/apps.py
    "телеграм": "telegram", "телегу": "telegram", "хром": "chrome", "браузер": "yandex", "ворд": "word",
    "эксель": "excel", "блокнот": "notepad", "калькулятор": "calc", "дискорд": "discord", "стим": "steam",
    "ватсап": "whatsapp", "спотифай": "spotify", "проводник": "explorer", "ютуб": "youtube", "кс": "counter-strike 2",
}
_ENDINGS = {"", "а", "у", "е", "ом", "ой", "ы", "и", "я", "ю", "ем", "ей", "ах", "ам", "ами", "ов"}
_NOT_PROGRAM = {"музыку", "музыка", "песню", "видео", "свет", "звук", "громкость", "таймер", "будильник", "заметку",
                "заметки", "чат", "чаты", "окно", "окна", "вкладку", "папку", "файл", "документ", "компьютер", "ноутбук",
                "экран", "телевизор", "тв", "погоду", "новости", "мне", "пожалуйста", "все", "всё", "результат"}


def _norm(text: str, lang: str = "ru") -> str:
    try:
        import core
        return core.normalize(text, lang)
    except Exception:  # noqa: BLE001
        t = text.lower().replace("ё", "е")
        return re.sub(r"\s+", " ", re.sub(r"[^\w\s:.]", " ", t)).strip()


def programs() -> dict[str, str]:
    """Сказанное название → программа: plugins/apps.py (ALIASES, PROCESS_ALIASES, COMMANDS, SITES) + запасной словарь."""
    out = dict(_BASE_PROGRAMS)
    apps = sys.modules.get("jarvis_plugin_apps")
    if apps is not None:
        for attr in ("ALIASES", "PROCESS_ALIASES", "COMMANDS", "SITES"):
            for k, v in (getattr(apps, attr, None) or {}).items():
                if isinstance(k, str) and re.search(r"[a-zа-я]", k):
                    out.setdefault(k.lower().replace("ё", "е"), str(v).lower())
        for exe, nice in (getattr(apps, "EXE_NAMES", None) or {}).items():
            out.setdefault(nice.lower(), exe.lower())
    return out


def _lookup_program(word: str, progs: dict[str, str]) -> tuple[Optional[str], str]:
    """(программа или None, похожее известное название)."""
    w = word.lower().replace("ё", "е")
    if w in progs:
        return progs[w], ""
    if len(w) >= 4:
        for k, v in progs.items():        # «телеграме», «ворде», «телегой»: та же основа плюс падежное окончание
            if len(k) >= 4 and w.startswith(k) and w[len(k):] in _ENDINGS:
                return v, ""
            if len(k) >= 4 and k[:-1] and w.startswith(k[:-1]) and k[-1] in "аеиоуыяюй" and w[len(k) - 1:] in _ENDINGS:
                return v, ""
    close = difflib.get_close_matches(w, [k for k in progs if len(k) >= 3], n=1, cutoff=0.75)
    return None, (close[0] if close else "")


# --- сущности ---------------------------------------------------------------------------------------------------
def _number(tok: list[str], i: int) -> tuple[Optional[int], int]:
    """Число словами или цифрами с позиции i: (значение, сколько слов занято)."""
    t = tok[i]
    if t.isdigit():
        return int(t), 1
    if t in ("полчаса",):
        return None, 0
    if t in _NUM_WORDS:
        v, n = _NUM_WORDS[t], 1
        if v >= 20 and i + 1 < len(tok) and tok[i + 1] in _NUM_WORDS and _NUM_WORDS[tok[i + 1]] < 10:
            v, n = v + _NUM_WORDS[tok[i + 1]], 2
        return v, n
    return None, 0


def extract_entities(norm: str, raw: str = "", progs: Optional[dict] = None) -> list[Entity]:
    progs = progs if progs is not None else programs()
    ents: list[Entity] = []
    tok = norm.split()
    # время
    m = re.search(r"\bчерез (полчаса|полторы минуты|минуту|час|секунду|(\S+(?: \S+)?) (сек\w*|мин\w*|час\w*|д(?:ен|н)\w*|сут\w*))",
                  norm)
    if m:
        if m.group(1) == "полчаса":
            sec = 1800
        elif m.group(1) == "полторы минуты":
            sec = 90
        elif m.group(1) in ("минуту", "час", "секунду"):
            sec = {"минуту": 60, "час": 3600, "секунду": 1}[m.group(1)]
        else:
            words = m.group(2).split()
            val, used = _number(words, 0)
            if used == 0 and len(words) > 1:
                val, used = _number(words, 1)
            unit = next((s for k, s in _UNIT.items() if m.group(3).startswith(k)), 60)
            sec = (val or 1) * unit
        ents.append(Entity("time", f"+{sec}s", m.group(0)))
    m = re.search(r"\b(?:в|на) (\d{1,2})(?:[: ](\d{2}))?(?: (утра|дня|вечера|ночи))?\b(?! (?:минут|секунд|процент|%))", norm)
    if m and (m.group(2) or m.group(3) or re.search(r"\b(?:в|на) \d{1,2}:\d{2}", norm) or "будильник" in norm
              or "напомни" in norm):
        h, mi = int(m.group(1)), int(m.group(2) or 0)
        if m.group(3) in ("дня", "вечера") and h < 12:
            h += 12
        if h < 24 and mi < 60:
            ents.append(Entity("time", f"{h:02d}:{mi:02d}", m.group(0)))
    d = _DAYS.search(norm)
    if d:
        ents.append(Entity("time", d.group(1), d.group(1)))
    # числа (кроме уже занятых временем)
    time_raw = " ".join(e.raw for e in ents if e.kind == "time")
    i = 0
    while i < len(tok):
        val, used = _number(tok, i)
        if used:
            span = " ".join(tok[i:i + used])
            if span not in time_raw.split() and not re.search(rf"\b{re.escape(span)}\b", time_raw):
                ents.append(Entity("number", str(val), span))
            i += used
        else:
            i += 1
    # файлы
    for f in _FILE_EXT.findall(raw or norm):
        ents.append(Entity("file", f, f))
    if not any(e.kind == "file" for e in ents):
        fm = _FILE_WORD.search(norm)
        if fm and fm.group(1) not in ("с", "под", "на", "в"):
            ents.append(Entity("file", fm.group(1), fm.group(0)))
    # программы: объект глагола «открой/закрой/запусти…» и известные названия где угодно
    vm = _VERB_RX.match(norm)
    seen = set()
    if vm and vm.group(1) in _PROGRAM_VERBS:
        rest = norm[vm.end():].strip().split()
        rest = [w for w in rest if w not in ("мне", "пожалуйста", "программу", "приложение", "в", "на")]
        if rest and rest[0] not in _NOT_PROGRAM and not _PRONOUN.fullmatch(rest[0]) and not rest[0].isdigit():
            two = " ".join(rest[:2])
            prog, _ = _lookup_program(two, progs) if len(rest) > 1 else (None, "")
            word = two if prog else rest[0]
            if not prog:
                prog, sug = _lookup_program(word, progs)
            else:
                sug = ""
            if not any(word == e.raw for e in ents):
                ents.append(Entity("program", prog or word, word, known=bool(prog), suggest=sug))
                seen.add(word)
    for w in tok:
        if w in seen or w in _NOT_PROGRAM or len(w) < 2:
            continue
        prog = progs.get(w) or (_lookup_program(w, progs)[0] if len(w) >= 4 else None)
        if prog and not any(e.kind == "program" and e.value == prog for e in ents):
            ents.append(Entity("program", prog, w))
    # люди: родство и имена с большой буквы не в начале фразы
    for w in tok:
        if w in _KIN:
            ents.append(Entity("person", _KIN[w], w))
    words = re.findall(r"[\w\-]+", raw or "")
    for j, w in enumerate(words):
        if j == 0 or not re.match(r"^[А-ЯЁA-Z][а-яёa-z]{2,}$", w):
            continue
        lw = w.lower().replace("ё", "е")
        if lw in progs or any(e.raw == lw for e in ents) or lw == "джарвис" or _lookup_program(lw, progs)[0]:
            continue
        ents.append(Entity("person", w, w))
    return ents


# --- контекст ---------------------------------------------------------------------------------------------------
def gather_context() -> dict:
    """Что можно узнать без риска: активное окно, недавние реплики, незаконченная задача агента. Всё — по возможности."""
    ctx: dict = {}
    try:
        import interpreter
        ctx["window"] = interpreter._window()
        ctx["recent"] = interpreter._recent()
    except Exception:  # noqa: BLE001
        pass
    try:
        ga = sys.modules.get("gemini_agent")
        plan = getattr(ga, "PLAN_FILE", None) if ga else None
        if plan is not None and plan.exists():
            data = json.loads(plan.read_text(encoding="utf-8"))
            if time.time() - float(data.get("at", data.get("time", 0)) or 0) < getattr(ga, "PLAN_MAX_AGE", 6 * 3600):
                ctx["task"] = str(data.get("goal") or data.get("text") or "")[:200]
    except Exception:  # noqa: BLE001
        pass
    return {k: v for k, v in ctx.items() if v}


def _recent_skills(recent: str) -> list[str]:
    return re.findall(r"\(([a-z0-9_]+\.[a-z0-9_]+)\)", recent or "")


def _last_entity(ctx: dict, progs: dict) -> Optional[Entity]:
    """Последняя названная вещь в недавних репликах — к ней относится «его / это»; иначе — активное окно."""
    recent = ctx.get("recent") or ""
    users = re.findall(r"«([^»]*)»\s*→", recent) or ([recent] if recent and "→" not in recent else [])
    for line in reversed(users):
        ents = [e for e in extract_entities(_norm(line), line, progs) if e.kind in ("program", "file", "person") and e.known]
        if ents:
            return ents[-1]
    win = (ctx.get("window") or "").lower()
    for k, v in progs.items():
        if len(k) >= 4 and re.search(rf"\b{re.escape(k)}\b", win):
            return Entity("program", v, k)
    return None


# --- кандидаты --------------------------------------------------------------------------------------------------
def rank_candidates(text: str, lang: str = "ru", context: Optional[dict] = None, k: int = 6) -> list[Candidate]:
    """Навыки-кандидаты по смыслу (общие слова), шаблону (возьмёт ли фразу), параметрам и контексту."""
    import tool_registry as tr
    ctx = context or {}
    want = tr.stems(text)
    try:
        hits = tr.candidates(text, lang)
        picked = tr.match(text, lang)
    except Exception:  # noqa: BLE001
        hits, picked = [], None
    pool = {m.name: m for m in hits}
    for m in tr.search(text, 12):
        pool.setdefault(m.name, m)
    win = (ctx.get("window") or "").lower()
    win_stems: set[str] = set()
    if win:                               # «Telegram» в окне = и «телеграм» в названиях навыков
        progs = programs()
        win_stems = tr.stems(win)
        hit = {v for k, v in progs.items() if len(k) >= 4 and re.search(rf"\b{re.escape(k)}\b", win)}
        for alias, v in progs.items():
            if v in hit:
                win_stems |= tr.stems(alias)
    recent = _recent_skills(ctx.get("recent", ""))
    out = []
    for m in pool.values():
        score, why = 0.0, []
        if m in hits:
            score += 3.0
            why.append("шаблон")
        if picked is not None and m.name == picked.name:
            score += 1.0
            why.append("берёт фразу")
        if want:
            ov = len(want & m.words) / len(want)
            if ov:
                score += 2.0 * ov
                why.append(f"слова {ov:.0%}")
        if m.params and m in hits:
            score += 0.3
            why.append("параметры")
        mod = m.name.split(".")[0]
        if win and (mod in win or (win_stems & (m.words | tr.stems(m.name.replace(".", " "))))):
            score += 0.5
            why.append("окно")
        if any(r.split(".")[0] == mod for r in recent):
            score += 0.3
            why.append("недавно")
        out.append(Candidate(m.name, m.title, round(score, 3), m.risk, why))
    out.sort(key=lambda c: (-c.score, c.name))
    return out[:k]


# --- ожидаемый результат ----------------------------------------------------------------------------------------
def _expected(intent: str, title: str, verify: str, ents: list[Entity]) -> str:
    prog = next((e for e in ents if e.kind == "program"), None)
    who = next((e for e in ents if e.kind == "person"), None)
    when = next((e for e in ents if e.kind == "time"), None)
    if intent == "apps.open" and prog:
        return f"программа «{prog.value}» открыта и на переднем плане"
    if intent == "apps.close" and prog:
        return f"программа «{prog.value}» закрыта"
    if intent.startswith("messaging.") and who:
        return f"сообщение для {who.value} отправлено (после «да» владельца)"
    if intent in ("more.timer", "reminders.timer", "reminders.in") and when:
        return f"таймер/напоминание поставлено на {when.value}"
    if intent == "chat":
        return "ответ голосом"
    if intent == "cancel":
        return "текущие задачи остановлены"
    if not intent:
        return "мозг (Gemini-агент) поймёт и ответит или выполнит"
    tail = {"nova": " (проверит Nova)", "answer": " — ответ и есть результат", "none": " (проверить нечем)"}.get(verify, "")
    return (title or intent) + tail


# --- главное ----------------------------------------------------------------------------------------------------
_RISK_ORDER = ("R0", "R1", "R2", "R3", "R4")


def _max_risk(*rs: str) -> str:
    return max((r for r in rs if r in _RISK_ORDER), key=_RISK_ORDER.index, default="R0")


def understand(text: str, lang: str = "ru", context: Optional[dict] = None, use_ai: bool = False) -> Understanding:
    """Разбор фразы. context: window, recent, task, source («голос»/«текст»), asr_conf (0–1), avg_logprob,
    no_speech_prob, pending (ждём «да/нет»). Ничего не выполняет и не меняет."""
    import tool_registry as tr
    ctx = dict(context or {})
    heard = (text or "").strip()
    u = Understanding(text=heard, lang=lang, heard=heard)
    reasons, asr = u.reasons, u.asr_reasons
    voice = ctx.get("source", "голос") == "голос"

    # --- 1. слух: исправления распознавания и признаки ошибки Whisper ---
    fixed = heard
    if voice:
        try:
            import core
            fixed = core.fix_hearing(heard)
        except Exception:  # noqa: BLE001
            fixed = heard
        if fixed != heard:
            asr.append(f"слух поправлен: «{heard}» → «{fixed}»")
    u.text = fixed
    conf = ctx.get("asr_conf")
    if conf is None and ctx.get("avg_logprob") is not None:
        try:
            import math
            conf = math.exp(float(ctx["avg_logprob"]))
        except (TypeError, ValueError):
            conf = None
    if conf is not None and float(conf) < 0.6:
        asr.append(f"низкая уверенность распознавания ({float(conf):.2f})")
    nsp = ctx.get("no_speech_prob")
    norm = _norm(fixed, lang)
    words = norm.split()

    # --- 2. шум ---
    if not words or all(w in _FILLER for w in words) or not re.search(r"[a-zа-я]", norm):
        u.kind, u.uncertainty = NOISE, 0.1
        reasons.append("пусто или только междометия")
        return _finish(u)
    if _HALLUCINATION.search(norm):
        u.kind, u.uncertainty = NOISE, 0.1
        asr.append("типичная фраза-галлюцинация Whisper (видео, тишина)")
        return _finish(u)
    if nsp is not None and float(nsp) > 0.8 and len(words) <= 3:
        u.kind, u.uncertainty = NOISE, 0.3
        asr.append(f"Whisper: скорее всего не речь ({float(nsp):.2f})")
        return _finish(u)

    # --- 3. отмена ---
    try:
        picked = tr.match(fixed, lang)
    except Exception:  # noqa: BLE001
        picked = None
    if _CANCEL.match(norm) or (picked and picked.name in _CANCEL_SKILLS):
        u.kind, u.intent = CANCEL, (picked.name if picked and picked.name in _CANCEL_SKILLS else "cancel")
        u.uncertainty = 0.05
        u.expected = _expected("cancel", "", "", [])
        return _finish(u)

    progs = programs()
    u.entities = extract_entities(norm, fixed, progs)
    u.candidates = rank_candidates(fixed, lang, ctx)
    verb_m = _VERB_RX.match(norm)
    verb = verb_m.group(1) if verb_m else ""
    try:   # риск того навыка, что возьмёт фразу; условный навык считается, только если он уходит наружу (R3+)
        outward = [m.risk for m in tr.candidates(fixed, lang) if m.risk in ("R3", "R4")]
    except Exception:  # noqa: BLE001
        outward = []
    u.risk = _max_risk(picked.risk if picked else "R0", *outward, _VERB_RISK.get(verb, "R0"))

    # --- 4. вид реплики ---
    pending = bool(ctx.get("pending"))
    followup = bool(_FOLLOW.search(norm))
    if _YES_NO.match(norm):              # «да / нет»: ответ на вопрос (PENDING, LAST_QUESTION) или просто реплика
        if pending or ctx.get("recent"):
            u.kind, u.intent, u.uncertainty = FOLLOWUP, "answer", 0.1
            u.expected = "ответ на заданный вопрос"
        else:
            u.kind, u.intent, u.uncertainty = CHAT, "chat", 0.2
            u.expected = _expected("chat", "", "", [])
        return _finish(u)
    if _GREET.match(norm) and not verb and not (picked and picked.risk != "R0"):
        u.kind = CHAT
    elif followup and (picked or verb) and re.match(r"^(?:а |и |ещё|еще|снова|опять|тоже|теперь|дальше|продолжи|повтори)", norm):
        u.kind = FOLLOWUP
    elif _QUESTION.search(norm) or heard.rstrip().endswith("?"):
        u.kind = QUESTION
    elif verb or (picked and picked.risk != "R0"):
        u.kind = COMMAND
    elif picked:
        u.kind = QUESTION if picked.risk == "R0" else COMMAND
    elif voice and len(words) < 2:
        u.kind = NOISE
        reasons.append("одно слово, не команда и не глагол")
        u.uncertainty = 0.4
        return _finish(u)
    else:
        u.kind = CHAT
    if _PRONOUN.search(norm) and verb and u.kind == COMMAND:
        u.kind = FOLLOWUP

    # --- 5. намерение и параметры ---
    unc = 0.0
    if picked:
        u.intent = picked.name
        unc += 0.1
        reasons.append(f"шаблон навыка {picked.name}")
        u.params.update(_groups(fixed, lang, picked.name))
    elif u.kind in (CHAT, QUESTION):
        u.intent = "chat"
        unc += 0.15
    else:
        u.intent = ""                    # решит мозг: это не неясность, а отсутствие готового навыка
        unc += 0.35
        reasons.append("ни один навык не берёт фразу — решит мозг")
    for e in u.entities:
        u.params.setdefault(e.kind, e.value)

    # --- 6. что мешает понять ---
    if verb and len(words) == 1 + (words[0] == "джарвис"):
        unc += 0.45
        reasons.append(f"«{verb}» без объекта")
    prog = u.entity("program")
    if prog and not prog.known and verb in _PROGRAM_VERBS:
        if prog.suggest:
            asr.append(f"«{prog.raw}» нет в словаре программ, похоже на «{prog.suggest}»")
            unc += 0.3
        else:
            reasons.append(f"«{prog.raw}» нет в словаре программ (может быть ярлык или игра)")
            unc += 0.2
    target = None
    if _PRONOUN.search(norm) and verb:
        target = _last_entity(ctx, progs)
        if target:
            u.params["refers_to"] = target.value
            reasons.append(f"«{_PRONOUN.search(norm).group(0)}» = {target.value} (из контекста)")
            unc += 0.15
        else:
            reasons.append(f"неясно, что значит «{_PRONOUN.search(norm).group(0)}»: контекста нет")
            unc += 0.45
    if u.kind == FOLLOWUP and not (ctx.get("recent") or pending or ctx.get("task")) and not _PRONOUN.search(norm):
        unc += 0.2
        reasons.append("продолжение, но прошлой реплики не видно")
    if picked and u.candidates and u.candidates[0].name != picked.name and \
            u.candidates[0].score >= next((c.score for c in u.candidates if c.name == picked.name), 0) - 0.3:
        unc += 0.15
        reasons.append(f"конкурирует навык {u.candidates[0].name}")
    if asr:
        u.asr_suspect = True
        unc += 0.1 * len(asr)
    if conf is not None and float(conf) < 0.6:
        unc += (0.6 - float(conf))
    u.uncertainty = round(min(1.0, max(0.0, unc)), 2)

    # --- 7. ИИ по желанию: только если правила не уверены, одним вызовом cloud.chat ---
    if use_ai and u.uncertainty >= CLARIFY_AT and u.kind in (COMMAND, FOLLOWUP):
        _ai_refine(u, ctx)

    title = ""
    m = tr.get(u.intent) if u.intent not in ("", "chat", "cancel") else None
    if m:
        title = m.title
    u.expected = _expected(u.intent, title, m.verify if m else "", u.entities)

    # --- 8. правило уточнения ---
    u.clarify = _clarify(u, verb, target)
    return _finish(u)


def _groups(text: str, lang: str, name: str) -> dict:
    try:
        import core
        norm = core.normalize(text, lang)
        sk = next((s for s in core.SKILLS if s.name == name), None)
        for p in (sk.patterns.get(lang, []) if sk else []):
            m = p.search(norm)
            if m:
                return {k: v.strip() for k, v in m.groupdict().items() if v and v.strip()}
    except Exception:  # noqa: BLE001
        pass
    return {}


def _clarify(u: Understanding, verb: str, target: Optional[Entity]) -> str:
    """Один короткий вопрос — только если неопределённость высокая И ошибка что-то изменит (риск ≥ R1)."""
    if u.kind not in (COMMAND, FOLLOWUP) or u.uncertainty < CLARIFY_AT or _RISK_ORDER.index(u.risk) < 1:
        return ""
    prog = u.entity("program")
    inf = {"открой": "открыть", "закрой": "закрыть", "запусти": "запустить", "удали": "удалить", "отправь": "отправить",
           "сотри": "стереть", "очисти": "очистить", "напиши": "написать", "перешли": "переслать", "включи": "включить",
           "выключи": "выключить", "сверни": "свернуть", "убери": "убрать", "перенеси": "перенести",
           "позвони": "позвонить", "поставь": "поставить", "найди": "найти", "покажи": "показать", "сделай": "сделать",
           "измени": "изменить", "переключи": "переключить", "напомни": "напомнить", "создай": "создать",
           "сохрани": "сохранить", "добавь": "добавить", "запиши": "записать", "скачай": "скачать"}.get(verb, "")
    if prog and not prog.known and prog.suggest:
        return f"{inf.capitalize()} {prog.suggest}?" if inf else f"Вы имели в виду {prog.suggest}?"
    if target is not None and inf:
        return f"{inf.capitalize()} {target.raw or target.value}?"
    if verb and any("неясно, что значит" in r or "без объекта" in r for r in u.reasons):
        return f"Что именно {inf}?"
    comp = next((r for r in u.reasons if r.startswith("конкурирует")), None)
    if comp and len(u.candidates) >= 2:
        return f"Вы имели в виду «{u.candidates[0].title}» или «{u.candidates[1].title}»?"
    if u.asr_suspect:
        return f"Не расслышал: «{u.heard}». Повторите, пожалуйста?"
    if inf:
        return f"Уточните, что {inf}?"
    return "Уточните, пожалуйста, что сделать?"


AI_SYSTEM = """Ты разбираешь голосовую фразу для ассистента Джарвис (речь распознаётся с ошибками).
Верни ТОЛЬКО JSON {"kind": "command|question|chat|noise", "command": "точная короткая команда по-русски",
"confidence": 0.0-1.0}. Имена, названия и тексты бери ТОЛЬКО из фразы. Не выдумывай: если неясно — confidence < 0.5."""


def _ai_refine(u: Understanding, ctx: dict) -> None:
    """Один вызов существующего cloud.chat. Принимаем ответ, только если команду берёт навык и в ней нет чужих имён."""
    try:
        import cloud
        import interpreter
        import tool_registry as tr
        raw, _ = cloud.chat([{"role": "system", "content": AI_SYSTEM},
                             {"role": "user", "content": u.text + (f"\nАктивное окно: {ctx['window']}" if ctx.get("window") else "")}],
                            max_tokens=150, temperature=0.1, timeout=4)
        m = re.search(r"\{.*\}", raw or "", re.S)
        data = json.loads(m.group(0)) if m else {}
    except Exception as e:  # noqa: BLE001 — нет сети, лимит, мусор: остаёмся на правилах
        log.info("understanding: ИИ недоступен (%s)", e.__class__.__name__)
        return
    cmd = str(data.get("command") or "").strip()
    try:
        conf = float(data.get("confidence", 0))
    except (TypeError, ValueError):
        conf = 0.0
    if not cmd or conf < 0.6:
        return
    borrowed = interpreter.borrowed_names(u.heard, cmd)
    if borrowed:
        u.reasons.append(f"ИИ подставил имя «{borrowed[0]}», которого не было во фразе — не принято")
        return
    m2 = tr.match(cmd, u.lang)
    if not m2:
        return
    u.source = "ai"
    u.params["ai_command"] = cmd
    u.intent = m2.name
    u.entities = extract_entities(_norm(cmd, u.lang), cmd)
    u.risk = _max_risk(u.risk, m2.risk)
    u.uncertainty = round(max(0.2, u.uncertainty - 0.4 * conf), 2)
    u.reasons.append(f"ИИ: «{cmd}» ({conf:.2f})")


def _finish(u: Understanding) -> Understanding:
    if u.asr_reasons:
        u.asr_suspect = True
    if u.kind == NOISE and not u.intent:
        u.intent = ""
    return u


def explain(u: Understanding) -> str:
    """Короткая строка для журнала и отладки."""
    ents = ", ".join(f"{e.kind}={e.value}" for e in u.entities)
    return (f"{u.kind}/{u.intent or '—'} риск {u.risk} неопр. {u.uncertainty:.2f}"
            f"{' [слух]' if u.asr_suspect else ''}{(' {' + ents + '}') if ents else ''}"
            f"{(' ? ' + u.clarify) if u.clarify else ''}")
