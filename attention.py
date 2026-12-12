"""Движок приоритетов: одна лента «что требует внимания» из настоящих данных Джарвиса.

Источники (только чтение): личные задачи (data/tasks.json), напоминания, календарь (ICS), задачи проектов
(executive), одобрения, процессы (autonomy), домашка и события proactive (почта, риски проектов, репозитории,
компьютер, ошибки, новые модели). Ничего не выдумывается: нет источника — нет пункта.

Уровни: critical / high / normal / background. Балл 0–100 считается из близости срока, важности источника,
приоритета, который поставил владелец, и того, что владелец уже видел/отложил пункт.

Состояние владельца — data/attention.json:
  dismissed {key: уровень на момент скрытия}  — пункт вернётся, только если станет важнее;
  snoozed   {key: ISO-время}                  — отложен до этого времени;
  priority  {key: уровень}                    — ручной приоритет, Джарвис его не меняет;
  notify    {quiet_from, quiet_to, min_level, telegram, voice, windows}.
"""
from __future__ import annotations

import datetime as dt
import json
import threading
from pathlib import Path
from typing import Callable

import core

LEVELS = ("critical", "high", "normal", "background")
LEVEL_TITLE = {"critical": "Срочно", "high": "Важно", "normal": "Обычное", "background": "Фон"}
RANK = {lv: i for i, lv in enumerate(LEVELS)}
STATE_PATH: Path | None = None          # тесты подменяют
NOW: Callable[[], dt.datetime] | None = None
_LOCK = threading.RLock()

DEFAULT_NOTIFY = {"quiet_from": 23, "quiet_to": 8, "min_level": "high", "telegram": True, "voice": True, "windows": True}


def now() -> dt.datetime:
    return (NOW or core.now)().replace(tzinfo=None, microsecond=0)


# ---- состояние владельца -----------------------------------------------------------------------------------------------
def _path() -> Path:
    return STATE_PATH or core.DATA / "attention.json"


def load_state() -> dict:
    try:
        s = json.loads(_path().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        s = {}
    for k in ("dismissed", "snoozed", "priority"):
        s.setdefault(k, {})
    s["notify"] = {**DEFAULT_NOTIFY, **(s.get("notify") or {})}
    return s


def _save(s: dict) -> None:
    p = _path()
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps(s, ensure_ascii=False, indent=1), encoding="utf-8")
    tmp.replace(p)


def act(key: str, action: str, minutes: int = 0, level: str = "") -> tuple[bool, str]:
    """dismiss / snooze / restore / priority. «Сделано» — это действие над самим источником (задача, одобрение)."""
    key = str(key or "")[:200]
    if not key:
        return False, "нет ключа"
    with _LOCK:
        s = load_state()
        if action == "dismiss":
            cur = next((i for i in items(state=s, include_hidden=True) if i["key"] == key), None)
            s["dismissed"][key] = cur["level"] if cur else "background"
            msg = "Скрыто. Вернётся, только если станет срочнее."
        elif action == "snooze":
            minutes = max(5, min(int(minutes or 60), 7 * 24 * 60))
            until = now() + dt.timedelta(minutes=minutes)
            s["snoozed"][key] = until.isoformat(timespec="minutes")
            msg = f"Отложено до {until:%d.%m %H:%M}."
        elif action == "restore":
            s["dismissed"].pop(key, None)
            s["snoozed"].pop(key, None)
            msg = "Возвращено."
        elif action == "priority":
            if level == "auto":
                s["priority"].pop(key, None)
                msg = "Приоритет снова считает Джарвис."
            elif level in LEVELS:
                s["priority"][key] = level
                msg = f"Приоритет: {LEVEL_TITLE[level].lower()}."
            else:
                return False, "неизвестный уровень"
        else:
            return False, "неизвестное действие"
        _save(s)
    return True, msg


def save_notify(changes: dict) -> dict:
    with _LOCK:
        s = load_state()
        n = s["notify"]
        for k in ("quiet_from", "quiet_to"):
            if k in changes:
                n[k] = max(0, min(23, int(changes[k])))
        if changes.get("min_level") in LEVELS:
            n["min_level"] = changes["min_level"]
        for k in ("telegram", "voice", "windows"):
            if k in changes:
                n[k] = bool(changes[k])
        _save(s)
        return n


def quiet_now(n: dict | None = None, at: dt.datetime | None = None) -> bool:
    n = n or load_state()["notify"]
    h = (at or now()).hour
    a, b = int(n["quiet_from"]), int(n["quiet_to"])
    if a == b:
        return False
    return (a <= h or h < b) if a > b else (a <= h < b)


# ---- уровни ------------------------------------------------------------------------------------------------------------
def level_of(score: int) -> str:
    return "critical" if score >= 85 else "high" if score >= 60 else "normal" if score >= 35 else "background"


def _due_score(due: dt.datetime | None, base: int) -> tuple[int, str]:
    """Чем ближе срок, тем выше балл. Возвращает (балл, человеческий срок)."""
    if not due:
        return base, ""
    left = (due - now()).total_seconds() / 3600
    if left < 0:
        return max(base, 88), "просрочено"
    if left <= 2:
        return max(base, 86), f"через {max(1, int(left * 60))} мин" if left < 1 else "в ближайшие 2 часа"
    if due.date() == now().date():
        return max(base, 72), f"сегодня в {due:%H:%M}"
    if due.date() == now().date() + dt.timedelta(days=1):
        return max(base, 62), f"завтра{f' в {due:%H:%M}' if due.time() != dt.time.min else ''}"
    days = (due.date() - now().date()).days
    return max(base, 50 if days <= 3 else 38 if days <= 7 else 25), f"через {days} дн."


def _parse(v) -> dt.datetime | None:
    if not v:
        return None
    try:
        d = dt.datetime.fromisoformat(str(v))
    except ValueError:
        try:
            d = dt.datetime.combine(dt.date.fromisoformat(str(v)[:10]), dt.time(23, 59))
        except ValueError:
            return None
    return d.replace(tzinfo=None) if d.tzinfo else d


def _item(key, source, title, score, *, reason="", due=None, due_text="", action="", open_="", kind="", ref="",
          who="user", group="") -> dict:
    return {"key": key, "source": source, "title": title, "score": int(score), "reason": reason,
            "due": due.isoformat(timespec="minutes") if isinstance(due, dt.datetime) else (due or ""),
            "due_text": due_text, "action": action, "open": open_, "kind": kind, "ref": ref, "who": who,
            "group": group or key}


# ---- источники ---------------------------------------------------------------------------------------------------------
def src_tasks() -> list[dict]:
    out = []
    for t in core.load_json(core.DATA / "tasks.json", []):
        if t.get("done"):
            continue
        due = _parse(t.get("due"))
        if not due:
            continue
        score, when = _due_score(due, 30)
        reason = "срок прошёл — закройте или перенесите" if when == "просрочено" else ""
        out.append(_item(f"task:{t['id']}", "Задачи", t["text"], score, reason=reason, due=due, due_text=when,
                         action="Отметить выполненной", kind="task", ref=t["id"]))
    return out


def src_reminders() -> list[dict]:
    out = []
    for i, r in enumerate(core.load_json(core.DATA / "reminders.json", [])):
        at = _parse(r.get("at"))
        if not at or at < now() - dt.timedelta(hours=1) or at > now() + dt.timedelta(hours=24):
            continue
        score, when = _due_score(at, 40)
        out.append(_item(f"rem:{r.get('at')}:{r.get('text', '')[:40]}", "Напоминания", r.get("text", "напоминание"),
                         min(score, 80), reason="вы просили напомнить", due=at, due_text=when, kind="reminder", ref=str(i)))
    return out


def calendar_events(days: int = 1) -> tuple[bool, list[dict]]:
    """(подключён ли календарь, события). Нет календаря — (False, [])."""
    cal = _plugin("calendar_ics")
    if not cal:
        return False, []
    try:
        if not cal.ics_urls():
            return False, []
        evs = cal.events(now().date(), days)
    except Exception:  # noqa: BLE001
        core.log.exception("attention calendar")
        return True, []
    out = []
    for e in evs:
        st = e["start"]
        start = st if isinstance(st, dt.datetime) else dt.datetime.combine(st, dt.time.min)
        start = start.replace(tzinfo=None) if start.tzinfo else start
        out.append({"title": e["title"], "start": start.isoformat(timespec="minutes"), "all_day": bool(e.get("all_day")),
                    "location": e.get("location", ""), "source": "Календарь"})
    return True, out


def src_calendar() -> list[dict]:
    out = []
    for e in calendar_events(1)[1]:
        if e["all_day"]:
            continue
        start = _parse(e["start"])
        mins = (start - now()).total_seconds() / 60
        if -10 <= mins <= 90:
            score = 90 if mins <= 30 else 70
            when = "уже идёт" if mins < 0 else f"через {int(mins)} мин"
            out.append(_item(f"cal:{e['start']}:{e['title'][:40]}", "Календарь", e["title"], score,
                             reason="скоро начнётся" + (f" · {e['location']}" if e["location"] else ""),
                             due=start, due_text=when, kind="event"))
    return out


def src_projects() -> list[dict]:
    try:
        import executive
        projects = executive.load()
    except Exception:  # noqa: BLE001
        return []
    out = []
    for p in projects:
        for t in p.get("tasks", []):
            if t.get("done"):
                continue
            if t.get("blocked"):
                out.append(_item(f"blk:{p['title']}:{t['text'][:50]}", "Проекты", f"«{t['text']}» стоит", 62,
                                 reason=f"блокер в проекте «{p['title']}»: {t['blocked']}", kind="project",
                                 action="Разобрать блокер", group=f"proj:{p['title']}"))
            due = _parse(t.get("due"))
            if due:
                score, when = _due_score(due, 30)
                if score >= 50:
                    out.append(_item(f"due:{p['title']}:{t['text']}", "Проекты", t["text"], score,
                                     reason=f"задача проекта «{p['title']}»", due=due, due_text=when, kind="project",
                                     group=f"proj:{p['title']}"))
    return out


def src_approvals() -> list[dict]:
    try:
        import approvals
        pend = approvals.pending()
    except Exception:  # noqa: BLE001
        return []
    out = []
    for a in pend:
        exp = _parse(a.get("expires"))
        left = (exp - now()).total_seconds() / 3600 if exp else 99
        score = 87 if left < 1 else 70
        out.append(_item(f"appr:{a['id']}", "Одобрения", a.get("title", "действие"), score,
                         reason=f"Джарвис ждёт вашего решения (№{a['n']}) — без него ничего не выполнит",
                         due=exp, due_text=f"истекает {exp:%d.%m %H:%M}" if exp else "", action="Посмотреть и решить",
                         open_="approvals", kind="approval", ref=str(a["n"])))
    return out


def src_workflows() -> list[dict]:
    try:
        import autonomy
        wfs = autonomy.load()
    except Exception:  # noqa: BLE001
        return []
    out = []
    for wf in wfs:
        st = wf.get("status")
        if st == "review":
            out.append(_item(f"wf:{wf['id']}:review", "Процессы", f"процесс «{wf['title']}» остановился на ошибке", 80,
                             reason="фоновая работа не завершилась — нужен ваш взгляд", action="Открыть процесс",
                             open_="activity", kind="workflow", ref=wf["id"], who="jarvis"))
        elif st in ("waiting_approval", "waiting_user"):
            out.append(_item(f"wf:{wf['id']}:wait", "Процессы", f"процесс «{wf['title']}» ждёт вас", 58,
                             reason="дальше без вашего решения не пойдёт", action="Открыть процесс", open_="activity",
                             kind="workflow", ref=wf["id"], who="jarvis"))
    return out


def homework_list() -> list[dict]:
    """Домашка, которую подготовил Джарвис. Сдаёт всегда владелец; «сдано» — только если владелец сам так отметил."""
    try:
        import homework
        root = homework._root()
    except Exception:  # noqa: BLE001
        root = core.DATA / "homework"
    out = []
    metas = sorted(Path(root).glob("*/meta.json"), key=lambda p: p.stat().st_mtime, reverse=True)[:30]
    for meta in metas:
        try:
            m = json.loads(meta.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        out.append({"id": m.get("id") or meta.parent.name, "title": m.get("title") or meta.parent.name,
                    "status": "submitted_by_owner" if m.get("owner_submitted") else "prepared",
                    "checked": m.get("ok"), "due": m.get("due") or "", "kind": m.get("kind", ""),
                    "link": m.get("link", ""), "files": m.get("files", [])[:3]})
    return out


def mark_homework_submitted(hid: str, value: bool = True) -> bool:
    """Владелец сам сдал работу и отмечает это. Джарвис ничего не сдаёт."""
    try:
        import homework
        f = homework._root() / str(hid) / "meta.json"
        m = json.loads(f.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        return False
    m["owner_submitted"] = bool(value)
    f.write_text(json.dumps(m, ensure_ascii=False, indent=1), encoding="utf-8")
    return True


def src_homework() -> list[dict]:
    out = []
    for h in homework_list():
        if h["status"] == "submitted_by_owner":
            continue
        due = _parse(h.get("due"))
        score, when = _due_score(due, 45)
        out.append(_item(f"hw:{h['id']}", "Учёба", h["title"], score,
                         reason="работа подготовлена Джарвисом, но НЕ сдана — проверьте и сдайте сами",
                         due=due, due_text=when, action="Проверить работу", open_="tasks", kind="homework", ref=h["id"]))
    return out


_PROACTIVE_SKIP = {"deadlines", "approvals", "workflows"}      # эти считаем сами, точнее


def src_proactive() -> list[dict]:
    try:
        import proactive
    except Exception:  # noqa: BLE001
        return []
    off = set(core.setting("proactive", "off_sources", []) or [])
    out = []
    for name, fn in proactive.SOURCES.items():
        if name in _PROACTIVE_SKIP or name in off:
            continue
        try:
            evs = fn()
        except Exception:  # noqa: BLE001
            core.log.exception("attention proactive %s", name)
            continue
        for e in evs:
            if name == "projects" and " стоит: " in e.title:     # блокеры уже есть из src_projects, точнее
                continue
            score = 20 if name == "ai_models" else e.importance
            src = {"mail": "Почта", "projects": "Проекты", "repos": "Код", "computer": "Компьютер",
                   "errors": "Джарвис", "ai_models": "ИИ-модели"}.get(name, e.kind.capitalize())
            out.append(_item(f"pro:{e.key}", src, e.title, score, reason=e.detail or "", action=e.suggest,
                             kind=name, group=f"{name}:{e.kind}", who="jarvis" if name in ("ai_models", "errors") else "user"))
    return out


TG_CACHE: dict = {"at": 0.0, "rows": [], "busy": False}
TG_TTL = 180.0


def _tg_refresh(tg) -> None:
    try:
        TG_CACHE["rows"] = tg.unread_dialogs()
        TG_CACHE["at"] = __import__("time").time()
    except Exception:  # noqa: BLE001 — нет сети или сессии: лента просто без Telegram
        core.log.info("attention: Telegram unread not read")
    finally:
        TG_CACHE["busy"] = False


def src_telegram() -> list[dict]:
    """Личные непрочитанные (не каналы, не группы, не заглушённые) из вашего Telegram. Только при подключённом
    личном Telegram. Сеть — в фоне раз в 3 минуты: лента никогда не ждёт Telegram."""
    import re
    import threading
    import time
    tg = _plugin("telegram")
    if tg is None or not tg.connected():
        return []
    if time.time() - TG_CACHE["at"] > TG_TTL and not TG_CACHE["busy"]:
        TG_CACHE["busy"] = True
        threading.Thread(target=_tg_refresh, args=(tg,), daemon=True, name="attention-tg").start()
    urgent = re.compile(r"срочн|позвони|перезвони|ответь|сегодня|дедлайн|до вечера|важно|asap|срок", re.I)
    out = []
    for d in TG_CACHE["rows"]:
        if not d.get("is_user") or d.get("muted"):
            continue
        last = d.get("last") or ""
        hot = bool(urgent.search(last))
        n = int(d.get("unread") or 1)
        score = 64 if hot else 50 if n >= 3 else 42
        reason = ("в сообщении: срочность — «" + last[:80] + "»") if hot else f"непрочитанных: {n} · «{last[:80]}»"
        out.append(_item(f"tg:{d['name']}", "Telegram", f"Сообщение от {d['name']}", score, reason=reason,
                         action=f"Прочитай сообщения от {d['name']}", kind="telegram", group="telegram"))
    return out


SOURCES: dict[str, Callable[[], list[dict]]] = {
    "tasks": src_tasks, "reminders": src_reminders, "calendar": src_calendar, "projects": src_projects,
    "approvals": src_approvals, "workflows": src_workflows, "homework": src_homework, "proactive": src_proactive,
    "telegram": src_telegram}


def _plugin(name: str):
    import sys
    return sys.modules.get(f"jarvis_plugin_{name}")


# ---- сборка ------------------------------------------------------------------------------------------------------------
def items(state: dict | None = None, include_hidden: bool = False) -> list[dict]:
    s = state or load_state()
    raw: list[dict] = []
    for name, fn in SOURCES.items():
        try:
            raw.extend(fn())
        except Exception:  # noqa: BLE001
            core.log.exception("attention source %s", name)
    # дубли: один ключ — один пункт (берём важнейший); связанные — в одну группу
    by_key: dict[str, dict] = {}
    for it in raw:
        if it["key"] not in by_key or it["score"] > by_key[it["key"]]["score"]:
            by_key[it["key"]] = it
    groups: dict[str, list[dict]] = {}
    for it in by_key.values():
        groups.setdefault(it["group"], []).append(it)
    out = []
    t = now()
    for members in groups.values():
        members.sort(key=lambda i: -i["score"])
        top = dict(members[0])
        top["related"] = [{"key": m["key"], "title": m["title"], "due_text": m["due_text"]} for m in members[1:]]
        top["level"] = level_of(top["score"])
        top["auto_level"] = top["level"]
        if top["key"] in s["priority"]:
            top["level"] = s["priority"][top["key"]]
            top["user_level"] = True
        hidden = ""
        until = _parse(s["snoozed"].get(top["key"]))
        if until and until > t:
            hidden = f"отложено до {until:%d.%m %H:%M}"
        dis = s["dismissed"].get(top["key"])
        if dis and RANK[top["level"]] >= RANK.get(dis, 3):
            hidden = hidden or "скрыто вами"
        if hidden and not include_hidden:
            continue
        top["hidden"] = hidden
        out.append(top)
    out.sort(key=lambda i: (RANK[i["level"]], -i["score"], i["due"] or "9999"))
    return out


def recommendations(its: list[dict]) -> list[dict]:
    """«Джарвис рекомендует» — только из пунктов ленты, с причиной. Факт и оценка помечены."""
    recs = []
    mine = [i for i in its if i["who"] == "user" and i["level"] in ("critical", "high")]
    if mine:
        i = mine[0]
        recs.append({"title": f"Начните с: {i['title']}", "reason": f"{i['source']}: {i['reason'] or 'самый срочный пункт'}"
                     + (f" ({i['due_text']})" if i["due_text"] else ""), "basis": "факт", "key": i["key"]})
    appr = [i for i in its if i["kind"] == "approval"]
    if appr:
        recs.append({"title": f"Решите {len(appr)} одобрени{'е' if len(appr) == 1 else 'я'}",
                     "reason": "пока вы не ответили, Джарвис ничего из этого не выполнит", "basis": "факт", "open": "approvals"})
    over = [i for i in its if i["due_text"] == "просрочено"]
    if len(over) >= 3:
        recs.append({"title": "Пересмотрите сроки", "reason": f"просрочено пунктов: {len(over)} — часть сроков, видимо, "
                     "нереалистична", "basis": "оценка"})
    hw = [i for i in its if i["kind"] == "homework"]
    if hw:
        recs.append({"title": "Проверьте подготовленную домашку", "reason": "черновик готов; сдаёте вы сами",
                     "basis": "факт", "open": "tasks"})
    return recs[:4]


def deadlines(its: list[dict] | None = None) -> dict:
    """Сроки по корзинам: просрочено / сегодня / завтра / позже (из задач, проектов, домашки)."""
    its = items() if its is None else its
    out = {"overdue": [], "today": [], "tomorrow": [], "later": []}
    t = now()
    for i in its:
        due = _parse(i["due"])
        if not due or i["kind"] in ("approval", "event"):
            continue
        if due < t:
            out["overdue"].append(i)
        elif due.date() == t.date():
            out["today"].append(i)
        elif due.date() == t.date() + dt.timedelta(days=1):
            out["tomorrow"].append(i)
        else:
            out["later"].append(i)
    for v in out.values():
        v.sort(key=lambda i: i["due"])
    return out


# ---- уведомления -------------------------------------------------------------------------------------------------------
def should_notify(item: dict, n: dict | None = None, gaming: bool = False, at: dt.datetime | None = None) -> list[str]:
    """Через какие каналы сообщить о пункте. Фон — никогда; тихие часы и игра — только «срочно» и только Telegram."""
    n = n or load_state()["notify"]
    lv = item["level"]
    if lv == "background" or RANK[lv] > RANK.get(n["min_level"], 1):
        return []
    quiet = quiet_now(n, at)
    if quiet or gaming:
        return ["telegram"] if lv == "critical" and n["telegram"] else []
    return [c for c in ("windows", "telegram", "voice") if n[c]]


# ---- напоминания о расписании (каждые 5 минут, без ИИ и без сети, кроме уже подключённого календаря) ------------------
REMIND_EVERY_MIN = 5
SENDERS: dict[str, Callable[[str, str], bool]] = {}      # тесты подменяют: канал -> (заголовок, текст) -> ok


def _send(channel: str, title: str, text: str) -> bool:
    if channel in SENDERS:
        return SENDERS[channel](title, text)
    try:
        if channel == "windows":
            import notify_win
            return notify_win.toast(title, text)
        if channel == "telegram":
            import remote_bot
            if remote_bot.token() and remote_bot.owner_id():
                remote_bot.send(remote_bot.owner_id(), f"🔔 {title}: {text}")
                return True
            return False
        if channel == "voice":
            core.speak(text, "ru")
            return True
    except Exception:  # noqa: BLE001
        core.log.exception("attention send %s", channel)
    return False


def _gaming() -> bool:
    return bool(getattr(core, "_overrides", {}).get("game"))


def notify(item: dict, state: dict | None = None) -> list[str]:
    """Сообщить о пункте по разрешённым каналам. Возвращает каналы, где получилось."""
    s = state or load_state()
    text = item["title"] + (f" — {item['due_text']}" if item.get("due_text") else "") + (
        f". {item['reason']}" if item.get("reason") else "")
    sent = [c for c in should_notify(item, s["notify"], _gaming()) if _send(c, item["source"], text)]
    if sent:
        core.emit({"type": "attention", "key": item["key"], "level": item["level"], "text": text})
    return sent


def remind_tick() -> list[str]:
    """Один проход: занятие скоро начнётся, домашка на завтра, срочное. Один пункт — одно сообщение,
    повтор только если пункт стал срочнее. Скрытые и отложенные владельцем — не беспокоим."""
    with _LOCK:
        s = load_state()
        seen = s.setdefault("notified", {})
        out = []
        for it in items(state=s):
            # занятия и домашка; задачи, напоминания, одобрения, процессы и события proactive сообщают о себе сами
            if it["kind"] not in ("event", "homework"):
                continue
            prev = seen.get(it["key"])
            if prev and RANK[it["level"]] >= RANK.get(prev, 3):
                continue
            sent = notify(it, s)
            if sent:
                seen[it["key"]] = it["level"]
                out.append(it["key"])
        # старые отметки не копим
        live = {i["key"] for i in items(state=s, include_hidden=True)}
        s["notified"] = {k: v for k, v in seen.items() if k in live}
        _save(s)
    return out


def _loop() -> None:
    import time
    while True:
        time.sleep(REMIND_EVERY_MIN * 60)
        try:
            remind_tick()
        except Exception:  # noqa: BLE001
            core.log.exception("attention remind")


def start() -> bool:
    if not core.setting("attention", "reminders", True):
        return False
    threading.Thread(target=_loop, daemon=True, name="attention").start()
    return True
