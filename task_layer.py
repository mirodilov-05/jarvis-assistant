"""Единый список дел (Jarvis 2.0, этап 7): одна картина поверх пяти хранилищ, без переноса данных.

Источники (каждый остаётся у своего плагина, формат не меняется):
  tasks      data/tasks.json      — дела со сроком (plugins/tasks.py)
  reminder   data/reminders.json  — напоминания и таймеры (plugins/reminders.py)
  homework   data/classroom.json  — домашка из Google Classroom / почты (plugins/classroom.py)
  plan       data/day_plan.json   — блоки плана дня (plugins/day_plan.py)
  goal       data/goals.json      — цели с шагом в день / неделю (plugins/goals.py)

WorkItem — общий вид: что, срок, статус, ОТКУДА (источник и запись в нём), следующий шаг. Этот модуль только читает;
отметить «сделано» или добавить — через функции самих плагинов (mark_done, add_task), чтобы не было двух правд.
priorities() объясняет порядок словами (просрочено, срок сегодня, домашка с дедлайном…), conflicts() находит пересечения
по времени в плане дня и дела, назначенные на занятое время.
"""
from __future__ import annotations

import datetime as dt
import json
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Optional

import core

SOURCE_TITLES = {"tasks": "список дел", "reminder": "напоминания", "homework": "Google Classroom",
                 "plan": "план дня", "goal": "цели"}


def sources() -> dict[str, Path]:
    """Пути к хранилищам. Тесты подменяют этот словарь (SOURCES) на временные файлы."""
    return dict(SOURCES) if SOURCES else {
        "tasks": core.DATA / "tasks.json", "reminder": core.DATA / "reminders.json",
        "homework": core.DATA / "classroom.json", "plan": core.DATA / "day_plan.json", "goal": core.DATA / "goals.json"}


SOURCES: dict[str, Path] = {}


@dataclass
class WorkItem:
    id: str                       # «источник:ключ» — по нему видно, где запись живёт
    kind: str                     # tasks | reminder | homework | plan | goal
    text: str
    due: Optional[str] = None     # ISO-дата или дата-время
    status: str = "open"          # open | done | overdue
    source: str = ""              # человеческое имя источника
    source_ref: dict = field(default_factory=dict)
    next_action: str = ""

    def due_dt(self) -> Optional[dt.datetime]:
        return _parse(self.due)

    def to_dict(self) -> dict:
        return asdict(self)


def _parse(s) -> Optional[dt.datetime]:
    if not s:
        return None
    try:
        v = dt.datetime.fromisoformat(str(s))
    except ValueError:
        try:
            v = dt.datetime.combine(dt.date.fromisoformat(str(s)[:10]), dt.time(23, 59))
        except ValueError:
            return None
    return v.replace(tzinfo=None)


def _load(path: Path, default):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default


def items(now: Optional[dt.datetime] = None, include_done: bool = False) -> list[WorkItem]:
    """Все дела из всех источников. Испорченный или отсутствующий файл — просто пустой источник."""
    now = now or core.now().replace(tzinfo=None)
    src = sources()
    out: list[WorkItem] = []
    for t in _load(src["tasks"], []) or []:
        if not isinstance(t, dict) or not t.get("text"):
            continue
        out.append(WorkItem(f"tasks:{t.get('id', '')}", "tasks", t["text"], t.get("due"),
                            "done" if t.get("done") else "open", SOURCE_TITLES["tasks"], {"id": t.get("id")},
                            "отметить «сделано»" if not t.get("done") else ""))
    for i, r in enumerate(_load(src["reminder"], []) or []):
        if not isinstance(r, dict) or not r.get("at"):
            continue
        out.append(WorkItem(f"reminder:{i}", "reminder", r.get("text") or ("таймер" if r.get("kind") == "timer" else "напоминание"),
                            r.get("at"), "open", SOURCE_TITLES["reminder"], {"index": i, "kind": r.get("kind", "")},
                            "Джарвис напомнит сам"))
    for i, h in enumerate(_load(src["homework"], []) or []):
        if not isinstance(h, dict) or not h.get("title"):
            continue
        out.append(WorkItem(f"homework:{i}", "homework", f"{h.get('course', '')}: {h['title']}".strip(": "), h.get("due"),
                            "done" if h.get("done") else "open", SOURCE_TITLES["homework"],
                            {"index": i, "course": h.get("course", ""), "kind": h.get("kind", ""), "created": h.get("created", "")},
                            "сдать до срока" if h.get("due") else "проверить, есть ли срок"))
    raw_plan = _load(src["plan"], {})
    plan = raw_plan.get("days", {}) if isinstance(raw_plan, dict) else {}
    for day, blocks in plan.items():
        for b in blocks or []:
            if not isinstance(b, dict) or not b.get("title"):
                continue
            out.append(WorkItem(f"plan:{day}:{b.get('id', '')}", "plan", b["title"], f"{day}T{b.get('from', '00:00')}",
                                "done" if b.get("done") else "open", SOURCE_TITLES["plan"],
                                {"day": day, "id": b.get("id"), "from": b.get("from"), "to": b.get("to")}, ""))
    for g in _load(src["goal"], []) or []:
        if not isinstance(g, dict) or not g.get("title"):
            continue
        step = f"{g['per_day']} в день" if g.get("per_day") else f"{g['per_week']} в неделю" if g.get("per_week") else ""
        out.append(WorkItem(f"goal:{g.get('id', '')}", "goal", g["title"], None, "open", SOURCE_TITLES["goal"],
                            {"id": g.get("id")}, f"шаг: {step}" if step else "отметить шаг"))
    for it in out:
        d = it.due_dt()
        if it.status == "open" and d and d < now:
            it.status = "overdue"
    return out if include_done else [x for x in out if x.status != "done"]


def upcoming(days: int = 7, now: Optional[dt.datetime] = None) -> list[WorkItem]:
    now = now or core.now().replace(tzinfo=None)
    end = now + dt.timedelta(days=days)
    return sorted([x for x in items(now) if x.due_dt() and x.due_dt() <= end], key=lambda x: x.due_dt())


def priorities(now: Optional[dt.datetime] = None, limit: int = 5) -> list[tuple[WorkItem, str]]:
    """Что делать первым — и почему. Порядок: просрочено → срок сегодня → завтра → домашка на неделе → остальное."""
    now = now or core.now().replace(tzinfo=None)
    ranked = []
    for x in items(now):
        d = x.due_dt()
        if x.kind == "reminder":
            continue                                      # напоминание сработает само — не «дело»
        if x.status == "overdue":
            score, why = 0, f"просрочено ({_when(d, now)})"
        elif d and d.date() == now.date():
            score, why = 1, f"срок сегодня в {d:%H:%M}" if d.time() != dt.time(23, 59) else "срок сегодня"
        elif d and d.date() == now.date() + dt.timedelta(days=1):
            score, why = 2, "срок завтра"
        elif d and d <= now + dt.timedelta(days=7):
            score, why = 3 if x.kind == "homework" else 4, f"срок {_when(d, now)}"
        elif x.kind == "goal":
            score, why = 6, "цель без срока: шаг каждый день"
        else:
            score, why = 5 if d else 7, "без срока" if not d else f"срок {_when(d, now)}"
        ranked.append((score, d or dt.datetime.max, x, why + f"; источник — {x.source}"))
    ranked.sort(key=lambda r: (r[0], r[1]))
    return [(r[2], r[3]) for r in ranked[:limit]]


def conflicts(now: Optional[dt.datetime] = None) -> list[str]:
    """Пересечения в плане дня и дела со сроком внутри занятого блока."""
    now = now or core.now().replace(tzinfo=None)
    out = []
    blocks = [x for x in items(now) if x.kind == "plan"]
    by_day: dict[str, list[WorkItem]] = {}
    for b in blocks:
        by_day.setdefault(b.source_ref.get("day", ""), []).append(b)
    for day, bs in by_day.items():
        bs.sort(key=lambda b: b.source_ref.get("from") or "")
        for a, b in zip(bs, bs[1:]):
            if (a.source_ref.get("to") or "") > (b.source_ref.get("from") or "99"):
                out.append(f"{day}: «{a.text}» ({a.source_ref.get('from')}–{a.source_ref.get('to')}) пересекается с "
                           f"«{b.text}» ({b.source_ref.get('from')}–{b.source_ref.get('to')})")
    return out


def find(text: str, now: Optional[dt.datetime] = None) -> list[WorkItem]:
    """Дела, где встречаются слова запроса (основы по 5 букв)."""
    import tool_registry
    want = tool_registry.stems(text)
    scored = [(len(want & tool_registry.stems(x.text)), x) for x in items(now, include_done=True)]
    return [x for n, x in sorted(scored, key=lambda p: -p[0]) if n]


def provenance(x: WorkItem) -> str:
    """Откуда дело и срок — словами."""
    ref = x.source_ref
    extra = ""
    if x.kind == "homework":
        extra = f", курс «{ref.get('course', '')}»" + (f", записано {ref.get('created')}" if ref.get("created") else "")
    elif x.kind == "plan":
        extra = f", день {ref.get('day')}, {ref.get('from')}–{ref.get('to')}"
    due = f", срок {x.due}" if x.due else ", без срока"
    return f"«{x.text}» — из источника «{x.source}»{extra}{due}."


def _when(d: Optional[dt.datetime], now: dt.datetime) -> str:
    if not d:
        return "без срока"
    days = (d.date() - now.date()).days
    if days == 0:
        return "сегодня"
    if days == 1:
        return "завтра"
    if days == -1:
        return "вчера"
    if days < 0:
        return f"{-days} дн. назад"
    return f"{d:%d.%m}"


def brief(now: Optional[dt.datetime] = None) -> str:
    """Короткая сводка для голоса: просрочено, сегодня, ближайшее, пересечения."""
    now = now or core.now().replace(tzinfo=None)
    all_ = items(now)
    over = [x for x in all_ if x.status == "overdue" and x.kind != "reminder"]
    today = [x for x in all_ if x.due_dt() and x.due_dt().date() == now.date() and x.status == "open"]
    parts = []
    if over:
        parts.append(f"Просрочено {len(over)}: " + ", ".join(x.text[:40] for x in over[:3]) + ".")
    if today:
        parts.append(f"Сегодня {len(today)}: " + ", ".join(x.text[:40] for x in today[:3]) + ".")
    top = priorities(now, 1)
    if top:
        parts.append(f"Первым — «{top[0][0].text[:50]}»: {top[0][1].split(';')[0]}.")
    cf = conflicts(now)
    if cf:
        parts.append("Пересечение в плане: " + cf[0] + ".")
    return " ".join(parts) or "Горящих дел нет: ни просрочек, ни сроков на сегодня."
