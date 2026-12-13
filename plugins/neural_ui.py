"""API для Neural Interface 2.0 (web/v4/ext.js): настройки вида, граф компонентов, журнал команд, процессы, система.

GET  /api/j5/ui         — сохранённые настройки интерфейса (дизайн, палитра, виджеты, режим)
POST /api/j5/ui         — сохранить (только известные поля, размеры ограничены; ключей и секретов здесь нет и быть не может)
GET  /api/j5/graph      — карта настоящих компонентов (exec_trace.graph)
GET  /api/j5/traces     — журнал команд (?limit=, ?q=), /api/j5/trace?id=…
GET  /api/j5/processes  — процессы autonomy с прогрессом
GET  /api/j5/system     — процессор, память, диск, батарея (psutil, если установлен; иначе честное «нет данных»)
"""
import json
import shutil

import core

ALLOWED = {"design": str, "palette": str, "back": str, "alpha": (int, float), "blur": (int, float), "radius": (int, float),
           "font": (int, float), "density": str, "anim": str, "mode": str, "preset": str, "order": list, "hidden": list,
           "wide": list, "wopt": dict, "sphere": dict, "custom": dict}


def _path():
    return core.DATA / "ui_prefs.json"


def load_prefs() -> dict:
    try:
        d = json.loads(_path().read_text(encoding="utf-8"))
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def clean(body: dict) -> dict:
    out = {}
    for k, typ in ALLOWED.items():
        v = body.get(k)
        if v is None or not isinstance(v, typ) or isinstance(v, bool):
            continue
        if isinstance(v, str):
            v = v[:40]
        elif isinstance(v, list):
            v = [str(x)[:40] for x in v[:40]]
        elif isinstance(v, dict):
            v = {str(a)[:40]: (b if isinstance(b, (int, float, bool)) else str(b)[:40]) for a, b in list(v.items())[:30]}
        out[k] = v
    return out


def save_prefs(body: dict) -> dict:
    d = clean(body)
    tmp = _path().with_suffix(".tmp")
    tmp.write_text(json.dumps(d, ensure_ascii=False, indent=1), encoding="utf-8")
    tmp.replace(_path())
    return d


def processes() -> list[dict]:
    import autonomy as au
    names = {"ready": "готов", "running": "идёт", "waiting_approval": "ждёт «да»", "waiting_user": "ждёт вас", "blocked": "ждёт",
             "paused": "пауза", "review": "нужен пересмотр", "done": "готово", "stopped": "остановлен"}
    out = []
    for w in reversed(au.load()):
        steps = w.get("steps", [])
        done = sum(1 for s in steps if s.get("status") in ("done", "skipped"))
        nxt = next((s["text"] for s in steps if s.get("status") not in ("done", "skipped")), "")
        out.append({"id": w["id"], "title": w["title"], "state": au.state(w), "state_t": names.get(w["status"], w["status"]),
                    "done": done, "total": len(steps), "pct": round(done * 100 / len(steps)) if steps else 0, "next": nxt[:120]})
    order = {"FAILED": 0, "WAITING_FOR_APPROVAL": 1, "BLOCKED": 2, "RUNNING": 3, "READY": 4, "COMPLETED": 9, "CANCELLED": 9}
    out.sort(key=lambda x: order.get(x["state"], 5))
    return out[:8]


def system() -> dict:
    try:
        import psutil
    except ImportError:
        du = shutil.disk_usage("C:\\")
        return {"cpu": None, "ram": None, "disk": round(du.used * 100 / du.total), "battery": None,
                "note": "Процессор и память: нет данных (нужен пакет psutil)."}
    bat = psutil.sensors_battery() if hasattr(psutil, "sensors_battery") else None
    return {"cpu": round(psutil.cpu_percent(interval=0.3)), "ram": round(psutil.virtual_memory().percent),
            "disk": round(psutil.disk_usage("C:\\").percent), "battery": round(bat.percent) if bat else None,
            "charging": bool(bat.power_plugged) if bat else None, "note": ""}


def _json(data, status=200):
    from aiohttp import web
    return web.json_response(data, status=status, dumps=lambda o: json.dumps(o, ensure_ascii=False))


@core.api_route("GET", "/api/j5/ui")
async def api_ui_get(_r):
    return _json({"prefs": load_prefs()})


@core.api_route("POST", "/api/j5/ui")
async def api_ui_post(r):
    if r.headers.get("X-Jarvis") != "1":           # только кнопки самого окна, не чужая веб-страница
        return _json({"ok": False, "message": "forbidden"}, 403)
    try:
        body = await r.json()
    except ValueError:
        return _json({"ok": False, "message": "нужен JSON"}, 400)
    if not isinstance(body, dict):
        return _json({"ok": False, "message": "нужен объект"}, 400)
    return _json({"ok": True, "prefs": save_prefs(body)})


@core.api_route("GET", "/api/j5/graph")
async def api_graph(_r):
    import asyncio
    import exec_trace
    return _json(await asyncio.to_thread(exec_trace.graph))


@core.api_route("GET", "/api/j5/traces")
async def api_traces(r):
    import exec_trace
    try:
        limit = max(1, min(300, int(r.query.get("limit", "50"))))
    except ValueError:
        limit = 50
    return _json({"items": exec_trace.traces(limit, r.query.get("q", "")[:80])})


@core.api_route("GET", "/api/j5/trace")
async def api_trace(r):
    import exec_trace
    t = exec_trace.get(r.query.get("id", ""))
    return _json(t or {"message": "нет такой команды"}, 200 if t else 404)


@core.api_route("GET", "/api/j5/processes")
async def api_processes(_r):
    return _json({"items": processes()})


@core.api_route("GET", "/api/j5/system")
async def api_system(_r):
    import asyncio
    return _json(await asyncio.to_thread(system))
