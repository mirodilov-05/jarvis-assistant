"""API для Neural Interface 2.0 (web/v4/ext.js): настройки вида, граф компонентов, журнал команд, процессы, система.

GET  /api/j5/ui         — сохранённые настройки интерфейса (дизайн, палитра, виджеты, режим)
POST /api/j5/ui         — сохранить (только известные поля, размеры ограничены; ключей и секретов здесь нет и быть не может)
GET  /api/j5/graph      — карта настоящих компонентов (exec_trace.graph)
GET  /api/j5/traces     — журнал команд (?limit=, ?q=), /api/j5/trace?id=…
GET  /api/j5/processes  — процессы autonomy с прогрессом
GET  /api/j5/system     — процессор, память, диск, батарея (psutil, если установлен; иначе честное «нет данных»)
GET  /api/j5/packages   — установленные пакеты Python: версия, загружен ли в Джарвисе, какие плагины используют
POST /api/j5/package    — {name, action: test|update}: проверка импорта в отдельном процессе / обновление через pip.
                          Только пакеты из списка установленных; только кнопкой окна (заголовок X-Jarvis); пишется в аудит
GET  /api/j5/plugins    — плагины: навыков, включён ли; POST /api/j5/plugin {name, enabled} — действует после перезапуска
GET/POST /api/j5/background — своя картинка фона (PNG/JPEG/WebP, до 1 МБ — окно сжимает её само)
"""
import json
import re
import shutil
import subprocess
import sys

import core

ALLOWED = {"design": str, "palette": str, "back": str, "alpha": (int, float), "blur": (int, float), "radius": (int, float),
           "font": (int, float), "density": str, "anim": str, "mode": str, "preset": str, "order": list, "hidden": list,
           "wide": list, "wopt": dict, "sphere": dict, "custom": dict, "wspan": dict, "wh": dict, "graph": dict,
           "bgv": (int, float)}
BG_TYPES = {"image/png": "png", "image/jpeg": "jpg", "image/webp": "webp"}
BG_MAX = 1_000_000              # сервер окна принимает до 1 МБ: окно само сжимает картинку перед отправкой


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


def processes(n: int = 8, show_done: bool = True) -> list[dict]:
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
    if not show_done:
        out = [x for x in out if x["state"] not in ("COMPLETED", "CANCELLED")]
    return out[:max(1, min(20, n))]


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
async def api_processes(r):
    try:
        n = int(r.query.get("n", "8"))
    except ValueError:
        n = 8
    return _json({"items": processes(n, r.query.get("done", "show") != "hide")})


@core.api_route("GET", "/api/j5/system")
async def api_system(_r):
    import asyncio
    return _json(await asyncio.to_thread(system))


# ---------- пакеты Python ----------

def packages() -> list[dict]:
    from importlib import metadata
    import exec_trace
    tops = exec_trace._dists()
    by_dist: dict[str, list[str]] = {}
    for top, ds in tops.items():
        for d in ds:
            by_dist.setdefault(d.lower(), []).append(top)
    used: dict[str, set] = {}
    try:
        g = exec_trace.graph()
        for a, b in g["edges"]:
            if b.startswith("lib:") and a.startswith("plugin:"):
                used.setdefault(b[4:], set()).add(a[7:].replace("jarvis_plugin_", ""))
    except Exception:  # noqa: BLE001
        pass
    out, seen = [], set()
    for d in metadata.distributions():
        name = (d.metadata.get("Name") or "").strip()
        if not name or name.lower() in seen:
            continue
        seen.add(name.lower())
        mods = sorted(by_dist.get(name.lower(), []))
        users = sorted({u for m in mods for u in used.get(m, set())})
        out.append({"name": name, "version": d.version, "summary": (d.metadata.get("Summary") or "")[:160],
                    "modules": mods[:6], "loaded": any(m in sys.modules for m in mods), "used_by": users[:20],
                    "requires": len(d.requires or [])})
    out.sort(key=lambda x: (not x["used_by"], not x["loaded"], x["name"].lower()))
    return out


def package_action(name: str, action: str) -> dict:
    from importlib import metadata
    import approvals
    known = {(d.metadata.get("Name") or "").lower(): d for d in metadata.distributions()}
    d = known.get((name or "").lower())
    if d is None or not re.fullmatch(r"[A-Za-z0-9._-]{1,80}", name or ""):
        return {"ok": False, "message": "Такого установленного пакета нет."}
    if action == "test":
        import exec_trace
        mods = [m for m, ds in exec_trace._dists().items() if name.lower() in (x.lower() for x in ds)][:3]
        if not mods:
            return {"ok": False, "message": "У пакета нет модулей для импорта (это инструмент или данные)."}
        r = subprocess.run([sys.executable, "-c", "import " + ", ".join(mods)], capture_output=True, text=True, timeout=60,
                           creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        ok = r.returncode == 0
        return {"ok": ok, "message": f"Импорт {', '.join(mods)}: " + ("работает." if ok else (r.stderr.strip().splitlines() or ["ошибка"])[-1][:300])}
    if action == "update":
        before = d.version
        approvals.audit("package_update_requested", name=name, version=before, by="окно")
        r = subprocess.run([sys.executable, "-m", "pip", "install", "--upgrade", "--disable-pip-version-check", name],
                           capture_output=True, text=True, timeout=600, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        try:
            after = metadata.version(name)
        except metadata.PackageNotFoundError:
            after = "?"
        approvals.audit("package_update_done", name=name, before=before, after=after, ok=r.returncode == 0)
        if r.returncode != 0:
            return {"ok": False, "message": "pip не смог обновить: " + ((r.stderr or r.stdout).strip().splitlines() or ["ошибка"])[-1][:300]}
        return {"ok": True, "message": (f"{name}: {before} → {after}. Новая версия загрузится после перезапуска Джарвиса."
                                        if after != before else f"{name} {before} — уже последняя версия.")}
    return {"ok": False, "message": "Неизвестное действие."}


# ---------- плагины ----------

def plugins() -> list[dict]:
    off = set(core.setting("plugins", "disabled", []) or [])
    counts: dict[str, int] = {}
    for s_ in core.SKILLS:
        counts[s_.module] = counts.get(s_.module, 0) + 1
    out = []
    for p in sorted(core.PLUGINS_DIR.glob("*.py")):
        if p.name.startswith("_"):
            continue
        doc = ""
        try:
            first = p.read_text(encoding="utf-8").split('"""')
            doc = first[1].strip().splitlines()[0][:160] if len(first) > 2 else ""
        except (OSError, IndexError):
            pass
        out.append({"name": p.stem, "skills": counts.get(p.stem, 0), "enabled": p.stem not in off,
                    "loaded": f"jarvis_plugin_{p.stem}" in sys.modules, "protected": p.stem in core.PROTECTED_PLUGINS, "about": doc})
    return out


def set_plugin(name: str, enabled: bool) -> dict:
    names = {p["name"] for p in plugins()}
    if name not in names:
        return {"ok": False, "message": "Нет такого плагина."}
    if name in core.PROTECTED_PLUGINS and not enabled:
        return {"ok": False, "message": "Этот плагин выключить нельзя: без него не работают окно, одобрения или аварийная остановка."}
    off = set(core.setting("plugins", "disabled", []) or [])
    off.discard(name) if enabled else off.add(name)
    core.save_setting("plugins", "disabled", sorted(off))
    import approvals
    approvals.audit("plugin_toggled", name=name, enabled=enabled, by="окно")
    return {"ok": True, "message": f"Плагин {name} {'включится' if enabled else 'выключится'} после перезапуска Джарвиса."}


# ---------- фон ----------

def _bg_files():
    return [core.DATA / f"ui_bg.{ext}" for ext in BG_TYPES.values()]


def save_background(data: bytes, ctype: str) -> dict:
    ext = BG_TYPES.get((ctype or "").split(";")[0].strip().lower())
    if not ext:
        return {"ok": False, "message": "Нужна картинка PNG, JPEG или WebP."}
    if not data or len(data) > BG_MAX:
        return {"ok": False, "message": "Картинка пустая или больше 1 МБ (окно сжимает её само — попробуйте ещё раз)."}
    magic = {"png": data[:8] == b"\x89PNG\r\n\x1a\n", "jpg": data[:3] == b"\xff\xd8\xff",
             "webp": data[:4] == b"RIFF" and data[8:12] == b"WEBP"}
    if not magic[ext]:
        return {"ok": False, "message": "Файл не похож на картинку этого типа."}
    for f in _bg_files():
        if f.exists():
            f.unlink()
    (core.DATA / f"ui_bg.{ext}").write_bytes(data)
    return {"ok": True}


def background_file():
    return next((f for f in _bg_files() if f.exists()), None)


@core.api_route("GET", "/api/j5/packages")
async def api_packages(_r):
    import asyncio
    return _json({"items": await asyncio.to_thread(packages)})


@core.api_route("POST", "/api/j5/package")
async def api_package(r):
    import asyncio
    if r.headers.get("X-Jarvis") != "1":
        return _json({"ok": False, "message": "forbidden"}, 403)
    body = await r.json()
    res = await asyncio.to_thread(package_action, str(body.get("name", "")), str(body.get("action", "")))
    return _json(res, 200 if res["ok"] else 400)


@core.api_route("GET", "/api/j5/plugins")
async def api_plugins(_r):
    return _json({"items": plugins()})


@core.api_route("POST", "/api/j5/plugin")
async def api_plugin(r):
    if r.headers.get("X-Jarvis") != "1":
        return _json({"ok": False, "message": "forbidden"}, 403)
    body = await r.json()
    res = set_plugin(str(body.get("name", "")), bool(body.get("enabled")))
    return _json(res, 200 if res["ok"] else 400)


@core.api_route("GET", "/api/j5/background")
async def api_bg_get(_r):
    from aiohttp import web
    f = background_file()
    if not f:
        return _json({"message": "нет картинки"}, 404)
    return web.FileResponse(f, headers={"Cache-Control": "no-cache"})


@core.api_route("POST", "/api/j5/background")
async def api_bg_post(r):
    if r.headers.get("X-Jarvis") != "1":
        return _json({"ok": False, "message": "forbidden"}, 403)
    if int(r.headers.get("Content-Length") or 0) > BG_MAX:
        return _json({"ok": False, "message": "Картинка больше 1 МБ."}, 400)
    res = save_background(await r.read(), r.headers.get("Content-Type", ""))
    return _json(res, 200 if res["ok"] else 400)


# ---------- iPhone и Siri ----------

def siri_info() -> dict:
    import cloud_link
    import remote_bot
    tok = remote_bot.token()
    url = cloud_link.url()
    return {"ready": bool(url and tok), "cloud": bool(url), "bot": bool(tok),
            "url": f"{url}/api/siri" if url else "", "key": cloud_link.siri_key(tok) if tok and url else ""}


@core.api_route("GET", "/api/j5/siri")
async def api_siri(r):
    if r.headers.get("X-Jarvis") != "1":           # ключ видит только окно самого Джарвиса
        return _json({"message": "forbidden"}, 403)
    return _json(siri_info())
