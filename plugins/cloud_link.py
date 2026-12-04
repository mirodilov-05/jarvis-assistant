"""Связь ноутбука с Jarvis Cloud (VPS 24/7): нода забирает команды из облака и отчитывается честным результатом.

Включается только если в config.toml есть [cloud_node] url = "https://…" и токен ноды сохранён в Диспетчере учётных данных
(«подключи облако» в окне Джарвиса → вставить NODE_TOKEN; файл с токеном не создаётся).
"""

from __future__ import annotations

import core
from core import Ctx, skill

SECRET = "cloud:node_token"
NODE: dict = {"node": None}


def _cfg() -> dict:
    return core.CONFIG.get("cloud_node", {}) or {}


def _engine_hooks() -> dict:
    """Локальная политика и карточки движка: облако не обходит защиту ноутбука."""
    from cognition import action_verifier as av
    from cognition import intent_engine as ie
    hooks = {"forbidden": lambda t: bool(ie.FORBIDDEN.search(t or "")),
             "defects": lambda fn: av.get_journal().subscribe(fn)}
    if ie.engine_enabled():
        eng = ie.get_engine
        hooks.update(approvals=lambda: [a.id for a in eng().queue.pending_approvals()],
                     approve=lambda a: eng().approve(a), deny=lambda a: eng().deny(a))
    return hooks


def _info() -> dict:
    """Пульс для панели облака: идёт ли игра (по тому же признаку, что ставит детектор игр Джарвиса)."""
    game = str(core.CONFIG.get("_game_exe") or "")
    return {"app": "jarvis", "game": bool(game), "game_exe": game[:60]}


def start() -> str:
    """'' — запущено; иначе причина, почему нет."""
    import connections
    url = str(_cfg().get("url", "")).strip()
    if not url:
        return "Облако не настроено: в config.toml нет [cloud_node] url."
    if not url.startswith("https://") and "127.0.0.1" not in url and "localhost" not in url and ".ts.net" not in url:
        return "Адрес облака должен быть https:// (или адрес Tailscale): токен нельзя слать открытым текстом."
    token = connections.get_secret(SECRET)
    if not token:
        return "Нет токена ноды: скажите «подключи облако» и вставьте NODE_TOKEN."
    import cloud_node
    if NODE["node"]:
        NODE["node"].stop()
    NODE["node"] = cloud_node.CloudNode(url, token, lambda text: core.route(text, "ru", "cloud", core.CONFIG),
                                        name=str(_cfg().get("node_name", "")), info=_info, **_engine_hooks())
    NODE["node"].start()
    return ""


@core.on_start
def _autostart() -> None:
    if _cfg().get("enabled"):
        why = start()
        if why:
            core.log.info("Jarvis Cloud: %s", why)


@skill("cloud.status", title={"ru": "Связь с облаком Jarvis Cloud"},
       patterns={"ru": [r"(?:статус|состояние|связь с) облак", r"облако (?:на связи|работает)"]},
       examples={"ru": ["Статус облака"]}, priority=6)
def status(ctx: Ctx) -> str:
    n = NODE["node"]
    if not n:
        return "Связь с облаком выключена. " + (start() if _cfg().get("url") else "Задайте [cloud_node] url в config.toml.")
    s = n.state
    if s["online"]:
        return f"Облако на связи. Выполнено задач: {s['done']}, не выполнено: {s['failed']}."
    return f"Облако не отвечает ({s['error'] or 'нет связи'}). Повторяю попытки."


def save_token(token: str) -> str:
    import connections
    token = (token or "").strip()
    if len(token) < 16:
        return "Это не похоже на токен ноды (нужно не меньше 16 символов). Ничего не сохранил."
    connections.set_secret(SECRET, token)
    why = start()
    return "Токен сохранён в Диспетчере учётных данных. " + (why or "Нода запущена.")


async def _api_connect(r):
    """POST /api/cloud/connect {token} — из окна настроек (заголовок X-Jarvis обязателен для любых POST)."""
    from aiohttp import web
    try:
        body = await r.json()
    except ValueError:
        return web.json_response({"error": "нужен JSON"}, status=400)
    msg = save_token(str((body or {}).get("token", "")))
    return web.json_response({"ok": msg.startswith("Токен сохранён"), "message": msg})


async def _api_status(_r):
    from aiohttp import web
    n = NODE["node"]
    return web.json_response({"configured": bool(_cfg().get("url")), "running": bool(n),
                              **({k: n.state[k] for k in ("online", "error", "done", "failed")} if n else {})})


for _m, _p, _h in (("POST", "/api/cloud/connect", _api_connect), ("GET", "/api/cloud/status", _api_status)):
    if not any(x[0] == _m and x[1] == _p for x in core.API_ROUTES):
        core.API_ROUTES.append((_m, _p, _h))


@skill("cloud.connect", title={"ru": "Подключить облако (токен ноды)"},
       patterns={"ru": [r"подключи облако", r"токен облака"]}, examples={"ru": ["Подключи облако"]}, priority=6)
def connect(ctx: Ctx) -> str:
    return ("Токен голосом не принимаю — он попал бы в историю. Вставьте NODE_TOKEN в окне Джарвиса (⚙ → Облако): "
            "он уйдёт сразу в Диспетчер учётных данных.")
