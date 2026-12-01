"""SSE event stream for the 3D Neural Core (web/jarvis_neural_core.html).

Closes the audit item «3D-сфера должна питаться реальными событиями через
WebSocket/SSE, а не 4 захардкоженными презетами».

Endpoints (aiohttp, same stack as web_command_center):
  GET  /             — the 3D page itself (web/jarvis_neural_core.html)
  GET  /events       — Server-Sent Events stream: every EventBus event is
                       forwarded as `event: <topic>` + JSON data; a heartbeat
                       comment every 15 s keeps proxies from closing it
  POST /api/command  — {"text": "..."} runs the request through the cognitive
                       graph; all cog.* events flow to every SSE client
  GET  /api/health   — {"ok": true, "clients": N}

Run:  python -m prime.interfaces.events_server   (from the repo root)
The page degrades to demo mode automatically when this server is not running.
"""
from __future__ import annotations

import asyncio
import json
import logging
from pathlib import Path

from aiohttp import web

from prime.core.cognition import CognitiveGraph
from prime.core.event_bus import EventBus
from prime.core.orchestrator import Orchestrator, Registry
from prime.core.security_guard import Guard, Level

log = logging.getLogger("prime.events")
PAGE = Path(__file__).resolve().parents[2] / "web" / "jarvis_neural_core.html"
HEARTBEAT_S = 15.0


class SseBroker:
    """Fan-out of bus events to all open SSE connections."""

    def __init__(self, bus: EventBus) -> None:
        self._clients: set[asyncio.Queue[dict | None]] = set()
        self._bus = bus
        self._id = 0

    async def start(self) -> None:
        self._bus.subscribe("*", self._on_event)
        log.info("SSE broker subscribed to the event bus")

    async def _on_event(self, ev) -> None:
        self._id += 1
        msg = {"event": ev.topic, "id": self._id, "data": dict(ev.payload, ts=ev.ts)}
        for q in list(self._clients):
            try:
                q.put_nowait(msg)
            except asyncio.QueueFull:
                pass                                   # slow client: drop, SSE reconnects with Last-Event-ID

    async def subscribe(self) -> asyncio.Queue[dict | None]:
        q: asyncio.Queue[dict | None] = asyncio.Queue(maxsize=256)
        self._clients.add(q)
        return q

    def unsubscribe(self, q: asyncio.Queue[dict | None]) -> None:
        self._clients.discard(q)

    @property
    def clients(self) -> int:
        return len(self._clients)


BROKER_KEY: web.AppKey[SseBroker] = web.AppKey("broker", SseBroker)


async def _sse_response(request: web.Request) -> web.StreamResponse:
    broker: SseBroker = request.app[BROKER_KEY]
    q = await broker.subscribe()
    resp = web.StreamResponse(headers={
        "Content-Type": "text/event-stream",
        "Cache-Control": "no-cache, no-transform",
        "Connection": "keep-alive",
        "X-Accel-Buffering": "no",
    })
    await resp.prepare(request)
    try:
        await _sse_loop(resp, q)                     # normal end: client gone or queue closed
    except (ConnectionError, RuntimeError, asyncio.CancelledError):
        log.debug("sse client %s disconnected", request.remote)
    finally:
        broker.unsubscribe(q)
        try:
            await resp.write(b"event: bye\ndata: {}\n\n")
        except (ConnectionError, RuntimeError):
            pass
    return resp


async def _sse_loop(resp: web.StreamResponse, q: asyncio.Queue) -> None:
    await resp.write(b"retry: 3000\n\n")                # reconnect after 3 s if dropped
    while True:
        try:
            msg = await asyncio.wait_for(q.get(), timeout=HEARTBEAT_S)
        except TimeoutError:
            await resp.write(b": heartbeat\n\n")
            continue
        if msg is None:
            break
        payload = json.dumps(msg["data"], ensure_ascii=False)
        await resp.write(f"event: {msg['event']}\nid: {msg['id']}\ndata: {payload}\n\n".encode())


def make_app(graph: CognitiveGraph, bus: EventBus) -> web.Application:
    app = web.Application(client_max_size=64 * 1024)
    broker = SseBroker(bus)
    app[BROKER_KEY] = broker

    async def on_startup(_app: web.Application) -> None:
        await broker.start()
        bus.start()                       # no-op when the caller already started it

    app.on_startup.append(on_startup)

    async def index(_r: web.Request) -> web.FileResponse:
        return web.FileResponse(PAGE)

    async def health(_r: web.Request) -> web.Response:
        return web.json_response({"ok": True, "clients": broker.clients})

    async def command(request: web.Request) -> web.Response:
        try:
            body = await request.json()
            text = str(body.get("text", ""))[:500].strip()
            raw_seq = body.get("seq")
            seq = int(raw_seq) if isinstance(raw_seq, (int, float)) else None
        except (json.JSONDecodeError, TypeError):
            return web.json_response({"error": "bad json"}, status=400)
        if not text:
            return web.json_response({"error": "empty text"}, status=400)
        asyncio.create_task(graph.run(text, seq))        # events flow back over /events
        return web.json_response({"accepted": True, "seq": seq})

    app.router.add_get("/", index)
    app.router.add_get("/events", _sse_response)
    app.router.add_get("/api/health", health)
    app.router.add_post("/api/command", command)
    return app


# ---------------------------------------------------------------------------
# Standalone run: wires a real Memory + cognitive graph without full Prime OS.
# ---------------------------------------------------------------------------
def build_graph(db_path: Path | None = None) -> tuple[CognitiveGraph, EventBus]:
    from prime.config.settings import SETTINGS
    from prime.core.memory_core import Memory

    bus = EventBus()
    db = db_path or SETTINGS.db_path
    mem = Memory(db)
    registry = Registry()

    async def add_task(text: str, due: str | None = None) -> str:
        tid = await mem.add_task(text, due)
        await bus.publish("task.added", id=tid, text=text)
        return f"Записал дело: {text}."

    async def list_tasks() -> str:
        tasks = await mem.open_tasks()
        return ("Главное: " + "; ".join(t["text"] for t in tasks[:3]) + ".") if tasks else "Открытых дел нет."

    async def add_note(text: str) -> str:
        await mem.add_note(text)
        return "Записал заметку."

    async def add_goal(title: str) -> str:
        gid = await mem.add_goal(title)
        return f"Записал цель: {title}. Номер {gid}."

    async def goals_progress() -> str:
        goals = await mem.goals()
        if not goals:
            return "Целей пока нет."
        return "; ".join(f"{g['title']}" for g in goals) + "."

    from prime.core.orchestrator import Tool

    for t in (
        Tool("add_task", Level.SAFE_WRITE, "Добавить дело", add_task),
        Tool("list_tasks", Level.READ_ONLY, "Главные дела", list_tasks),
        Tool("add_note", Level.SAFE_WRITE, "Записать заметку", add_note),
        Tool("add_goal", Level.SAFE_WRITE, "Добавить цель", add_goal),
        Tool("goals_progress", Level.READ_ONLY, "Прогресс по целям", goals_progress),
    ):
        registry.add(t)

    orch = Orchestrator(registry, Guard(), trust=Level.SAFE_WRITE)
    graph = CognitiveGraph(registry, orch, bus, router=None)
    return graph, bus


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    graph, bus = build_graph()
    app = make_app(graph, bus)
    print("J.A.R.V.I.S. Neural Core SSE: http://127.0.0.1:8787/  (Ctrl+C to stop)")
    web.run_app(app, host="127.0.0.1", port=8787, print=None)


if __name__ == "__main__":
    main()
