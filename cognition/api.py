"""HTTP-интерфейс движка: состояние, трасса для 3D-сферы, задачи, «Стоп», карточки подтверждения, сухой прогон плана.

Обработчики не зависят от core: им отдают функцию `engine()` — так их можно проверять с поддельным движком.
Меняющие запросы (POST) на живом сервере защищены заголовком X-Jarvis (см. assistant._guarded).
"""

from __future__ import annotations

import asyncio
from typing import Any, Callable

from aiohttp import web

from .schemas import ActiveContext


def _json(data: Any, status: int = 200) -> web.Response:
    import json
    return web.json_response(data, status=status, dumps=lambda o: json.dumps(o, ensure_ascii=False))


async def _body(r: web.Request) -> dict:
    try:
        data = await r.json()
    except (ValueError, UnicodeDecodeError):
        raise web.HTTPBadRequest(text='{"error": "нужен JSON в UTF-8"}', content_type="application/json")
    if not isinstance(data, dict):
        raise web.HTTPBadRequest(text='{"error": "ожидался объект JSON"}', content_type="application/json")
    return data


def _default_journal():
    from .action_verifier import get_journal
    return get_journal()


def build_routes(engine: Callable[[], Any], enabled: Callable[[], bool] = lambda: True,
                 journal: Callable[[], Any] = _default_journal) -> list[tuple[str, str, Callable]]:
    async def state(_r: web.Request):
        eng = engine()
        tasks = [t.model_dump(mode="json") for t in eng.queue.snapshot()[:30]]
        return _json({
            "enabled": bool(enabled()), "access_level": eng.policy.access.value, "threshold": eng.threshold,
            "tools": len(eng.registry.names()), "tasks": tasks,
            "approvals": [a.model_dump(mode="json") for a in eng.queue.pending_approvals()],
            "gateway": eng.gateway.snapshot(), "pending_question": eng.has_pending(),
        })

    async def tools(_r: web.Request):
        return _json({"tools": sorted(engine().registry.names())})

    async def trace(r: web.Request):
        eng = engine()
        tid = r.query.get("id", "")
        try:
            limit = max(1, min(int(r.query.get("limit", "60")), 300))
        except ValueError:
            return _json({"error": "limit должен быть числом"}, 400)
        events = eng.trace.for_trace(tid) if tid else list(eng.trace.events)[-limit:]
        return _json({"events": [e.model_dump(mode="json") for e in events][-limit:]})

    async def stop(r: web.Request):
        body = await _body(r) if r.can_read_body else {}
        n = await asyncio.to_thread(engine().stop, body.get("task_id") or None)
        return _json({"ok": True, "cancelled": n})

    async def approve(r: web.Request):
        body = await _body(r)
        aid = str(body.get("id", ""))
        if not aid:
            return _json({"error": "нужен id карточки"}, 400)
        ok = engine().approve(aid)
        return _json({"ok": ok}, 200 if ok else 404)

    async def deny(r: web.Request):
        body = await _body(r)
        aid = str(body.get("id", ""))
        if not aid:
            return _json({"error": "нужен id карточки"}, 400)
        ok = engine().deny(aid)
        return _json({"ok": ok}, 200 if ok else 404)

    async def plan(r: web.Request):
        body = await _body(r)
        text = str(body.get("text", "")).strip()
        if not text:
            return _json({"error": "нужен text"}, 400)
        if len(text) > 1000:
            return _json({"error": "слишком длинный запрос"}, 413)
        out = await asyncio.to_thread(engine().dry_run, text, ActiveContext(lang=str(body.get("lang", "ru"))))
        return _json(out)

    async def prefs(r: web.Request):
        eng = engine()
        if r.method == "POST":
            body = await _body(r)
            kind, text = str(body.get("kind", "")), str(body.get("text", "")).strip()
            if kind not in ("do", "dont") or not text:
                return _json({"error": "kind: do|dont и text обязательны"}, 400)
            eng.prefs.add(kind, text)
        return _json({"text": eng.prefs.as_text()})

    async def defects(r: web.Request):
        """Журнал косяков: каждое «полудело» с шагом, причиной и подсказкой.
        POST {id} — отметить исправленным; POST без id {root_cause_code, human_reason, action?, module?, step_id?, fix_hint?}
        — записать новый косяк (например, окно или облако заметили провал, который сам навык не видит)."""
        j = journal()
        if r.method == "POST":
            body = await _body(r)
            did = str(body.get("id", "")).strip()
            if did:
                ok = j.mark_fixed(did)
                return _json({"ok": ok}, 200 if ok else 404)
            code, why = str(body.get("root_cause_code", "")).strip(), str(body.get("human_reason", "")).strip()
            if not code or not why:
                return _json({"error": "нужен id (отметить исправленным) или root_cause_code и human_reason (новый косяк)"}, 400)
            from .schemas import DiagnosticFailure
            fields = {k: str(body.get(k, "")).strip()[:300] for k in ("action", "module", "step_id", "fix_hint", "trace_id")}
            try:
                d = j.add(DiagnosticFailure(root_cause_code=code[:60], human_reason=why[:300], **fields))
            except ValueError as e:                      # pydantic: неверные поля — ответ с причиной, а не 500
                return _json({"error": f"косяк не принят: {e}"[:300]}, 400)
            return _json({"ok": True, "defect": d.model_dump(mode="json")}, 201)
        try:
            limit = max(1, min(int(r.query.get("limit", "50")), 300))
        except ValueError:
            return _json({"error": "limit должен быть числом"}, 400)
        only_open = r.query.get("open") in ("1", "true")
        items = [d for d in j.recent(limit * 3 if only_open else limit) if not (only_open and d.fixed)][-limit:]
        return _json({"defects": [d.model_dump(mode="json") for d in items], "stats": j.stats()})

    return [("GET", "/api/engine/defects", defects), ("POST", "/api/engine/defects", defects),
            ("GET", "/api/engine/state", state), ("GET", "/api/engine/tools", tools), ("GET", "/api/engine/trace", trace),
            ("POST", "/api/engine/stop", stop), ("POST", "/api/engine/approve", approve), ("POST", "/api/engine/deny", deny),
            ("POST", "/api/engine/plan", plan), ("GET", "/api/engine/prefs", prefs), ("POST", "/api/engine/prefs", prefs)]
