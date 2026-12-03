"""NLU офлайн-правила для когнитивного графа: фраза -> шаги инструментов.

Закрывает желание владельца: «когда я говорю команды — он делает, а не
„я это не умею“». Правила работают без сети и без модели: таймеры, дела,
заметки, расходы, калькулятор, погода, сводка дня, будильники, перевод и
курсы — то, из чего состоит повседневная работа.

    parse("напомни через 20 минут размяться")
        -> [("set_timer", {"minutes": 20, "text": "размяться"})]
    parse("делай кофе")
        -> []                      # не команда: ответит fallback.py подсказками

parse() возвращает список (tool, args) — по порядку выполнения. Цепочки
«сделай X и Y» режутся на отдельные шаги (кроме фраз-«не резать», где «и»
внутри смысла: «напомни купить хлеб и молоко»).
"""
from __future__ import annotations

import ast
import datetime as dt
import operator
import re

# ---------------------------------------------------------------------------
# Нормализация
# ---------------------------------------------------------------------------
def norm(text: str) -> str:
    """Нижний регистр, без пунктуации — но арифметика (25*4, 15% от 4500) и
    разделители «=» и «:» (для своих команд) остаются: калькулятору и алиасам
    нужны эти символы, а словесным шаблонам они не мешают."""
    low = text.lower().replace("ё", "е")
    low = re.sub(r"[^\w\s:.+*/%()=-]", " ", low)
    low = re.sub(r"\s+", " ", low).strip()
    low = re.sub(r"^(?:эй |хей )?(?:джарвис|прайм|jarvis|prime)\s+", "", low)
    return low.strip(" ,.!?:")


# ---------------------------------------------------------------------------
# Числа и время
# ---------------------------------------------------------------------------
_WORDS = {"один": 1, "одну": 1, "два": 2, "две": 2, "три": 3, "четыре": 4, "пять": 5,
          "шесть": 6, "семь": 7, "восемь": 8, "девять": 9, "десять": 10,
          "пятнадцать": 15, "двадцать": 20, "тридцать": 30, "сорок": 40,
          "пятьдесят": 50, "шестьдесят": 60, "полтора": 1.5}


def _num(s: str) -> float:
    try:
        return float(s.strip().replace(",", "."))
    except ValueError:
        return _WORDS.get(s.strip(), 0.0)


def _minutes(s: str) -> float:
    """«20 минут», «полчаса», «2 часа», «90 секунд» -> минуты;  — не разобралось."""
    s = s.strip()
    if not s:
        return 0.0
    if re.fullmatch(r"полчаса|пол часа", s):
        return 30.0
    m = re.fullmatch(r"(?:около |примерно |за )?([\d.,]+|\w+)\s*(минут\w*|мин\w*|час\w*|секунд\w*|сек\w*)", s)
    if not m:
        return 0.0
    n = _num(m.group(1))
    if m.group(2).startswith("сек"):
        return n / 60
    if m.group(2).startswith("час"):
        return n * 60
    return n


def _first_minutes(text: str) -> float:
    """Первое упоминание длительности: «через 20 минут», «на полчаса»."""
    m = re.search(r"(?:через|на|за)\s+(пол(?:часа|минуты)|[\d.,]+\s*\w*)", text)
    if m:
        return _minutes(m.group(1))
    return 0.0


def _clock(text: str) -> str:
    """«в 18:30», «в 7 утра» -> «18:30»/«07:00»; '' — если времени нет.
    Число без «в/на» перед ним временем не считается: «напомни купить 5 яблок»."""
    m = re.search(r"(?<!\d)(\d{1,2}):(\d{2})(?!\d)", text)
    if m and int(m.group(1)) < 24 and int(m.group(2)) < 60:
        return f"{int(m.group(1)):02d}:{m.group(2)}"
    m = re.search(r"(?:в|на)\s+(\d{1,2})(?!\d)(?:\s*(?:утра|дня|вечера|ночи))?\b", text)
    if m and int(m.group(1)) < 24:
        return f"{int(m.group(1)):02d}:00"
    return ""


_DAYS = ["понедельник", "вторник", "среда", "четверг", "пятница", "суббота", "воскресенье"]


def _task_when(text: str) -> str:
    """Срок дела: «завтра», «сегодня», «в пятницу» -> ISO-дата; '' — без срока."""
    base = dt.date.today()
    if re.search(r"\bзавтра\b", text):
        return (base + dt.timedelta(days=1)).isoformat()
    if re.search(r"\bпослезавтра\b", text):
        return (base + dt.timedelta(days=2)).isoformat()
    if re.search(r"\bсегодня\b", text):
        return base.isoformat()
    for i, d in enumerate(_DAYS):
        if re.search(rf"\b{d}\b", text):
            delta = (i - base.weekday()) % 7 or 7
            return (base + dt.timedelta(days=delta)).isoformat()
    return ""


# ---------------------------------------------------------------------------
# Калькулятор без eval(): только арифметика из белого списка
# ---------------------------------------------------------------------------
_OPS = {ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul,
        ast.Div: operator.truediv, ast.Mod: operator.mod, ast.Pow: operator.pow,
        ast.USub: operator.neg, ast.UAdd: operator.pos}


def _arith(expr: str):
    def ev(node):
        if isinstance(node, ast.Expression):
            return ev(node.body)
        if isinstance(node, ast.Constant) and isinstance(node.value, (int, float)):
            return node.value
        if isinstance(node, ast.BinOp) and type(node.op) in _OPS:
            return _OPS[type(node.op)](ev(node.left), ev(node.right))
        if isinstance(node, ast.UnaryOp) and type(node.op) in _OPS:
            return _OPS[type(node.op)](ev(node.operand))
        raise ValueError("not arithmetic")
    return ev(ast.parse(expr, mode="eval"))


def _calc_args(text: str) -> dict | None:
    """«посчитай 15% от 4500», «сколько будет 150 плюс 30», «25*4» -> {'expression': '…'}."""
    expr = text
    m = re.search(r"(?:посчитай|вычисли|сколько будет|сколько это|реши)\s+(.+)$", expr)
    if m:
        expr = m.group(1)
    expr = expr.replace(",", ".").replace("×", "*").replace("÷", "/")
    m = re.search(r"([\d.]+)\s*(?:%|процент\w*)\s*от\s*([\d.]+)|([\d.]+)\s+от\s+([\d.]+)", expr)
    if m:
        p, whole = (m.group(1), m.group(2)) if m.group(1) else (m.group(3), m.group(4))
        return {"expression": f"{whole}*{p}/100"}
    for word, sym in (("плюс", "+"), ("минус", "-"), ("умножить на", "*"), ("умножить", "*"),
                      ("разделить на", "/"), ("разделить", "/"), ("делить на", "/")):
        expr = expr.replace(word, sym)
    expr = expr.strip(" =?.")
    if not re.fullmatch(r"[\d\s.\-+*/()%]+", expr):
        return None
    try:
        _arith(expr)
    except Exception:  # noqa: BLE001 — не арифметика: не наша команда
        return None
    return {"expression": expr} if re.search(r"\d", expr) and re.search(r"[-+*/%]", expr) else None


# ---------------------------------------------------------------------------
# Правила: (шаблон, инструмент, сбор аргументов). Сперва специфичные.
# ---------------------------------------------------------------------------
_RULES: list[tuple[re.Pattern, str, object]] = []


def rule(rx: str, tool: str):
    compiled = re.compile(rx, re.I)

    def deco(fn):
        _RULES.append((compiled, tool, fn))
        return fn
    return deco


# --- таймеры и будильники: сперва помощники, потом правила -------------------
def _timer_args(t: str) -> dict | None:
    """«таймер на 10 минут», «засеки 5 минут на чай»."""
    mins = _first_minutes(t)
    if not mins:
        m = re.search(r"(\d+(?:[.,]\d+)?)\s*(минут\w*|секунд\w*|час\w*)", t)
        if not m:
            return None
        mins = _minutes(f"{m.group(1)} {m.group(2)}")
    text = re.sub(r"^.*?(?:таймер|засеки|засечь)\w*", "", t)
    text = re.sub(r"(?:на|через|за)\s+пол(?:часа|минуты)|(?:на|через|за)\s+[\d.,]+\s*\w*", "", text)
    return {"minutes": mins, "text": norm(re.sub(r"\s+", " ", text)).strip(" ,.") or "таймер"}


def _reminder_args(m, t: str) -> dict | None:
    """«напомни через 20 минут размяться» / «напомни в 18:30 выключить утюг»."""
    mins = _first_minutes(t)
    clock = _clock(t)
    if not mins and not clock:
        return None          # «напомни купить хлеб» — без времени это дело, не таймер
    text = re.sub(r"^.*?напом\w*\s+(?:мне\s+)?", "", t)
    if mins:
        text = re.sub(r"(?:через|на|за)\s+пол(?:часа|минуты)|(?:через|на|за)\s+[\d.,]+\s*\w*", " ", text)
    else:
        text = re.sub(r"(?:в|на)\s*\d{1,2}(?:[:.]\d{2})?\s*(?:утра|дня|вечера|ночи)?", " ", text)
        mins = _minutes_until(clock)
    return {"minutes": mins, "text": norm(re.sub(r"\s+", " ", text)).strip(" ,.") or "напоминание"}


def _minutes_until(clock: str) -> float:
    """«в 18:30» -> сколько минут осталось (сегодня, иначе завтра)."""
    h, mi = (int(x) for x in clock.split(":"))
    now = dt.datetime.now()
    when = now.replace(hour=h, minute=mi, second=0, microsecond=0)
    if when <= now:
        when += dt.timedelta(days=1)
    return round((when - now).total_seconds() / 60, 1)


rule(r"\b(?:таймер|засеки|засечь)\b", "set_timer")(lambda m, t: _timer_args(t))

rule(r"\b(?:напомни|напоминание)\b", "set_timer")(_reminder_args)

rule(r"^напом\w*\s+(?:мне\s+)?(.{3,})$", "add_task")(lambda m, t: {"text": m.group(1).strip(" ,.")})
rule(r"\b(?:разбуди|будильник)\b", "set_alarm")(
    lambda m, t: {"time": _clock(t)} if _clock(t) else None)

rule(r"\b(?:отмени|убей|сотри)\b.*\b(?:напоминания|таймеры|будильники)\b", "cancel_timers")(lambda m, t: {})
rule(r"\b(?:мои )?(?:напоминания|таймеры|будильники)\b", "timers_status")(lambda m, t: {})


# --- дела -------------------------------------------------------------------
rule(r"\b(?:добавь|добавить|запиши|впиши)\b.*\b(?:дело|задачу|дела|задачи)\b (.+)|^дело (.+)", "add_task")(
    lambda m, t: {"text": (m.group(1) or m.group(2)).strip(" ,."),
                 **({"due": _task_when(t)} if _task_when(t) else {})})

rule(r"^(?:надо|нужно|не забыть) (.+)$", "add_task")(
    lambda m, t: {"text": m.group(1).strip(" ,.")})

rule(r"\b(?:сделал|выполнил|закончил|готово)\b\s*(?:дело|задачу)?\s*(?:номер\s*)?(\d+)", "finish_task")(
    lambda m, t: {"task_id": int(m.group(1))})

rule(r"\b(?:сделал|выполнил|закончил|готово|вычеркни)\b\s*(?:дело|задачу)?\s+(?!\d)(.{3,})", "finish_task_text")(
    lambda m, t: {"text": m.group(1).strip(" ,.")})

rule(r"\b(?:мои дела|дела на (?:сегодня|завтра)|какие дела|что по делам|список дел|главное|сколько дел|что (?:мне )?надо сделать)\b",
     "list_tasks")(lambda m, t: {})

# --- цели и заметки ---------------------------------------------------------
rule(r"^(?:цель|цель:) (.+)$", "add_goal")(lambda m, t: {"title": m.group(1).strip(" ,.")})
rule(r"\b(?:мои цели|прогресс(?: по целям)?)\b", "goals_progress")(lambda m, t: {})

rule(r"\b(?:найди|поищи)\s+в\s+(?:моих\s+)?заметках\s+(.+)|\bчто я говорил про (.+)|\bпомнишь (.+)", "search_notes")(
    lambda m, t: {"query": (m.group(1) or m.group(2) or m.group(3)).strip(" ?")})

rule(r"\b(?:прочитай|мои|покажи)\s+заметки\b|заметки за сегодня", "list_notes")(
    lambda m, t: {"today_only": bool(re.search(r"сегодня", t))})

rule(r"\bудали последнюю заметку\b", "delete_note")(lambda m, t: {"note_id": 0})

rule(r"\b(?:заметка|запомни|запишу)\b[:,]?\s*(.*)", "add_note")(
    lambda m, t: {"text": norm(m.group(1)).strip(" ,.")} if norm(m.group(1)) else None)

# --- расходы ----------------------------------------------------------------
rule(r"\b(?:потратил|потратила|расход)\s+(?:(\d+(?:[.,]\d+)?)\s*)?(?:на|за)?\s*([а-яa-z][\w\s-]*)", "add_expense")(
    lambda m, t: {"amount": _num(m.group(1)) if m.group(1) else 0.0,
                  "category": norm(m.group(2))[:40]} if m.group(1) else None)

rule(r"\b(?:сколько (?:я )?потратил|мои расходы|расходы)\b(?:\s+(сегодня|за неделю|за месяц))?", "expenses_summary")(
    lambda m, t: {"period": _exp_period(m.group(1) or t)})

# --- информация --------------------------------------------------------------
rule(r"\b(?:погода|на улице)\b", "weather")(lambda m, t: {"city": _city(t)})
rule(r"\b(?:который час|сколько времени|какое сегодня число|какой сегодня день|какая дата|время|дата)\b",
     "now_datetime")(lambda m, t: {})
rule(r"\b(?:что я (?:сегодня )?делал|сводка дня|итоги дня|как прошел день|чем занимался)\b", "day_summary")(
    lambda m, t: {})
rule(r"\b(?:что ты умеешь|твои возможности|что можешь|команды|помощь|help)\b", "capabilities")(lambda m, t: {})

# --- вычисления и деньги -----------------------------------------------------
rule(r"\b(?:посчитай|вычисли|сколько будет|сколько это|реши)\b|^[\d(]", "calculate")(lambda m, t: _calc_args(t))
rule(r"\b(?:курс|сколько стоит)\b.*\b(доллар\w*|рубл\w*|евро|сум\w*|биткоин\w*|usdt|эфир\w*)\b", "rates")(
    lambda m, t: {"what": m.group(1)})
rule(r"(\d+(?:[.,]\d+)?)\s*(доллар\w*|евро|рубл\w*|сум\w*|тенге)\s*(?:это\s*)?(?:сколько|в)\s*(?:в\s*)?(доллар\w*|рубл\w*|евро|сум\w*|тенге)",
     "convert_currency")(
    lambda m, t: {"amount": _num(m.group(1)), "frm": m.group(2), "to": m.group(3)})

# --- интернет ----------------------------------------------------------------
rule(r"\b(?:найди|поищи|погугли|загугли)\b.*\b(?:в интернете|в сети|в гугле)\b", "web_search")(
    lambda m, t: {"query": _after(t, r"(?:в интернете|в сети|в гугле)")})
rule(r"\b(?:что такое|кто такой|кто такая)\b (.+)", "web_search")(
    lambda m, t: {"query": m.group(1).strip(" ?")})
rule(r"\b(?:открой|зайди на|зайди в)\s+(ютуб|ютюб|ютуб\w*|гугл|youtube|инстаграм\w*|телеграм\w*|википеди\w*|гитхаб)\b",
     "open_url")(lambda m, t: {"site": m.group(1)})

# --- перевод -----------------------------------------------------------------
rule(r"\bпереведи (.+?) (?:на|по) (английский|узбекский|русский|японский|немецкий|французский|турецкий|китайский)", "translate")(
    lambda m, t: {"text": m.group(1).strip(), "language": m.group(2)})

# --- обучение командам --------------------------------------------------------
rule(r"\b(?:запомни команду|создай команду|новая команда)\b[:\s]+(.+?)\s*=\s*(.+)$", "save_alias")(
    lambda m, t: {"phrase": norm(m.group(1)).strip(" ,"), "means": m.group(2).strip(" ,.")})


def _after(text: str, rx: str) -> str:
    m = re.search(rf"(?:{rx})\s+(.+)$", text)
    return norm(m.group(1)).strip(" ,.") if m else ""


def _city(t: str) -> str:
    m = re.search(r"(?:погода|погоду|на улице)(?: сегодня| завтра)?\s+(?:в|во)\s+([\w\s-]{2,30})", t)
    return m.group(1).strip() if m else ""


def _exp_period(s: str) -> str:
    if "недел" in s:
        return "week"
    if "месяц" in s:
        return "month"
    return "today"


# ---------------------------------------------------------------------------
# Каталог возможностей — источник правды для подсказок и страницы сферы
# ---------------------------------------------------------------------------
CATALOG: list[tuple[str, list[str]]] = [
    ("Дела", ["добавь дело купить хлеб на завтра", "какие дела на сегодня", "сделал купить хлеб", "главное"]),
    ("Цели", ["цель выучить английский", "прогресс по целям"]),
    ("Заметки", ["заметка код от домофона 4567", "прочитай заметки", "найди в заметках код", "что я говорил про пароль"]),
    ("Расходы", ["потратил 500 на еду", "сколько я потратил за неделю"]),
    ("Таймеры", ["таймер на 10 минут", "напомни через 20 минут размяться", "разбуди в 7 утра", "мои таймеры", "отмени таймеры"]),
    ("Расчёты", ["посчитай 15% от 4500", "сколько будет 150 плюс 30", "курс доллара", "100 долларов в сумах"]),
    ("Информация", ["погода в Ташкенте", "который час", "сводка дня", "что я сегодня делал"]),
    ("Интернет", ["найди в интернете история узбекистана", "что такое квантовый компьютер", "открой ютуб"]),
    ("Перевод", ["переведи доброе утро на английский"]),
    ("Обучение", ["запомни команду вечер = выключи телевизор и добавь дело лечь спать"]),
]

ALL_EXAMPLES = [ex for _, exs in CATALOG for ex in exs]


# ---------------------------------------------------------------------------
# Разговорные фразы без инструментов
# ---------------------------------------------------------------------------
_SMALLTALK = [
    (r"^(?:привет|здравствуй\w*|доброе утро|добрый день|добрый вечер|хай|салам)\b[!.]?\s*(?:джарвис)?$",
     "Здравствуйте! Я на связи: дела, заметки, таймеры, расчёты и погода — без интернета."),
    (r"^как (?:у тебя |у вас )?(?:дела|жизнь)\??$", "Всё работает по правилам, без единой модели. Чем займёмся?"),
    (r"^(?:спасибо|благодарю|рахмат)\b", "Всегда пожалуйста."),
    (r"^(?:пока|до свидания|спокойной ночи)\b", "До связи."),
    (r"^(?:ты тут|ты здесь)\?*$", "На связи."),
]


def smalltalk(text: str) -> str | None:
    low = norm(text).strip(" ?!,.")
    for rx, answer in _SMALLTALK:
        if re.match(rx, low):
            return answer
    return None


# ---------------------------------------------------------------------------
# Главный разбор: фраза -> шаги
# ---------------------------------------------------------------------------
_NOT_SPLIT = re.compile(r"запомни команду|заметк\w*|напомни|потратил|переведи|что такое|найди", re.I)
_SPLIT = re.compile(r"\s+(?:и|потом|затем|после этого)\s+(?=(?:открой|закрой|включи|выключи|добавь|добавить|запиши|"
                    r"напомни|поставь|найди|покажи|прочитай|сделай|сделал|удали|запомни|посчитай|сколько|погода)\b)", re.I)


def parse(text: str) -> list[tuple[str, dict]]:
    """Фраза -> [(tool, args), …] по порядку выполнения. [] — не команда."""
    low = norm(text)
    if not low or len(low) > 200:
        return []
    # обучение своей команде — особый случай: «и» внутри смысла не режем
    m = re.search(r"\b(?:запомни команду|создай команду|новая команда)\b[:\s]+(.+?)\s*=\s*(.+)$", low)
    if m:
        return [("save_alias", {"phrase": norm(m.group(1)).strip(" ,."), "means": m.group(2).strip(" ,.")})]
    if _NOT_SPLIT.search(low):
        parts = [low]
    else:
        parts = [p.strip(" ,.") for p in _SPLIT.split(low) if p.strip(" ,.")] or [low]
    steps: list[tuple[str, dict]] = []
    for part in parts[:4]:
        step = _one(part)
        if step:
            steps.append(step)
    # записал — сразу показал: как в старом интенте, «записал и вот список»
    if steps and steps[0][0] == "add_task" and all(t != "list_tasks" for t, _ in steps):
        steps.append(("list_tasks", {}))
    return steps


def _one(low: str) -> tuple[str, dict] | None:
    """Одна фраза -> (инструмент, аргументы). Первым — телевизор: его фразы
    (в них назван телевизор) разбирает та же таблица, что и Prime OS."""
    from prime.core.tv_intents import tv_intent
    ti = tv_intent(low)
    if ti:
        return ti
    for rx, tool, args_fn in _RULES:
        m = rx.search(low)
        if not m:
            continue
        try:
            args = args_fn(m, low)
        except Exception:  # noqa: BLE001 — правило не собралось: пробуем следующее
            args = None
        if args is not None:
            return (tool, args)
    return None
