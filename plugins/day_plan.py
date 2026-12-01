"""Планировщик дня: тайм-блоки, автоплан и голосовые пинки.

«Составь план на день» — Джарвис сам собирает план из домашки (Classroom) и дел
со сроками: домашка — по 90 минут с перерывами, дело — 45 минут, вечером — сон.
Дальше он следит за планом: напоминает за 5 минут до блока, спрашивает «сделал?»,
когда время вышло, и поднимает тревогу, когда дедлайн близко, а блока в плане нет.

Данные: data/day_plan.json — {"days": {"2026-11-30": [блоки]}}.
"""

from __future__ import annotations

import datetime as dt
import importlib.util
import re
import sys
import threading
from pathlib import Path

import core
from core import Ctx, plural_ru, skill

FILE = core.DATA / "day_plan.json"
_LOCK = threading.Lock()
HOMEWORK_MIN, TASK_MIN, GAP_MIN, START_HOUR, MAX_STUDY = 90, 45, 15, 15, 4


def _plug(name: str):
    """Another plugin's module (classroom, tasks): already loaded or loaded now."""
    mod = sys.modules.get(f"jarvis_plugin_{name}")
    if mod is not None:
        return mod
    p = Path(core.PLUGINS_DIR) / f"{name}.py"
    if not p.exists():
        return None
    spec = importlib.util.spec_from_file_location(f"jarvis_plugin_{name}", p)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[f"jarvis_plugin_{name}"] = mod
    spec.loader.exec_module(mod)
    return mod


# ---------------------------------------------------------------------------
# Store
# ---------------------------------------------------------------------------

def _days() -> dict:
    return core.load_json(FILE, {"days": {}}).get("days", {})


def _save(days: dict) -> None:
    with _LOCK:
        core.save_json(FILE, {"days": days})


def _day(date: dt.date) -> list[dict]:
    return _days().get(date.isoformat(), [])


def add_block(date: dt.date, title: str, start: str, end: str, kind: str = "other", ref: str = "") -> dict:
    days = _days()
    blocks = days.setdefault(date.isoformat(), [])
    block = {"id": f"b{len(blocks) + 1}", "title": title[:120], "from": start, "to": end,
             "kind": kind, "done": False, "asked": False}
    if ref:
        block["ref"] = ref
    blocks.append(block)
    _save(days)
    return block


# ---------------------------------------------------------------------------
# Time parsing (pure — the tests check every wording)
# ---------------------------------------------------------------------------

def parse_times(text: str) -> tuple[str, str] | None:
    """«с 16 до 18», «с 16:30 до 18», «в 16 на 2 часа», «в 16», «в полдень»,
    «в полночь», «в 9 вечера», "from 4 to 6", "at 5", 「16時から18時」 -> ("16:00", "18:00")."""
    t = text.lower().replace("ё", "е")

    def _rng(h: int, m: str = "00", dur: int = 1) -> tuple[str, str]:
        return f"{h % 24:02d}:{m}", f"{(h + dur) % 24:02d}:{m}"

    if re.search(r"полдень|полудня|noon", t):
        return _rng(12)
    if re.search(r"полночь|midnight", t):
        return _rng(0)
    m = re.search(r"с (\d{1,2})(?::(\d{2}))? (?:до|по) (\d{1,2})(?::(\d{2}))?", t)
    m = m or re.search(r"from (\d{1,2})(?::(\d{2}))? (?:to|until|till) (\d{1,2})(?::(\d{2}))?", t)
    m = m or re.search(r"(\d{1,2})時(?:から|\s*(?:から|to|–|-))\s*(\d{1,2})時", t)
    if m:
        g = [m.group(i) for i in range(1, 5)]
        if re.match(r"\d+時", m.group(0)) or "時" in m.group(0):      # the Japanese order: 16時から18時
            a, b = int(g[0]), int(g[1])
            return f"{a % 24:02d}:00", f"{b % 24:02d}:00"
        a, b = int(g[0]), int(g[2])
        if b < a:
            b += 12 if b + 12 > a else 24
        return f"{a % 24:02d}:{g[1] or '00'}", f"{b % 24:02d}:{g[3] or '00'}"
    m = re.search(r"в (\d{1,2})(?::(\d{2}))? на (\d{1,2}) час", t)
    if m:
        h, d = int(m.group(1)), int(m.group(3))
        return f"{h:02d}:{m.group(2) or '00'}", f"{(h + d) % 24:02d}:{m.group(2) or '00'}"
    m = re.search(r"at (\d{1,2})(?::(\d{2}))? for (\d{1,2}) hours?", t)
    if m:
        h, d = int(m.group(1)), int(m.group(3))
        return f"{h:02d}:{m.group(2) or '00'}", f"{(h + d) % 24:02d}:{m.group(2) or '00'}"
    m = re.search(r"(?:в|на|at) (\d{1,2})(?::(\d{2}))?(?:\s*(утра|вечера|дня|ночи)|(?:\s*(?:am|pm)))?\b", t)
    m = m or re.search(r"(\d{1,2})時(?:から|に)?", t)
    if m:
        h, part = int(m.group(1)), (m.group(3) or "")
        if part in ("вечера", "дня", "pm"):
            h += 12 if h < 12 else 0                        # «в 9 вечера» -> 21:00, "9 pm" -> 21:00
        elif part in ("ночи", "am"):
            if h == 12 and part != "am":
                h = 0                                       # «в 12 ночи» -> 00:00
            elif 6 <= h < 12:
                h += 12                                     # «в 11 ночи» -> 23:00
        return _rng(h, m.group(2) or "00")
    return None


def _hm(date: dt.date, hm_str: str) -> dt.datetime:
    h, m = (int(x) for x in hm_str.split(":"))
    return dt.datetime.combine(date, dt.time(h, m))


# ---------------------------------------------------------------------------
# The plan itself (pure: takes homework and tasks as data)
# ---------------------------------------------------------------------------

def suggest_plan(day: dt.date, homework: list[dict], tasks: list[dict]) -> list[dict]:
    """homework: [{title, course}], tasks: [{text, id}] -> blocks from 15:00.
    Домашка идёт первой (90 минут + перерыв), потом дела по 45 минут, в конце сон."""
    blocks: list[dict] = []
    cur = dt.datetime.combine(day, dt.time(START_HOUR, 0))

    def put(title: str, minutes: int, kind: str, ref: str = "") -> None:
        nonlocal cur
        blocks.append({"id": f"b{len(blocks) + 1}", "title": title[:120], "kind": kind,
                       "from": cur.strftime("%H:%M"), "to": (cur + dt.timedelta(minutes=minutes)).strftime("%H:%M"),
                       "done": False, "asked": False, "ref": ref})
        cur += dt.timedelta(minutes=minutes + GAP_MIN)

    n_hw = min(len(homework), MAX_STUDY)
    for i, hw in enumerate(homework[:MAX_STUDY]):
        put(f"Домашка: {hw.get('course', '')} — {hw.get('title', '')}", HOMEWORK_MIN, "homework", hw.get("id", ""))
        if i < n_hw - 1:
            put("Отдохнуть", GAP_MIN, "rest")
    for t in tasks[:2]:
        put(f"Дело: {str(t.get('text', ''))[:60]}", TASK_MIN, "task", t.get("id", ""))
    if blocks:
        put("Собраться ко сну", 15, "night")
    return blocks


def save_plan(day: dt.date, blocks: list[dict]) -> None:
    days = _days()
    days[day.isoformat()] = blocks
    _save(days)


def nudge(block: dict, now: dt.datetime, day: dt.date | None = None) -> str:
    """What to say about this block right now: 'start' (за 5 минут), 'over', ''."""
    day = day or now.date()
    a = _hm(day, block["from"])
    b = _hm(day, block["to"])
    if a - dt.timedelta(minutes=5) <= now < a:
        return "start"
    if now >= b and not block.get("done"):
        return "over"
    return ""


def _fmt(b: dict) -> str:
    return ("✓ " if b.get("done") else "") + f"{b['from']}–{b['to']} {b['title']}"


def listing(day: dt.date, lang: str = "ru", only_open: bool = False) -> str:
    blocks = [b for b in _day(day) if not (only_open and b.get("done"))]
    if not blocks:
        return core.pick(lang,
                         ru="План на этот день пустой. Скажите «составь план на день».",
                         uz="Reja bo'sh. «Reja tuz» deb ayting.",
                         en="The plan for this day is empty. Say \"make a plan for the day\".",
                         ja="この日の予定は空です。「計画を立てて」と言ってください。")
    if lang == "ru":
        name = ("сегодня" if day == core.now().date() else "завтра" if day == core.now().date() + dt.timedelta(days=1)
                else day.strftime("%d.%m"))
        head = f"План на {name}: "
    elif lang == "en":
        name = ("today" if day == core.now().date() else "tomorrow" if day == core.now().date() + dt.timedelta(days=1)
                else day.strftime("%d.%m"))
        head = f"Plan for {name}: "
    elif lang == "ja":
        name = ("今日" if day == core.now().date() else "明日" if day == core.now().date() + dt.timedelta(days=1)
                else day.strftime("%m/%d"))
        head = f"{name}の予定："
    else:
        head = f"{day.strftime('%d.%m')} rejasi: "
    return head + ". ".join(_fmt(b) for b in blocks) + "."


# ---------------------------------------------------------------------------
# Watchdog: start reminders, «сделал?» and deadline pressure
# ---------------------------------------------------------------------------

@core.on_start
def watch() -> None:
    import time as _t
    while True:
        _t.sleep(60)
        if core.active_profile_id() in ("game", "night") or core.feature("dnd"):
            continue
        try:
            today = core.now().date()
            days = _days()
            for b in days.get(today.isoformat(), []):
                what = nudge(b, core.now(), today)
                if what in ("start", "over") and not b.get("asked") and not b.get("done"):
                    b["asked"] = True
                    _save(days)
                    core.speak((f"Через пять минут по плану: {b['title']}." if what == "start"
                                else f"Время вышло: {b['title']}. Скажите «сделал {b['id'][1:]}» или перенесите."))
            _deadline_pressure()
        except Exception:  # noqa: BLE001
            core.log.exception("day_plan watch failed")


def _deadline_pressure() -> None:
    """Дедлайн в ближайшие часы, а блока под него нет — предложить."""
    cr = _plug("classroom")
    if not cr:
        return
    soon = []
    for it in cr.for_day(core.now().date()):
        if it.get("due") and dt.timedelta(0) < dt.datetime.fromisoformat(it["due"] + "T23:59") - core.now() \
                <= dt.timedelta(hours=3):
            soon.append(it)
    if not soon:
        return
    titles = " ".join(b["title"].lower() for b in _day(core.now().date()))
    missing = [i for i in soon if i["course"].lower().split()[0] not in titles]
    if missing:
        core.speak(f"По {missing[0]['course']} дедлайн через пару часов, а в плане блока нет. "
                   f"Скажите «запланируй {missing[0]['course']} на час».")


# ---------------------------------------------------------------------------
# Skills
# ---------------------------------------------------------------------------

def _tomorrow(norm: str) -> dt.date:
    return core.now().date() + (dt.timedelta(days=1) if "завтра" in norm or "ertaga" in norm
                                else dt.timedelta(days=0))


@skill(
    "dayplan.suggest",
    title={"ru": "Составить план на день (автоматически)", "uz": "Kun uchun reja tuzish"},
    patterns={"ru": [r"^(?:составь|сделай|построй|составить|строй|построй) план(?: на (?:день|завтра|сегодня))?\??$",
                     r"^план (?:на )?(?:завтра|сегодня) сам\??$",
                     r"^(?:составь|сделай) (?:мне )?(?:умн\w* |авт\w* )?план(?: на завтра)?\??$"],
              "uz": [r"^(?:reja tuz|reja qur)(?: (?:bugun|ertaga))?$"],
              "en": [r"^(?:make|build|create|do)(?: me)?(?: an? )?(?:smart |auto )?plan(?: for (?:the day|today|tomorrow))?\??$",
                     r"^plan (?:for )?(?:today|tomorrow) yourself\??$"],
              "ja": [r"^(?:今日|きょう|明日|あした)?の?(?:プラン|計画|プランを)を?(?:立てて|組んで|作って)(?:ください|くれ)?$",
                     r"^(?:プラン|計画)を?自動で?(?:立てて|作って)$"]},
    examples={"ru": ["Составь план на день", "Составь план на завтра"], "uz": ["Reja tuz"],
              "en": ["Make a plan for the day", "Create a plan for tomorrow"], "ja": ["計画を立てて", "今日のプランを作って"]},
    priority=4,          # раньше assist.write (6): «составь план …» — наш случай, а не «напиши план диплома»
)
def suggest(ctx: Ctx) -> str:
    day = _tomorrow(ctx.norm)
    homework: list[dict] = []
    tasks: list[dict] = []
    try:
        cr = _plug("classroom")
        if cr:
            homework = cr.for_day(day)
    except Exception:  # noqa: BLE001
        core.log.exception("plan: classroom unavailable")
    try:
        tk = _plug("tasks")
        if tk:
            tasks = [t for t in tk.open_tasks()
                     if t.get("due") and dt.date.fromisoformat(str(t["due"])[:10]) <= day + dt.timedelta(days=1)]
    except Exception:  # noqa: BLE001
        core.log.exception("plan: tasks unavailable")
    blocks = suggest_plan(day, homework, tasks)
    if not blocks:
        return ctx.t("На этот день ставить нечего: домашки и дел со сроками нет.",
                     "Bu kunga qo'yadigan narsa yo'q.",
                     "Nothing to schedule for this day: no homework and no tasks with deadlines.",
                     "この日に組み込むものがありません：宿題も期限付きのタスクもありません。")
    save_plan(day, blocks)
    return ctx.t("План готов. ", "Reja tayyor. ", "The plan is ready. ", "予定ができました。") + listing(day, ctx.lang)


@skill(
    "dayplan.add",
    title={"ru": "Запланировать на время", "uz": "Rejaga qo'shish"},
    patterns={"ru": [r"(?:запланируй|добавь в план|запиши в план)\s+(.+?)\s+(?:с|на|в)\s+(.+)$"],
              "uz": [r"rejaga (.+?) (.+)$"],
              "en": [r"(?:schedule|plan|add to (?:my |the )?plan)\s+(.+?)\s+(?:from|at|between)\s+(.+)$"],
              "ja": [r"(?:予定|プラン)に\s*(.+?)\s*を?\s*(\d{1,2}時[^。]*|\d{1,2}[:時][^。]*)$",
                     r"(.+?)を?(\d{1,2}時[^。]*から[^。]*)$"],
              },
    examples={"ru": ["Запланируй домашку с 16 до 18", "Запланируй спорт в 18"], "uz": ["Rejaga sport 18 da"],
              "en": ["Schedule homework from 4 to 6", "Plan sports at 5"], "ja": ["スポーツを16時から18時に予定に入れて"]},
    priority=46,
)
def add(ctx: Ctx) -> str:
    what = ctx.group(1)
    times = parse_times(ctx.group(2)) or parse_times(ctx.text)
    if not times:
        return ctx.t("Не понял время. Скажите так: запланируй домашку с 16 до 18.",
                     "Vaqtni tushunmadim. Masalan: soat 16 dan 18 gacha.",
                     "I didn't get the time. Say it like: schedule homework from 4 to 6.",
                     "時間が分かりませんでした。例：宿題を16時から18時に。")
    day = _tomorrow(ctx.norm)
    kind = "homework" if re.search(r"домашк|учёб|урок|uy ishi|darslari|homework", ctx.norm) else "other"
    b = add_block(day, what, times[0], times[1], kind)
    return ctx.t(f"Записал: {b['from']}–{b['to']} {what}.", f"Yozdim: {b['from']}–{b['to']} {what}.",
                 f"Scheduled: {b['from']}–{b['to']} {what}.", f"入れました：{b['from']}〜{b['to']} {what}。")


@skill(
    "dayplan.list",
    title={"ru": "Мой план на день", "uz": "Mening rejam"},
    patterns={"ru": [r"^(?:мой план|что по плану|посмотри план|покажи (?:мой )?план)(?: на (?:сегодня|завтра))?\??$",
                     r"^план(?: на (?:сегодня|завтра))?\??$"],
              "uz": [r"mening rejam"],
              "en": [r"^(?:my|show my|what s my|show the) plan(?: for (?:today|tomorrow))?\??$",
                     r"^what(?: s| is) on (?:my |the )?(?:plan|schedule)(?: (?:for )?(?:today|tomorrow))?\??$",
                     r"^(?:show|read)(?: me)?(?: my)? (?:plan|schedule)(?: for (?:today|tomorrow))?\??$"],
              "ja": [r"^(?:私|わたし)の?(?:予定|プラン|スケジュール)(?:は)?(?:何|教えて)?(?:ですか)?\??$",
                     r"^(?:今日|きょう|明日|あした)の?(?:予定|プラン)(?:は)?(?:何|教えて)?(?:ですか)?\??$",
                     r"^(?:予定|プラン)を?(?:教えて|見せて)(?:ください)?$"]},
    examples={"ru": ["Мой план", "Что по плану?", "Покажи план"], "uz": ["Mening rejam"],
              "en": ["My plan", "What's on my schedule?"], "ja": ["私の予定は？", "今日の予定を教えて"]},
    priority=46,
)
def list_skill(ctx: Ctx) -> str:
    return listing(_tomorrow(ctx.norm), ctx.lang)


@skill(
    "dayplan.done",
    title={"ru": "Отметить пункт плана выполненным", "uz": "Reja bandini bajarildi deb belgilash"},
    patterns={"ru": [r"(?:сделал|выполнил|закончил|готово)(?: с)? (?:пункт |пункт номер )?(\d+)(?: пункт\w*| дело| домашк\w*)?$",
                     r"(?:пункт|план) (\d+) (?:сделан|выполнен|готов)"],
              "uz": [r"reja (\d+) (?:bajarildi|tugadi)"]},
    examples={"ru": ["Сделал 2", "Готово с 1 пунктом"], "uz": ["1 reja bajarildi"]},
    priority=4,          # раньше tasks.done: «сделал 2» про пункт плана, если план есть
)
def done_skill(ctx: Ctx) -> str | None:
    n = int(ctx.group(1) or 0)
    days = _days()
    blocks = days.get(core.now().date().isoformat(), [])
    b = next((x for x in blocks if x["id"] == f"b{n}"), None)
    if not b:
        # голое «сделал 2» без пункта в плане отдаём дальше (делам); явное «пункт 2» объясняем
        if not re.search(r"пункт|план", ctx.norm):
            return None
        return ctx.t(f"Пункта {n} в плане нет.", f"{n}-reja yo'q.")
    b["done"] = True
    _save(days)
    left = [x for x in blocks if not x.get("done")]
    tail = (f" Ещё {len(left)} {plural_ru(len(left), 'пункт', 'пункта', 'пунктов')}." if left
            else (" План выполнен!" if ctx.lang == "ru" else " Reja bajarildi!"))
    return ctx.t(f"Отлично, {b['title']} закрыт.", f"Zo'r, {b['title']} bajarildi.") + tail
