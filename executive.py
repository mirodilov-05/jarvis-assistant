"""Исполнительный помощник (Jarvis 2.0, фаза 6): цель → проект → задача и ежедневный отчёт из 7 пунктов.

Цели остаются в goals.json (plugins/goals.py), дела — во всех прежних списках (task_layer.py). Здесь добавляется
только уровень проектов: data/projects.json — [{id, title, goal, created, tasks: [{id, text, due, done, blocked, done_at}]}].
Проект может быть без цели; задача — с указанием, почему стоит («ждёт ответа от Ивана»).

report() — 7 пунктов, каждый со своим источником; пустой пункт так и говорит «нет», а не выдумывает:
  1. Главное сегодня     — что делать первым (task_layer.priorities + задачи проектов);
  2. Сроки               — просрочено / сегодня / ближайшие 3 дня;
  3. Расписание          — план дня и пересечения;
  4. Цели и проекты      — прогресс в %, шаг цели на сегодня;
  5. Риски и блокеры     — заблокированные задачи, проекты без следующего шага, проекты без движения 7+ дней;
  6. Ждут ответа         — входящие от подключённых источников (MESSAGE_SOURCES, фаза 7); не подключено — так и сказано;
  7. Следующий шаг       — одно конкретное действие.
"""
from __future__ import annotations

import datetime as dt
import json
import re
import threading
import uuid
from pathlib import Path
from typing import Callable, Optional

import core

PATH: Optional[Path] = None                      # тесты подменяют
_LOCK = threading.Lock()
MESSAGE_SOURCES: list[Callable[[], list[dict]]] = []   # фаза 7: [{"from", "subject", "source", "at"}], без тела письма
STALE_DAYS = 7


def _path() -> Path:
    return PATH or core.DATA / "projects.json"


def load() -> list[dict]:
    try:
        data = json.loads(_path().read_text(encoding="utf-8"))
        return data if isinstance(data, list) else []
    except (OSError, ValueError):
        return []


def save(projects: list[dict]) -> None:
    p = _path()
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps(projects, ensure_ascii=False, indent=1), encoding="utf-8")
    tmp.replace(p)


def _now() -> dt.datetime:
    return core.now().replace(tzinfo=None, microsecond=0)


def _key(text: str) -> str:
    return " ".join(re.findall(r"[a-zа-яё0-9]+", (text or "").lower().replace("ё", "е")))


def find_project(name: str, projects: list[dict] | None = None) -> Optional[dict]:
    projects = load() if projects is None else projects
    k = _key(name)
    exact = [p for p in projects if _key(p["title"]) == k]
    if exact:
        return exact[0]
    part = [p for p in projects if k and (k in _key(p["title"]) or _key(p["title"]) in k)]
    return part[0] if len(part) == 1 else None


def goal_titles() -> list[str]:
    import task_layer
    return [w.text for w in task_layer.items() if w.kind == "goal"]


def add_project(title: str, goal: str = "") -> tuple[dict, bool]:
    """(проект, новый ли). Цель привязывается, только если такая цель есть в goals.json — иначе пусто, без выдумки."""
    with _LOCK:
        projects = load()
        old = find_project(title, projects)
        if old and _key(old["title"]) == _key(title):
            return old, False
        linked = ""
        if goal:
            linked = next((g for g in goal_titles() if _key(goal) in _key(g) or _key(g) in _key(goal)), "")
        p = {"id": uuid.uuid4().hex[:8], "title": title.strip(), "goal": linked, "goal_asked": goal.strip(),
             "created": _now().isoformat(timespec="minutes"), "tasks": []}
        projects.append(p)
        save(projects)
        return p, True


def parse_due(text: str, now: dt.datetime | None = None) -> Optional[str]:
    now = now or _now()
    low = text.lower()
    if "послезавтра" in low:
        return (now + dt.timedelta(days=2)).date().isoformat()
    if "завтра" in low:
        return (now + dt.timedelta(days=1)).date().isoformat()
    if "сегодня" in low:
        return now.date().isoformat()
    m = re.search(r"\b(\d{1,2})[./](\d{1,2})(?:[./](\d{2,4}))?\b", low)
    if m:
        y = int(m.group(3)) if m.group(3) else now.year
        y = y + 2000 if y < 100 else y
        try:
            d = dt.date(y, int(m.group(2)), int(m.group(1)))
        except ValueError:
            return None
        if not m.group(3) and d < now.date() - dt.timedelta(days=30):
            d = d.replace(year=y + 1)
        return d.isoformat()
    m = re.search(r"через (\d+) (?:дн|дня|дней)", low)
    if m:
        return (now + dt.timedelta(days=int(m.group(1)))).date().isoformat()
    return None


def add_task(project: str, text: str, due: str | None = None) -> Optional[dict]:
    with _LOCK:
        projects = load()
        p = find_project(project, projects)
        if not p:
            return None
        t = {"id": uuid.uuid4().hex[:6], "text": text.strip(), "due": due, "done": False, "blocked": "",
             "created": _now().isoformat(timespec="minutes"), "done_at": None}
        p["tasks"].append(t)
        save(projects)
        return {**t, "project": p["title"]}


def _task(text: str, projects: list[dict]) -> tuple[Optional[dict], Optional[dict], int]:
    k = _key(text)
    hits = [(p, t) for p in projects for t in p["tasks"] if not t["done"] and (k in _key(t["text"]) or _key(t["text"]) in k)]
    return (hits[0][0], hits[0][1], 1) if len(hits) == 1 else (None, None, len(hits))


def mark(text: str, done: bool = True, blocked: str = "") -> tuple[str, Optional[dict]]:
    """('ok'|'none'|'many', задача). done=False + blocked — пометить, что стоит и почему."""
    with _LOCK:
        projects = load()
        p, t, n = _task(text, projects)
        if not t:
            return ("none" if n == 0 else "many"), None
        if done:
            t.update(done=True, done_at=_now().isoformat(timespec="minutes"), blocked="")
        else:
            t["blocked"] = blocked or "без причины"
        save(projects)
        return "ok", {**t, "project": p["title"]}


def progress(p: dict) -> tuple[int, int, int]:
    total = len(p["tasks"])
    done = sum(1 for t in p["tasks"] if t["done"])
    return done, total, round(done * 100 / total) if total else 0


def last_move(p: dict) -> dt.datetime:
    stamps = [p.get("created")] + [t.get("done_at") or t.get("created") for t in p["tasks"]]
    return max(dt.datetime.fromisoformat(s) for s in stamps if s)


def risks(now: dt.datetime | None = None) -> list[str]:
    now = now or _now()
    out = []
    for p in load():
        open_ = [t for t in p["tasks"] if not t["done"]]
        for t in open_:
            if t.get("blocked"):
                out.append(f"«{t['text']}» ({p['title']}) стоит: {t['blocked']}")
        if p["tasks"] and not open_:
            continue
        if not open_:
            out.append(f"у проекта «{p['title']}» нет ни одной задачи — нет следующего шага")
        elif all(t.get("blocked") for t in open_):
            out.append(f"в проекте «{p['title']}» все открытые задачи заблокированы")
        if (now - last_move(p)).days >= STALE_DAYS:
            out.append(f"проект «{p['title']}» без движения {(now - last_move(p)).days} дн.")
    return out


def _project_items(now: dt.datetime) -> list[tuple[str, Optional[dt.date], str]]:
    out = []
    for p in load():
        for t in p["tasks"]:
            if not t["done"] and not t.get("blocked"):
                out.append((t["text"], dt.date.fromisoformat(t["due"]) if t.get("due") else None, p["title"]))
    return out


def report(now: dt.datetime | None = None) -> dict[str, list[str]]:
    import task_layer
    now = now or _now()
    today = now.date()
    sec: dict[str, list[str]] = {k: [] for k in ("Главное сегодня", "Сроки", "Расписание", "Цели и проекты",
                                                 "Риски и блокеры", "Ждут ответа", "Следующий шаг")}
    proj = _project_items(now)
    pri = task_layer.priorities(now, limit=5)
    ranked = [(f"{w.text} — {why}", w.due_dt().date() if w.due_dt() else None) for w, why in pri]
    ranked += [(f"{t} (проект «{p}»)" + (f", срок {d.strftime('%d.%m')}" if d else ""), d) for t, d, p in proj]
    ranked.sort(key=lambda x: (x[1] or dt.date.max))
    sec["Главное сегодня"] = [r for r, _ in ranked[:3]]

    items = task_layer.items(now)
    dated = [(w.text, w.due_dt().date(), w.source) for w in items if w.due_dt() and w.kind != "plan"]
    dated += [(f"{t} ({p})", d, "проекты") for t, d, p in proj if d]
    for text, d, src in sorted(dated, key=lambda x: x[1]):
        if d < today:
            sec["Сроки"].append(f"просрочено: {text} (с {d.strftime('%d.%m')}, {src})")
        elif d == today:
            sec["Сроки"].append(f"сегодня: {text} ({src})")
        elif (d - today).days <= 3:
            sec["Сроки"].append(f"{d.strftime('%d.%m')}: {text} ({src})")

    for w in sorted((w for w in items if w.kind == "plan" and w.due_dt() and w.due_dt().date() == today),
                    key=lambda w: w.due_dt()):
        sec["Расписание"].append(f"{w.source_ref.get('from', '')}–{w.source_ref.get('to', '')} {w.text}".strip())
    sec["Расписание"] += [f"пересечение: {c}" for c in task_layer.conflicts(now)]

    for p in load():
        done, total, pct = progress(p)
        goal = f", цель «{p['goal']}»" if p.get("goal") else ""
        sec["Цели и проекты"].append(f"проект «{p['title']}»: {done} из {total} ({pct}%){goal}")
    for w in items:
        if w.kind == "goal":
            sec["Цели и проекты"].append(f"цель «{w.text}»: {w.next_action or 'отметить шаг'}")

    sec["Риски и блокеры"] = risks(now)
    if not MESSAGE_SOURCES:
        sec["Ждут ответа"] = ["почта и мессенджеры не подключены — проверить не могу"]
    for src in MESSAGE_SOURCES:
        try:
            got = src()
            if got is None:                                  # источник есть, но владелец его не подключил
                sec["Ждут ответа"].append("почта не подключена — проверить не могу")
                continue
            for m in got[:5]:
                sec["Ждут ответа"].append(f"{m.get('from', '?')}: «{m.get('subject', '')}» ({m.get('source', '')})")
        except Exception as e:  # noqa: BLE001 — сбой одного источника не роняет отчёт
            sec["Ждут ответа"].append(f"источник недоступен: {e.__class__.__name__}")

    overdue = [s for s in sec["Сроки"] if s.startswith("просрочено")]
    if overdue:
        sec["Следующий шаг"] = [f"закрыть или перенести {overdue[0][len('просрочено: '):]}"]
    elif sec["Главное сегодня"]:
        sec["Следующий шаг"] = [f"начать с: {sec['Главное сегодня'][0]}"]
    elif sec["Риски и блокеры"]:
        sec["Следующий шаг"] = [f"разобрать: {sec['Риски и блокеры'][0]}"]
    return sec


def say_report(now: dt.datetime | None = None, short: bool = False) -> str:
    sec = report(now)
    lines = []
    for i, (title, rows) in enumerate(sec.items(), 1):
        rows = rows[:2 if short else 4]
        lines.append(f"{i}. {title}: " + ("; ".join(rows) if rows else "нет") + ".")
    return "\n".join(lines)
