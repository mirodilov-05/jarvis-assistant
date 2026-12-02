"""The 3D neural core: «покажи нейроядро» opens the sphere that lights up with the real work of the cognitive graph.

The page (web/jarvis_neural_core.html) is served by prime/interfaces/events_server.py on 127.0.0.1:8787. Jarvis starts that
server by himself when it is needed and opens the page in the browser; nothing runs in the background before that.
In the page the sphere shows the real events of the graph (Router → Planner → Executor → Evaluator) and the badge says
LIVE • PRIME OS. Commands typed there run the graph over Prime's memory (tasks, notes, goals).
"""
from __future__ import annotations

import os
import socket
import subprocess
import sys
import time
from pathlib import Path

import core
from core import Ctx, skill

PORT = 8787
URL = f"http://127.0.0.1:{PORT}/"
NO_WINDOW = 0x08000000


def running() -> bool:
    try:
        with socket.create_connection(("127.0.0.1", PORT), timeout=0.5):
            return True
    except OSError:
        return False


def ensure_server(wait: float = 20.0) -> bool:
    """The events server is up (started here when it was not). False if it did not come up in `wait` seconds."""
    if running():
        return True
    py = core.BASE / ".venv" / "Scripts" / "python.exe"
    exe = str(py if py.exists() else Path(sys.executable))
    log = open(core.DATA / "events_server.log", "ab")
    subprocess.Popen([exe, "-X", "utf8", "-m", "prime.interfaces.events_server"], cwd=str(core.BASE), stdout=log, stderr=log,
                     stdin=subprocess.DEVNULL, creationflags=NO_WINDOW | 0x4000)      # no console, below-normal priority
    end = time.time() + wait
    while time.time() < end:
        if running():
            return True
        time.sleep(0.4)
    return False


def open_core() -> str:
    page = core.BASE / "web" / "jarvis_neural_core.html"
    if not page.exists():
        return "Страницы нейроядра нет в проекте: web/jarvis_neural_core.html."
    if not ensure_server():
        return "Сервер нейроядра не запустился. Причина записана в data/events_server.log."
    os.startfile(URL)
    return "Открываю нейроядро. Метка LIVE в шапке значит, что сфера показывает настоящую работу Джарвиса."


@skill("neural.open", title={"ru": "Открыть 3D-нейроядро (сфера, живая работа графа)"},
       patterns={"ru": [r"^(?:джарвис )?(?:покажи|открой|включи|запусти) (?:мне )?(?:3d |трёхмерное |трехмерное )?(?:нейро\s?ядро|нейронное ядро|нейросеть|сферу|3d ядро|3d сферу|нейро ядро)$"]},
       examples={"ru": ["Покажи нейроядро", "Открой сферу"]}, priority=5)
def neural_open(ctx: Ctx) -> str:
    return open_core()


@core.api_route("GET", "/api/neural")
async def api_neural(_r):
    from aiohttp import web
    return web.json_response({"running": running(), "url": URL, "page": (core.BASE / "web" / "jarvis_neural_core.html").exists()})


@core.api_route("POST", "/api/neural/open")
async def api_neural_open(_r):
    import asyncio

    from aiohttp import web
    reply = await asyncio.to_thread(open_core)
    return web.json_response({"reply": reply, "running": running()})
