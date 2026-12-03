"""Offline rules as the last resort of the window's router (Stage 45 core: prime/core/nlu.py + daily_tools.py).

core.route tries, in order: the skills, then the brain (Groq/agent). Only when the brain is NOT available
(no internet, no key) the phrase comes here: nlu.parse turns it into tool steps (timers, tasks, notes, expenses,
calculator, day summary, …) and daily_tools runs them. No steps → None, and the router goes on as before.

The tools live on one background event loop (timers need a loop that keeps running) and write to the same
SQLite memory as Prime OS (SETTINGS.db_path). A fired timer is spoken aloud.
"""
from __future__ import annotations

import asyncio
import logging
import threading

log = logging.getLogger("jarvis.offline")

_state: dict = {}
_lock = threading.Lock()


def _start():
    """One loop in a daemon thread, one memory, one registry. Built on first use."""
    with _lock:
        if _state:
            return _state
        from prime.config.settings import SETTINGS
        from prime.core.daily_tools import build_daily_registry
        from prime.core.event_bus import EventBus
        from prime.core.memory_core import Memory
        from prime.core.orchestrator import Orchestrator
        from prime.core.security_guard import Guard, Level

        loop = asyncio.new_event_loop()
        threading.Thread(target=loop.run_forever, name="offline-rules", daemon=True).start()
        bus = EventBus()
        mem = Memory(SETTINGS.db_path)
        registry, helpers = build_daily_registry(mem, bus, router=None)

        async def on_timer(ev):
            import core
            text = ev.payload.get("text", "таймер")
            core.speak(f"Время: {text}.", "ru")

        bus.subscribe("timer.fired", on_timer)
        loop.call_soon_threadsafe(bus.start)
        _state.update(loop=loop, registry=registry, helpers=helpers,
                      orch=Orchestrator(registry, Guard(), trust=Level.SAFE_WRITE))
        return _state


async def _run(steps, st) -> list[str]:
    out = []
    for name, args in steps[:4]:
        step = await st["orch"].run_tool(name, **args)
        if step.status != "unknown" and step.result:
            out.append(step.result)
    return out


def answer(text: str) -> str | None:
    """The reply for a phrase the offline rules understand; None if they do not (or anything fails)."""
    try:
        from prime.core.nlu import parse, smalltalk
        small = smalltalk(text)
        if small:
            return small
        steps = parse(text)
        if not steps:
            return None
        st = _start()
        steps = [s for s in steps if s[0] in st["registry"].tools]       # the TV and the rest are the window's own skills
        if not steps:
            return None
        done = asyncio.run_coroutine_threadsafe(_run(steps, st), st["loop"]).result(timeout=30)
        return " ".join(done) or None
    except Exception:  # noqa: BLE001 — a failure here must never break the router
        log.exception("offline rules failed")
        return None
