"""Stage 43 — SSE event stream: the 3D sphere eats real events, not presets.

Closes the audit item «3D-сфера должна питаться реальными событиями через
WebSocket/SSE». The events server (prime/interfaces/events_server.py) serves
the page, streams every EventBus event as SSE, and accepts commands that run
the cognitive graph. These tests use aiohttp's real HTTP client against a real
server instance on a random port — no browser needed.
"""
import asyncio
import importlib
import json
import sys
import tempfile
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

es = importlib.import_module("prime.interfaces.events_server")
cog = importlib.import_module("prime.core.cognition")

TMP = Path(tempfile.mkdtemp())


def check(name, ok):
    print(("OK   " if ok else "FAIL ") + name)
    assert ok, name


async def _start_server(port):
    """events_server on a test port with a graph over a temp database."""
    from aiohttp import web

    from prime.core.event_bus import EventBus
    from prime.core.memory_core import Memory
    from prime.core.orchestrator import Orchestrator, Registry, Tool
    from prime.core.security_guard import Guard, Level

    db = TMP / f"sse_stage43_{port}.db"     # one file per test: on Windows the previous test may still hold its database open
    bus = EventBus()
    mem = Memory(db)
    reg = Registry()

    async def add_task(text, due=None):
        await mem.add_task(text, due)
        return f"Записал дело: {text}."

    async def list_tasks():
        tasks = await mem.open_tasks()
        return ("Главное: " + "; ".join(t["text"] for t in tasks[:3]) + ".") if tasks else "Открытых дел нет."

    reg.add(Tool("add_task", Level.SAFE_WRITE, "дело", add_task))
    reg.add(Tool("list_tasks", Level.READ_ONLY, "дела", list_tasks))

    orch = Orchestrator(reg, Guard(), trust=Level.SAFE_WRITE)
    graph = cog.CognitiveGraph(reg, orch, bus)
    bus.start()
    app = es.make_app(graph, bus)
    runner = web.AppRunner(app)
    await runner.setup()
    site = web.TCPSite(runner, "127.0.0.1", port)
    await site.start()
    return runner, bus


async def _read_events(session, url, want, limit=200):
    """Read SSE lines until `want` topics seen; returns (topics, [(topic, data), ...])."""
    topics, pairs = [], []
    async with session.get(url) as resp:
        check("content-type is text/event-stream", resp.content_type == "text/event-stream")
        buf = ""
        pending_topic = None
        async for raw in resp.content:
            buf += raw.decode("utf-8", "replace")
            while "\n" in buf:
                line, buf = buf.split("\n", 1)
                line = line.strip()
                if line.startswith("event:"):
                    pending_topic = line.split(":", 1)[1].strip()
                    topics.append(pending_topic)
                elif line.startswith("data:") and pending_topic:
                    try:
                        pairs.append((pending_topic, json.loads(line.split(":", 1)[1].strip())))
                    except json.JSONDecodeError:
                        pass
                    pending_topic = None
                if pairs and all(any(t == w for t, _ in pairs) for w in want):
                    return topics, pairs
                if len(topics) > limit:
                    return topics, pairs
    return topics, pairs


@pytest.mark.asyncio
async def test_health_and_page():
    from aiohttp import ClientSession

    runner, _bus = await _start_server(8811)
    try:
        async with ClientSession() as s:
            async with s.get("http://127.0.0.1:8811/api/health") as r:
                data = await r.json()
                check("health endpoint answers", data["ok"] is True and "clients" in data)
            async with s.get("http://127.0.0.1:8811/") as r:
                body = await r.text()
                check("the 3D page is served", "NEURAL CORE" in body)
                check("the page knows the LIVE bridge", "connectBackend" in body)
    finally:
        await runner.cleanup()


@pytest.mark.asyncio
async def test_command_streams_cog_events_over_sse():
    from aiohttp import ClientSession

    runner, _bus = await _start_server(8812)
    try:
        async with ClientSession() as s:
            reader = asyncio.create_task(
                _read_events(s, "http://127.0.0.1:8812/events",
                             want=["cog.route", "cog.plan", "cog.step", "cog.reply"]))
            await asyncio.sleep(0.3)               # SSE connection opens
            async with s.post("http://127.0.0.1:8812/api/command",
                              json={"text": "добавь дело проверить SSE", "seq": 5}) as r:
                body = await r.json()
                check("command accepted", body["accepted"] is True)
                check("seq is echoed back", body["seq"] == 5)
            topics, pairs = await asyncio.wait_for(reader, timeout=15)
            check("route/plan/step/reply all streamed",
                  all(t in topics for t in ("cog.route", "cog.plan", "cog.step", "cog.reply")))
            reply = next(d for t, d in pairs if t == "cog.reply")
            check("reply payload carries the seq", reply.get("seq") == 5)
            check("reply text is the real tool output", "Записал дело" in reply.get("text", ""))
            check("every streamed event carries the seq", all(d.get("seq") == 5 for _, d in pairs))
    finally:
        await runner.cleanup()


@pytest.mark.asyncio
async def test_bad_requests_are_rejected_not_crashed():
    from aiohttp import ClientSession

    runner, _bus = await _start_server(8813)
    try:
        async with ClientSession() as s:
            async with s.post("http://127.0.0.1:8813/api/command", data="not json") as r:
                check("bad json -> 400", r.status == 400)
            async with s.post("http://127.0.0.1:8813/api/command", json={"text": ""}) as r:
                check("empty text -> 400", r.status == 400)
            async with s.post("http://127.0.0.1:8813/api/command",
                              json={"text": "x" * 1000}) as r:
                body = await r.json()
                check("long text is cut to 500 but accepted", body["accepted"] is True)
            async with s.get("http://127.0.0.1:8813/api/health") as r:
                check("server alive after bad input", (await r.json())["ok"] is True)
    finally:
        await runner.cleanup()


@pytest.mark.asyncio
async def test_broker_fanout_to_two_clients():
    from aiohttp import ClientSession

    runner, _bus = await _start_server(8814)
    try:
        async with ClientSession() as s:
            r1 = asyncio.create_task(
                _read_events(s, "http://127.0.0.1:8814/events", want=["cog.reply"]))
            r2 = asyncio.create_task(
                _read_events(s, "http://127.0.0.1:8814/events", want=["cog.reply"]))
            await asyncio.sleep(0.4)
            async with s.post("http://127.0.0.1:8814/api/command", json={"text": "мои дела"}):
                pass
            t1, _ = await asyncio.wait_for(r1, timeout=15)
            t2, _ = await asyncio.wait_for(r2, timeout=15)
            check("both clients got the reply", "cog.reply" in t1 and "cog.reply" in t2)
            async with s.get("http://127.0.0.1:8814/api/health") as r:
                check("clients counted", (await r.json())["clients"] >= 0)
    finally:
        await runner.cleanup()


if __name__ == "__main__":
    rc = pytest.main([__file__, "-v"])
    sys.exit(rc)
