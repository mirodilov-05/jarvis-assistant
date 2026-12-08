"""Nova in the app: journal, metrics and dry run over HTTP; «статистика джарвиса» by voice.

GET  /api/nova/status            — tools of the new core and the metrics
GET  /api/nova/events?limit=100  — the event journal, newest first (reading changes nothing)
GET  /api/nova/turn?id=…         — one command: plan, steps, verdicts
POST /api/nova/dryrun {text}     — what Nova WOULD do, nothing is executed (header X-Jarvis: 1)
"""
import time

import core
from core import Ctx, skill


def _metrics(days: float = 7.0) -> dict:
    from nova import journal
    return journal.get().metrics(since=time.time() - days * 86400)


@core.api_route("GET", "/api/nova/status")
async def api_status(r):
    from aiohttp import web
    from nova.pipeline import TOOLS
    days = float(r.query.get("days", "7") or 7)
    return web.json_response({
        "enabled": (core.CONFIG.get("nova", {}) or {}).get("enabled", True),
        "tools": [{"name": t.name, "title": t.title, "risk": t.risk.value} for t in TOOLS.values()],
        "metrics": _metrics(days),
    })


@core.api_route("GET", "/api/nova/events")
async def api_events(r):
    from aiohttp import web
    from nova import journal
    try:
        limit = max(1, min(500, int(r.query.get("limit", "100"))))
    except ValueError:
        raise web.HTTPBadRequest(text="limit — число")
    return web.json_response({"events": journal.get().recent(limit, r.query.get("kind", ""))})


@core.api_route("GET", "/api/nova/turn")
async def api_turn(r):
    from aiohttp import web
    from nova import journal
    tid = r.query.get("id", "")
    if not tid:
        raise web.HTTPBadRequest(text="нужен id")
    return web.json_response({"turn": tid, "events": journal.get().turn(tid)})


@core.api_route("POST", "/api/nova/dryrun")
async def api_dryrun(r):
    from aiohttp import web
    from nova import pipeline
    try:
        b = await r.json()
    except Exception:  # noqa: BLE001 — не JSON или не UTF-8: ошибка клиента, а не сервера
        return web.json_response({"error": "нужен JSON в UTF-8: {\"text\": \"…\"}"}, status=400)
    text = str(b.get("text", "")).strip() if isinstance(b, dict) else ""
    if not text:
        raise web.HTTPBadRequest(text="нужен text")
    old = core.first_skill(text, "ru")
    # как в живом маршруте: Nova получает фразу, только если очередь дошла бы до навыка, который она заменяет
    rep = pipeline.handle(text, "ru", "сухой прогон", dry=True) if old in core.NOVA_REPLACES | {""} else None
    if rep is None:
        return web.json_response({"nova": False, "old_skill": old,
                                  "text": f"Не команда ядра Nova: первым её пробует навык {old}." if old
                                  else "Не команда ядра Nova: ответит ИИ."})
    return web.json_response({"nova": True, "text": rep.text, "tools": rep.tools, "rule": rep.rule})


@skill("jarvis.stats", title={"ru": "Статистика Джарвиса: сколько команд, сколько действий проверено, скорость ответа"},
       patterns={"ru": [r"^(?:джарвис )?(?:статистика|метрики) (?:джарвиса|ядра|команд)$", r"^(?:джарвис )?как ты работаешь$"]},
       examples={"ru": ["Статистика Джарвиса"]}, priority=20)
def stats(ctx: Ctx) -> str:
    m = _metrics()
    if not m["turns"]:
        return "За неделю команд в журнале ещё нет."
    nv = m["nova"]
    lat = m["latency"]
    checked = f" Новое ядро выполнило {nv['turns']}: проверено {nv['verified']}, не вышло {nv['failed']}." if nv["turns"] else ""
    return (f"За неделю {m['turns']} {core.plural_ru(m['turns'], 'команда', 'команды', 'команд')}.{checked} "
            f"Обычно отвечаю за {str(lat['p50']).replace('.', ',')} с, медленные — до {str(lat['p95']).replace('.', ',')} с.")


@core.on_start
def _go_live() -> None:
    """Только в работающем Джарвисе: новое ядро трогает настоящую Windows (тесты включают его с FakePorts)."""
    core.NOVA_LIVE = True
    core.log.info("Nova core is live")
