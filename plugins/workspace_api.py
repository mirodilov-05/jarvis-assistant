"""Данные для окна «Рабочее пространство» (web/v4). Только настоящие данные Джарвиса, ничего не выдумывается.

GET  /api/j4/home          — главная: внимание, расписание на сегодня, сроки, задачи, цели, рекомендации, фон
GET  /api/j4/schedule      — расписание на N дней (календарь, напоминания, задачи со сроком)
GET  /api/j4/goals         — цели и проекты с настоящим прогрессом
GET  /api/j4/comms         — связь: что подключено, письма ждут ответа, черновики Джарвиса
GET  /api/j4/settings      — уведомления и подключения (ключей наружу нет — только «есть/нет»)
POST /api/j4/attention     — {key, action: dismiss|snooze|restore|priority, minutes?, level?}
POST /api/j4/notify        — правила уведомлений
POST /api/j4/homework      — {hid, submitted: bool}: владелец сам отметил, что сдал
"""
from __future__ import annotations

import asyncio
import datetime as dt
import sys

import attention
import core

WEEK = ["понедельник", "вторник", "среда", "четверг", "пятница", "суббота", "воскресенье"]
MONTHS = ["января", "февраля", "марта", "апреля", "мая", "июня", "июля", "августа", "сентября", "октября", "ноября",
          "декабря"]


def _plugin(name: str):
    return sys.modules.get(f"jarvis_plugin_{name}")


def _greeting(t: dt.datetime) -> str:
    h = t.hour
    return "Доброй ночи" if h < 5 else "Доброе утро" if h < 12 else "Добрый день" if h < 18 else "Добрый вечер"


def _tasks() -> dict:
    """Личные задачи владельца и то, что делает Джарвис (процессы)."""
    mine = []
    for t in core.load_json(core.DATA / "tasks.json", []):
        if t.get("done"):
            continue
        due = attention._parse(t.get("due"))
        score, when = attention._due_score(due, 30)
        mine.append({"id": t["id"], "text": t["text"], "due": t.get("due") or "", "due_text": when,
                     "level": attention.level_of(score) if due else "normal", "created": t.get("created", "")})
    mine.sort(key=lambda x: (x["due"] or "9999", x["created"]))
    jarvis = []
    try:
        import autonomy
        for wf in autonomy.load():
            if wf.get("status") in ("done", "stopped"):
                continue
            steps = wf.get("steps", [])
            done = sum(1 for s in steps if s.get("status") == "done")
            jarvis.append({"id": wf["id"], "title": wf["title"], "status": wf.get("status", ""),
                           "steps_done": done, "steps_total": len(steps)})
    except Exception:  # noqa: BLE001
        core.log.exception("workspace jarvis tasks")
    done_today = [t for t in core.load_json(core.DATA / "tasks.json", [])
                  if t.get("done") and (t.get("done_at") or "").startswith(attention.now().date().isoformat())]
    return {"mine": mine, "jarvis": jarvis, "done_today": len(done_today)}


def _goal_progress(g: dict, today: dt.date) -> dict:
    log = g.get("log") or {}
    if g.get("per_day"):
        got = int(log.get(today.isoformat(), 0) or 0)
        return {"basis": "шагов сегодня", "done": got, "target": int(g["per_day"])}
    if g.get("per_week"):
        monday = today - dt.timedelta(days=today.weekday())
        got = sum(int(v or 0) for k, v in log.items() if monday.isoformat() <= k <= today.isoformat())
        return {"basis": "шагов за неделю", "done": got, "target": int(g["per_week"])}
    return {"basis": "", "done": 0, "target": 0}


def goals() -> dict:
    today = attention.now().date()
    out_goals = []
    for g in core.load_json(core.DATA / "goals.json", []):
        out_goals.append({"id": g.get("id"), "title": g.get("title", ""), "created": g.get("created", ""),
                          "progress": _goal_progress(g, today)})
    projects = []
    try:
        import executive
        risks = executive.risks()
        for p in executive.load():
            done, total, pct = executive.progress(p)
            open_ = [t for t in p["tasks"] if not t["done"]]
            open_.sort(key=lambda t: t.get("due") or "9999")
            nxt = open_[0] if open_ else None
            projects.append({
                "id": p["id"], "title": p["title"], "goal": p.get("goal", ""), "done": done, "total": total,
                "pct": pct if total else None,
                "next": ({"text": nxt["text"], "due": nxt.get("due") or "", "blocked": nxt.get("blocked") or ""}
                         if nxt else None),
                "blocked": [t["text"] for t in open_ if t.get("blocked")],
                "risks": [r for r in risks if f"«{p['title']}»" in r or f"({p['title']})" in r],
                "tasks": [{"text": t["text"], "done": t["done"], "due": t.get("due") or "", "blocked": t.get("blocked") or ""}
                          for t in p["tasks"]][:30]})
    except Exception:  # noqa: BLE001
        core.log.exception("workspace projects")
    return {"goals": out_goals, "projects": projects}


def schedule(days: int = 1) -> dict:
    t = attention.now()
    connected, evs = attention.calendar_events(days)
    rows = [{"kind": "event", "title": e["title"], "start": e["start"], "all_day": e["all_day"],
             "location": e["location"], "source": "Календарь"} for e in evs]
    edge = t + dt.timedelta(days=days)
    for r in core.load_json(core.DATA / "reminders.json", []):
        at = attention._parse(r.get("at"))
        if at and t.replace(hour=0, minute=0) <= at < edge.replace(hour=0, minute=0) + dt.timedelta(days=1 if days == 1 else 0):
            rows.append({"kind": "reminder", "title": r.get("text") or "напоминание", "start": at.isoformat(timespec="minutes"),
                         "all_day": False, "location": "", "source": "Напоминание"})
    for task in core.load_json(core.DATA / "tasks.json", []):
        due = attention._parse(task.get("due"))
        if task.get("done") or not due:
            continue
        if t.date() <= due.date() < (t + dt.timedelta(days=days)).date():
            rows.append({"kind": "task", "title": task["text"], "start": due.isoformat(timespec="minutes"),
                         "all_day": due.time() == dt.time.min, "location": "", "source": "Задача", "id": task["id"]})
    rows.sort(key=lambda r: (r["start"][:10], not r["all_day"], r["start"]))
    nxt = next((r for r in rows if not r["all_day"] and r["start"] >= t.isoformat(timespec="minutes")), None)
    return {"calendar_connected": connected, "items": rows, "next": nxt}


def _integrations() -> list[dict]:
    """Что подключено. Только факт наличия связи — без ключей и адресов."""
    out = []
    try:
        import connections
        data = connections.load()
        out.append({"id": "email", "title": "Почта", "on": bool(data.get("email")),
                    "detail": f"ящиков: {len(data.get('email') or [])}" if data.get("email") else "не подключена"})
        tg = _plugin("telegram")
        out.append({"id": "telegram", "title": "Telegram", "on": bool(tg and tg.connected()),
                    "detail": "личные сообщения" if tg and tg.connected() else "не подключён"})
        out.append({"id": "whatsapp", "title": "WhatsApp", "on": bool((data.get("whatsapp") or {}).get("enabled")),
                    "detail": "через официальный WhatsApp Web (QR)" if (data.get("whatsapp") or {}).get("enabled")
                    else "не подключён"})
    except Exception:  # noqa: BLE001
        core.log.exception("workspace integrations")
    cal = _plugin("calendar_ics")
    try:
        n = len(cal.ics_urls()) if cal else 0
    except Exception:  # noqa: BLE001
        n = 0
    out.append({"id": "calendar", "title": "Календарь", "on": bool(n), "detail": f"календарей: {n}" if n else "не подключён"})
    try:
        import remote_bot
        out.append({"id": "bot", "title": "Бот Telegram (уведомления)", "on": bool(remote_bot.token() and remote_bot.owner_id()),
                    "detail": "управление и уведомления" if remote_bot.token() else "не настроен"})
    except Exception:  # noqa: BLE001
        pass
    return out


def _ai() -> list[dict]:
    """ИИ-провайдеры: есть ли ключ и проверялся ли он. «Подключён» — только если ключ есть; работу ключа
    показывает кнопка проверки в настройках."""
    out = []
    try:
        import cloud
        st = cloud.status()
        names = {"groq": "Groq", "gemini": "Google Gemini", "openai": "OpenAI GPT", "anthropic": "Anthropic Claude",
                 "deepseek": "DeepSeek", "xai": "xAI Grok", "mistral": "Mistral", "openrouter": "OpenRouter"}
        for k, title in names.items():
            has = st.get(k) if k in ("groq", "gemini") else (st.get("extra") or {}).get(k)
            out.append({"id": k, "title": title, "key": bool(has)})
        local = core.setting("orchestrator", "local_model", "")
        out.append({"id": "local", "title": "Локальная модель (Ollama)", "key": bool(local), "detail": local or ""})
    except Exception:  # noqa: BLE001
        core.log.exception("workspace ai")
    return out


def _background() -> dict:
    act, done, problems = 0, 0, 0
    try:
        import autonomy
        edge = (attention.now() - dt.timedelta(days=1)).isoformat(timespec="minutes")
        for wf in autonomy.load():
            st = wf.get("status")
            if st in ("running", "planned", "waiting_approval", "waiting_user"):
                act += 1
            elif st == "done" and (wf.get("updated") or wf.get("created") or "") >= edge:
                done += 1
            elif st == "review":
                problems += 1
    except Exception:  # noqa: BLE001
        core.log.exception("workspace background")
    pend = 0
    try:
        import approvals
        pend = len(approvals.pending())
    except Exception:  # noqa: BLE001
        pass
    return {"active": act, "done_24h": done, "problems": problems, "approvals": pend}


def home() -> dict:
    t = attention.now()
    st = attention.load_state()
    its = attention.items(state=st)
    hidden = [i for i in attention.items(state=st, include_hidden=True) if i.get("hidden")]
    sch = schedule(1)
    gl = goals()
    return {
        "now": t.isoformat(timespec="minutes"),
        "date_text": f"{WEEK[t.weekday()].capitalize()}, {t.day} {MONTHS[t.month - 1]}",
        "greeting": _greeting(t),
        "attention": [i for i in its if i["level"] != "background"][:12],
        "background_items": [i for i in its if i["level"] == "background"][:10],
        "hidden": hidden[:20],
        "counts": {lv: sum(1 for i in its if i["level"] == lv) for lv in attention.LEVELS},
        "schedule": sch,
        "deadlines": attention.deadlines(its),
        "tasks": _tasks(),
        "goals": gl,
        "recommends": attention.recommendations(its),
        "background": _background(),
        "homework": attention.homework_list()[:10],
        "notify": {**st["notify"], "quiet_now": attention.quiet_now(st["notify"])},
    }


def comms() -> dict:
    out = {"integrations": _integrations(), "awaiting": [], "drafts": [], "suggestions": []}
    try:
        import comms_sync
        out["awaiting"] = comms_sync.awaiting_reply(7)[:20]
        out["suggestions"] = comms_sync.suggestions("new")[:20]
    except Exception:  # noqa: BLE001
        core.log.exception("workspace comms")
    try:
        import approvals
        out["drafts"] = [{"n": a["n"], "title": a["title"], "kind": a["kind"], "expires": a.get("expires", "")}
                         for a in approvals.pending() if a.get("kind") in ("email.send", "message.send")]
    except Exception:  # noqa: BLE001
        pass
    return out


def settings() -> dict:
    st = attention.load_state()
    return {"notify": st["notify"], "quiet_now": attention.quiet_now(st["notify"]), "integrations": _integrations(),
            "ai": _ai(), "levels": [{"id": k, "title": v} for k, v in attention.LEVEL_TITLE.items()],
            "proactive_muted": bool(core.setting("proactive", "muted", False))}


# ---- маршруты ----------------------------------------------------------------------------------------------------------
def _json(data, status=200):
    import json

    from aiohttp import web
    return web.json_response(data, status=status, dumps=lambda o: json.dumps(o, ensure_ascii=False, default=str))


@core.api_route("GET", "/api/j4/home")
async def api_home(_r):
    return _json(await asyncio.to_thread(home))


@core.api_route("GET", "/api/j4/schedule")
async def api_schedule(r):
    try:
        days = max(1, min(14, int(r.query.get("days", 7))))
    except ValueError:
        days = 7
    return _json(await asyncio.to_thread(schedule, days))


@core.api_route("GET", "/api/j4/goals")
async def api_goals(_r):
    return _json(await asyncio.to_thread(goals))


@core.api_route("GET", "/api/j4/comms")
async def api_comms(_r):
    return _json(await asyncio.to_thread(comms))


@core.api_route("GET", "/api/j4/settings")
async def api_settings(_r):
    return _json(await asyncio.to_thread(settings))


async def _body(r) -> dict:
    try:
        b = await r.json()
    except Exception:  # noqa: BLE001
        return {}
    return b if isinstance(b, dict) else {}


@core.api_route("POST", "/api/j4/attention")
async def api_attention(r):
    b = await _body(r)
    action = str(b.get("action", ""))
    if action not in ("dismiss", "snooze", "restore", "priority"):
        return _json({"ok": False, "message": "неизвестное действие"}, 400)
    try:
        minutes = int(b.get("minutes") or 0)
    except (TypeError, ValueError):
        minutes = 0
    ok, msg = await asyncio.to_thread(attention.act, str(b.get("key", "")), action, minutes, str(b.get("level", "")))
    core.emit({"type": "j4"})
    return _json({"ok": ok, "message": msg}, 200 if ok else 400)


@core.api_route("POST", "/api/j4/notify")
async def api_notify(r):
    b = await _body(r)
    try:
        n = await asyncio.to_thread(attention.save_notify, b)
    except (TypeError, ValueError):
        return _json({"ok": False, "message": "неверные значения"}, 400)
    core.emit({"type": "j4"})
    return _json({"ok": True, "notify": n})


@core.api_route("POST", "/api/j4/homework")
async def api_homework(r):
    b = await _body(r)
    hid = str(b.get("hid", ""))
    if not hid.isalnum():
        return _json({"ok": False, "message": "нет такой работы"}, 400)
    ok = await asyncio.to_thread(attention.mark_homework_submitted, hid, bool(b.get("submitted", True)))
    core.emit({"type": "j4"})
    return _json({"ok": ok, "message": "Отмечено: вы сдали сами." if ok else "Не нашёл работу."}, 200 if ok else 404)


# ---- ИИ: провайдеры, роли, расходы, лимиты (окно «ИИ») ----------------------------------------------------------------
# Ключи сюда не попадают: только «есть ключ», результат живой проверки и цифры из журнала оркестратора.
AI_TITLE = {"anthropic": "Claude", "openai": "GPT", "gemini": "Gemini", "deepseek": "DeepSeek", "groq": "Groq",
            "xai": "Grok", "local": "Локальная модель"}
ROLE_TITLE = {"architect": "Архитектура и планы", "reviewer": "Проверка логики", "research": "Исследования",
              "engineer": "Код", "debugger": "Отладка", "academic": "Учёба", "business": "Бизнес", "security": "Безопасность",
              "verifier": "Независимая проверка", "pm": "Проекты и сроки"}
AI_TESTED: dict = {}                         # provider -> {"ok", "message", "at"}: последняя живая проверка


def ai_overview() -> dict:
    import orchestrator as orch
    spend = orch.spend(30)
    provs = []
    for st in orch.status():
        n = st["provider"]
        t = AI_TESTED.get(n)
        provs.append({"id": n, "title": AI_TITLE.get(n, n), "model": st["model"], "key": st["key"], "disabled": st["disabled"],
                      "broken": st["broken"], "unusable": st.get("unusable", ""), "where": st["where"], "spend": spend.get(n, {"calls": 0, "tokens": 0, "dollars": 0, "ok": 0}),
                      "tested": t})
    prefs = core.setting("orchestrator", "roles", {}) or {}
    roles = [{"id": r, "title": ROLE_TITLE.get(r, r), "who": list(v["who"]), "now": orch.pick(r), "pref": prefs.get(r, "")}
             for r, v in orch.ROLES.items()]
    b = orch.Budget.from_settings()
    return {"providers": provs, "roles": roles,
            "budget": {"max_dollars": b.dollars, "max_seconds": b.seconds, "max_tokens": b.tokens, "critique_rounds": b.rounds},
            "total_30d": round(sum(v["dollars"] for v in spend.values()), 4)}


def ai_test(name: str) -> tuple[bool, str]:
    """Живая проверка: один короткий запрос к провайдеру (стоит доли цента). «Ключ есть» ≠ «работает»."""
    import orchestrator as orch
    import cloud
    try:
        if name in ("groq", "gemini") or name in cloud.EXTRA:
            cloud.test(name)
        else:
            orch.provider(name).complete("Ответь одним словом.", [{"role": "user", "content": "ok"}], max_tokens=5)
        res = (True, "работает")
    except Exception as e:  # noqa: BLE001
        text = str(e)
        if "402" in text or "balance" in text.lower():
            res = (False, "ключ принят, но на счёте нет денег")
        elif "401" in text or "403" in text or "invalid" in text.lower():
            res = (False, "ключ не принят")
        elif "429" in text:
            res = (False, "лимит запросов, попробуйте позже")
        else:
            res = (False, text[:120] or e.__class__.__name__)
    import time as _t
    AI_TESTED[name] = {"ok": res[0], "message": res[1], "at": _t.time()}
    if res[0]:
        orch.UNUSABLE.pop(name, None)            # удачная проверка снимает паузу сразу
    elif res[1] in ("ключ принят, но на счёте нет денег", "ключ не принят"):
        orch.mark_unusable(name, res[1])         # консилиум не будет звать его впустую
    return res


@core.api_route("GET", "/api/j4/ai")
async def api_ai(_r):
    return _json(await asyncio.to_thread(ai_overview))


@core.api_route("POST", "/api/j4/ai")
async def api_ai_post(r):
    import orchestrator as orch
    b = await _body(r)
    action, name = str(b.get("action", "")), str(b.get("provider", ""))
    if action in ("test", "toggle") and name not in orch.SPEC:
        return _json({"ok": False, "message": "нет такого провайдера"}, 400)
    if action == "test":
        ok, msg = await asyncio.to_thread(ai_test, name)
        return _json({"ok": ok, "message": f"{AI_TITLE.get(name, name)}: {msg}"})
    if action == "toggle":
        off = set(orch.disabled())
        (off.discard if b.get("on") else off.add)(name)
        core.save_setting("orchestrator", "disabled", sorted(off))
        return _json({"ok": True, "message": f"{AI_TITLE.get(name, name)}: {'включён' if b.get('on') else 'выключен'}"})
    if action == "role":
        role, prov = str(b.get("role", "")), str(b.get("provider", ""))
        if role not in orch.ROLES or (prov and prov not in orch.ROLES[role]["who"]):
            return _json({"ok": False, "message": "нет такой роли или модели"}, 400)
        roles = dict(core.setting("orchestrator", "roles", {}) or {})
        if prov:
            roles[role] = prov
        else:
            roles.pop(role, None)
        core.save_setting("orchestrator", "roles", roles)
        return _json({"ok": True, "message": f"{ROLE_TITLE.get(role, role)}: {AI_TITLE.get(prov, 'автоматически') if prov else 'автоматически'}"})
    if action == "budget":
        try:
            vals = {"max_dollars": max(0.01, min(20.0, float(b["max_dollars"]))),
                    "max_seconds": max(10, min(900, int(b["max_seconds"]))),
                    "critique_rounds": max(0, min(2, int(b["critique_rounds"])))}
        except (KeyError, TypeError, ValueError):
            return _json({"ok": False, "message": "неверные значения"}, 400)
        for k, v in vals.items():
            core.save_setting("orchestrator", k, v)
        return _json({"ok": True, "message": "Лимиты сохранены"})
    return _json({"ok": False, "message": "неизвестное действие"}, 400)
