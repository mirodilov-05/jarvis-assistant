"""Jarvis 3.0 в окне: раздел «Центр» — одобрения, процессы, важное, домашка, журнал.

Адреса (POST — только из окна Джарвиса: сервер требует заголовок X-Jarvis):
- GET  /api/j3/center — всё для раздела одним запросом;
- POST /api/j3/approval {n, action: show|approve|reject} — одобрить может только владелец из окна;
  одобрение выполняется, только если превью было открыто (show) — как и голосом;
- POST /api/j3/workflow {id, action: pause|resume|run|stop};
- POST /api/j3/homework {source} — сделать (в фоне); {hid, action: "submit"} — запрос на сдачу;
- POST /api/j3/report {kind: daily|weekly|scan}.
"""
import asyncio
import threading

import approvals
import autonomy as au
import core
import homework
import proactive


def _wf_view(wf: dict) -> dict:
    o = au.observe(wf)
    return {**o, "title": wf["title"], "status": wf["status"], "auto": wf.get("auto", False),
            "steps": [{"text": s["text"], "status": s["status"], "result": s.get("result", ""), "tool": s.get("tool", "")}
                      for s in wf["steps"]],
            "created": wf.get("created", ""), "budget_usd": wf.get("budget_usd"), "spent_usd": wf.get("spent_usd", 0),
            "start_at": wf.get("start_at", ""), "repeat_h": wf.get("repeat_h", 0)}


def _homework_list(limit: int = 20) -> list[dict]:
    out = []
    root = homework._root()
    for meta in sorted(root.glob("*/meta.json"), key=lambda p: p.stat().st_mtime, reverse=True)[:limit]:
        rec = homework.get(meta.parent.name)
        if rec:
            out.append({k: rec.get(k) for k in ("id", "title", "kind", "files", "ok", "due", "text")})
    return out


def center() -> dict:
    approvals.expire_old()
    pend = [{"n": a["n"], "id": a["id"], "kind": a["kind"], "kind_title": approvals.APPROVAL.get(a["kind"], a["kind"]),
             "title": a["title"], "preview": a["preview"], "expires": a["expires"], "shown": a.get("shown", False),
             "created": a.get("created", "")} for a in approvals.pending()]
    recent = [{"n": a["n"], "title": a["title"], "status": a["status"], "result": a.get("result", "")}
              for a in sorted(approvals.load(), key=lambda a: -a["n"]) if a["status"] != "pending"][:10]
    wfs = sorted(au.load(), key=lambda w: w.get("created", ""), reverse=True)[:30]
    try:
        events = [e.__dict__ for e in proactive.collect()[:20]]
    except Exception:  # noqa: BLE001
        core.log.exception("center events")
        events = []
    waiting = len(pend) + sum(1 for w in wfs if w["status"] in ("waiting_approval", "waiting_user", "review"))
    return {"approvals": pend, "recent": recent, "workflows": [_wf_view(w) for w in wfs], "events": events,
            "homework": _homework_list(), "audit": approvals.audit_tail(30)[::-1], "waiting": waiting,
            "loud": sum(1 for e in events if e["importance"] >= proactive.LOUD),
            "muted": bool(core.setting("proactive", "muted", False))}


def _machine() -> bool:
    import sys
    ga = sys.modules.get("gemini_agent")
    return bool(ga and getattr(ga, "INSIDE", {}).get("on"))


def approval_action(n, action: str) -> tuple[bool, str]:
    if action == "show":
        text = approvals.show(n)
        return (text is not None), text or "Такого одобрения нет."
    if _machine():
        approvals.audit("self_approval_refused", ref=str(n), via="окно")
        return False, "Одобрять может только владелец."
    if action == "approve":
        approvals.show(n)                     # окно показывает всё превью рядом с кнопкой — считаем показанным
        return approvals.approve(n, by="владелец (окно)")
    if action == "reject":
        return approvals.reject(n, by="владелец (окно)")
    return False, "Неизвестное действие."


def workflow_action(wid: str, action: str) -> tuple[bool, str]:
    wf = next((w for w in au.load() if w["id"] == wid), None)
    if not wf:
        return False, "Такого процесса нет."
    if action == "pause":
        au.pause(wf)
        return True, f"Процесс «{wf['title']}» на паузе."
    if action == "resume":
        au.resume(wf)
        return True, f"Процесс «{wf['title']}» продолжен."
    if action == "stop":
        au.stop(wf)
        return True, f"Процесс «{wf['title']}» остановлен."
    if action == "run":
        au.resume(wf)
        wf = next(w for w in au.load() if w["id"] == wid)
        return True, au.tick(wf)
    return False, "Неизвестное действие."


def _bg(fn, *a) -> None:
    def go():
        try:
            text = fn(*a)
            core.emit({"type": "j3", "text": str(text)[:300]})
        except Exception:  # noqa: BLE001
            core.log.exception("center background")
    threading.Thread(target=go, daemon=True, name="center-bg").start()


def _hw(source: str) -> str:
    return homework.do(source)["text"]


@core.api_route("GET", "/api/j3/center")
async def api_center(_r):
    from aiohttp import web
    return web.json_response(await asyncio.to_thread(center))


@core.api_route("POST", "/api/j3/approval")
async def api_approval(r):
    from aiohttp import web
    b = await r.json()
    ok, text = await asyncio.to_thread(approval_action, b.get("n"), str(b.get("action", "")))
    core.emit({"type": "j3"})
    return web.json_response({"ok": ok, "text": text}, status=200 if ok or b.get("action") != "show" else 404)


@core.api_route("POST", "/api/j3/workflow")
async def api_workflow(r):
    from aiohttp import web
    b = await r.json()
    ok, text = await asyncio.to_thread(workflow_action, str(b.get("id", "")), str(b.get("action", "")))
    core.emit({"type": "j3"})
    return web.json_response({"ok": ok, "text": text})


@core.api_route("POST", "/api/j3/homework")
async def api_homework(r):
    from aiohttp import web
    b = await r.json()
    if b.get("hid"):
        a = await asyncio.to_thread(homework.request_submit, str(b["hid"]))
        core.emit({"type": "j3"})
        return web.json_response({"ok": bool(a), "text": f"Запрос на сдачу №{a['n']} — посмотрите в «Одобрениях»." if a
                                  else "Такой домашки нет."})
    src = str(b.get("source", "")).strip()
    if len(src) < 3:
        return web.json_response({"ok": False, "text": "Напишите задание или путь к файлу."}, status=400)
    _bg(_hw, src)
    return web.json_response({"ok": True, "text": "Делаю домашку в фоне — появится в списке, когда будет готово. Сдавать не буду."})


@core.api_route("POST", "/api/j3/report")
async def api_report(r):
    from aiohttp import web
    b = await r.json()
    kind = b.get("kind")
    fn = {"daily": proactive.daily, "weekly": proactive.weekly, "scan": lambda: proactive.say_now()}.get(kind)
    if not fn:
        return web.json_response({"ok": False, "text": "Неизвестный отчёт."}, status=400)
    return web.json_response({"ok": True, "text": await asyncio.to_thread(fn)})


@core.api_route("POST", "/api/j3/mute")
async def api_mute(r):
    from aiohttp import web
    b = await r.json()
    core.save_setting("proactive", "muted", bool(b.get("muted")))
    return web.json_response({"ok": True})


@core.api_route("POST", "/api/j3/attach")
async def api_attach(r):
    from aiohttp import web

    import mail_assistant
    b = await r.json()
    ok, text = await asyncio.to_thread(mail_assistant.attach, b.get("n"), str(b.get("path", "")))
    core.emit({"type": "j3"})
    return web.json_response({"ok": ok, "text": text})
