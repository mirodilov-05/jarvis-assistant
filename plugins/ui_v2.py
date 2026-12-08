"""Данные для нового окна «Джарвис 2.0» (web/v2): одним запросом всё, что показывают главный экран и панели.

Ничего не меняет в работе Джарвиса: только читает историю, архив ошибок, уроки и список навыков.
"""
from __future__ import annotations

import datetime as dt
import json
import sys
from collections import Counter

import core

# Группы навыков для панели «Фоновые службы»: первая часть имени навыка → группа
GROUPS: dict[str, tuple[str, ...]] = {
    "Компьютер и программы": ("apps", "app", "pc", "system", "desktop", "folders", "cursor", "browser", "clip", "shots",
                              "look", "vision", "office", "recorder", "rec", "ui", "shield", "activity"),
    "Автоматизация и быстрые команды": ("multi", "macros", "batch2", "batch3", "creator", "everyday", "basics", "more",
                                        "pro", "v3", "show", "assist"),
    "Голос и общение": ("voice", "voice_id", "greeting", "briefing", "personality", "clap", "wellbeing", "sleep", "pet",
                        "neural", "brain", "llm", "cloud", "prime", "jarvis", "health", "corrections", "alias", "teach",
                        "langs"),
    "Дела, планы, заметки": ("tasks", "goals", "reminders", "dayplan", "daily", "calendar", "notes", "inbox"),
    "Учёба": ("study", "classroom", "learning", "lesson"),
    "Медиа": ("music", "video", "yt", "youtube", "tv"),
    "Связь": ("telegram", "tg", "whatsapp", "messaging", "email", "autoreply", "link"),
    "Режимы и настройки": ("modes", "setup", "packs"),
    "Игры": ("game", "games"),
    "Память и архив": ("memory", "docs", "archive"),
    "Погода": ("weather",),
}
_OF = {p: g for g, ps in GROUPS.items() for p in ps}
OTHER = "Автоматизация и быстрые команды"
WEEK = ["Пн", "Вт", "Ср", "Чт", "Пт", "Сб", "Вс"]


def group_of(skill: str) -> str:
    return _OF.get((skill or "").split(".")[0], OTHER)


def _title(name: str) -> str:
    """Человеческое название навыка; служебное имя (nova.timer.set, app.open) наружу не показываем."""
    name = name or ""
    if name.startswith("nova."):
        try:
            from nova import tools as _nt  # инструменты нового ядра регистрируются в nova.tools.TOOLS
            from nova import toolset  # noqa: F401 — регистрирует инструменты
            titles = [(_nt.TOOLS[t].title if t in _nt.TOOLS else "") for t in name[5:].split(",")]
            if all(titles):
                return ", ".join(titles)
        except Exception:
            pass
    s = next((x for x in core.SKILLS if x.name == name), None)
    if s:
        t = (s.title.get("ru") if isinstance(s.title, dict) else s.title)
        if t:
            return t
    if name == "engine.chat" or name.startswith(("llm.", "brain.")):
        return "разговор с ИИ"
    return "команда" if "." in name else (name or "команда")


def who(rec: dict) -> str:
    """Кто обработал фразу: «jarvis» — свой навык или правило, «gemini» — ИИ понял и передал навыку, «brain» — ответил ИИ."""
    if rec.get("ai"):
        return "gemini"
    skill = rec.get("skill") or ""
    if rec.get("engine") in ("brain", "llm", "chat") or skill == "engine.chat" or skill.startswith(("llm.", "brain.")):
        return "brain"
    return "jarvis"


def services(hist: list[dict]) -> list[dict]:
    counts = Counter(group_of(s.name) for s in core.SKILLS)
    last: dict[str, dict] = {}
    for h in hist:
        if h.get("skill"):
            last[group_of(h["skill"])] = {"time": h.get("time", ""), "said": h.get("user", "")[:80]}
    out = []
    for g in GROUPS:
        ex = [e for s in core.SKILLS if group_of(s.name) == g
              for e in ((s.examples or {}).get("ru", []) if isinstance(s.examples, dict) else [])[:1]][:4]
        out.append({"name": g, "count": counts.get(g, 0), "last": last.get(g), "examples": ex})
    return out


def stats(hist: list[dict]) -> dict:
    today = dt.date.today()
    days = [today - dt.timedelta(days=i) for i in range(6, -1, -1)]
    by_day = Counter(h.get("time", "")[:10] for h in hist)
    week = [{"day": WEEK[d.weekday()], "date": d.isoformat(), "n": by_day.get(d.isoformat(), 0), "today": d == today} for d in days]
    voice = [h for h in hist if h.get("source") == "голос"]
    errs = _errors(500)
    failed_today = sum(1 for e in errs if e.get("time", "")[:10] == today.isoformat())
    n_today = by_day.get(today.isoformat(), 0)
    split = Counter(who(h) for h in hist[-300:])
    top = Counter(h["skill"] for h in hist[-500:] if h.get("skill") and not h["skill"].startswith("interpreter."))
    streak = 0
    d = today
    while by_day.get(d.isoformat()):
        streak += 1
        d -= dt.timedelta(days=1)
    secs = [h["secs"] for h in hist[-200:] if isinstance(h.get("secs"), (int, float))]
    said = Counter((h.get("user") or "").strip().lower().rstrip(".!?") for h in hist[-600:]
                   if h.get("skill") and 2 <= len((h.get("user") or "").split()) <= 6 and not (h.get("reply") or "").startswith("Не "))
    return {"today": n_today, "failed_today": failed_today,
            "ok_pct": round(100 * (n_today - failed_today) / n_today) if n_today else None,
            "week": week, "streak": streak, "voice_share": round(100 * len(voice) / len(hist)) if hist else 0,
            "who": {"jarvis": split.get("jarvis", 0), "gemini": split.get("gemini", 0), "brain": split.get("brain", 0)},
            "top": [{"skill": k, "title": _title(k), "n": n} for k, n in top.most_common(5)],
            "avg_secs": round(sum(secs) / len(secs), 2) if secs else None,
            "frequent": [t for t, n in said.most_common(6) if t and n >= 2][:5]}


def _errors(limit: int = 100) -> list[dict]:
    try:
        import interpreter
        return interpreter.read(limit)
    except Exception:  # noqa: BLE001
        return []


def lessons() -> list[dict]:
    st = sys.modules.get("study")
    if st is None:
        try:
            import study as st  # noqa: PLC0415
        except Exception:  # noqa: BLE001
            return []
    try:
        act = (st.active() or {}).get("folder", "")
        return [{"title": x.get("title", x.get("folder", "")), "folder": x.get("folder", ""), "cards": x.get("cards", 0),
                 "due": x.get("due", 0), "created": str(x.get("created", ""))[:10], "active": x.get("folder") == act}
                for x in st.all_lessons()]
    except Exception:  # noqa: BLE001
        core.log.exception("v2 lessons")
        return []


def last_phrase(hist: list[dict]) -> dict:
    h = next((x for x in reversed(hist) if x.get("user") and x.get("source") in ("голос", "текст", "окно", "telegram")), None)
    if not h:
        return {}
    return {"said": h["user"], "reply": h.get("reply", ""), "time": h.get("time", ""), "who": who(h), "ai": h.get("ai"),
            "skill": _title(h["skill"]) if h.get("skill") else "", "source": h.get("source", "")}


def features() -> dict:
    """Переключатели действующего режима (они живут в режимах: «Обычный», «Игра»…)."""
    pid = core.active_profile_id()
    title = (core.profiles()["profiles"].get(pid) or {}).get("title", pid)
    return {"profile": pid, "profile_title": title,
            "items": [{"key": k, "title": v[0], "hint": v[1], "on": core.feature(k)} for k, v in core.FEATURES.items()]}


def _home() -> dict:
    hist = core.read_history(3000)
    return {"stats": stats(hist), "services": services(hist), "skills_total": len(core.SKILLS),
            "errors": list(reversed(_errors(100))), "lessons": lessons(), "last": last_phrase(hist), "features": features()}


@core.api_route("GET", "/api/v2/home")
async def api_home(_r):
    import asyncio

    from aiohttp import web
    return web.json_response(await asyncio.to_thread(_home))


@core.api_route("POST", "/api/v2/errors/delete")
async def api_errors_delete(r):
    """Убрать строки из архива ошибок (по времени записи). Таблица Архив_ошибок.md перепишется."""
    from aiohttp import web
    body = await r.json()
    times = set(body.get("times") or [])
    import interpreter
    path, _ = interpreter._files()
    if path.exists() and times:
        with core.file_lock:
            keep = []
            for line in path.read_text(encoding="utf-8").splitlines():
                try:
                    if json.loads(line).get("time") in times:
                        continue
                except ValueError:
                    pass
                keep.append(line)
            path.write_text("\n".join(keep) + ("\n" if keep else ""), encoding="utf-8")
        try:
            interpreter.write_markdown()
        except Exception:  # noqa: BLE001
            core.log.exception("archive markdown")
    return web.json_response({"ok": True, "left": len(interpreter.read(1000))})
