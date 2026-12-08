"""Stage 53: бэкенд движка (HTTP /api/engine/*) и функции на реальных навыках проекта.

Часть A — настоящий aiohttp-сервер с поддельной моделью: маршруты, коды ответов, плохие запросы, «Стоп», подтверждения.
Часть B — реальные навыки core.SKILLS как инструменты, быстрые правила → реальные навыки, учёба, интеграция с core.route.
Запуск: pytest prime/tests/test_stage53_engine_backend.py или python prime/tests/test_stage53_engine_backend.py
"""
import asyncio
import json
import sys
import tempfile
import threading
import time
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "prime" / "tests"))

from aiohttp import web  # noqa: E402
from aiohttp.test_utils import TestClient, TestServer  # noqa: E402

from cognition import api, intent_engine  # noqa: E402
from cognition.intent_engine import (IntentEngine, Policy, Tool, ToolRegistry, ToolResult, TraceRecorder,  # noqa: E402
                                     default_fast_rules)
from cognition.llm_gateway import LLMGateway, ProviderError  # noqa: E402
from cognition.schemas import AccessLevel, ActiveContext, Domain, TaskStatus  # noqa: E402
from cognition.task_queue import TaskQueue  # noqa: E402


# --------------------------------------------------------------------------- A. HTTP

class Fake:
    name, model, is_local = "fake", "m", False

    def __init__(self, *steps):
        self.steps = list(steps)

    def call(self, messages, tools, max_tokens, temperature, timeout, json_mode):
        s = self.steps.pop(0) if len(self.steps) > 1 else self.steps[0]
        if isinstance(s, Exception):
            raise s
        return s, []


def plan_json(**kw):
    base = {"goal": "эхо", "domain": "study", "risk_level": "safe", "confidence": 0.95, "tool": "t.echo",
            "arguments": {"text": "привет"}, "missing_slots": [], "options": []}
    base.update(kw)
    return json.dumps(base, ensure_ascii=False)


def make_engine(*llm, enabled=True, access=AccessLevel.confirm):
    reg = ToolRegistry()
    reg.register(Tool("t.echo", Domain.study, "эхо", lambda a, c: ToolResult(True, "Готово: " + a.get("text", "")),
                      params={"properties": {"text": {"type": "string"}}, "required": ["text"]}))
    reg.register(Tool("t.danger", Domain.files, "опасное", lambda a, c: ToolResult(True, "удалено"), side_effects=True, always_confirm=True))
    reg.register(Tool("t.long", Domain.study, "долгое", lambda a, c: (c.task.wait(5), ToolResult(True, "x"))[1], long_running=True))
    backend = Fake(*llm) if llm else Fake(ProviderError("нет ИИ"))
    gw = LLMGateway(lambda tier: [backend])
    return IntentEngine(reg, gw, TaskQueue(workers=2).start(), fast_rules=default_fast_rules(), policy=Policy(access),
                        trace=TraceRecorder())


def with_server(eng, fn, enabled=True):
    async def run():
        app = web.Application()
        app.add_routes([web.route(m, p, h) for m, p, h in api.build_routes(lambda: eng, lambda: enabled)])
        async with TestClient(TestServer(app)) as c:
            return await fn(c)
    try:
        return asyncio.run(run())
    finally:
        eng.queue.shutdown()


def test_state_reports_engine_tools_queue_and_gateway():
    async def go(c):
        r = await c.get("/api/engine/state")
        d = await r.json()
        assert r.status == 200 and d["enabled"] is True and d["access_level"] == "confirm" and d["threshold"] == 0.75
        assert d["tools"] == 3 and d["tasks"] == [] and d["approvals"] == [] and "cooldowns" in d["gateway"]
        t = await (await c.get("/api/engine/tools")).json()
        assert t["tools"] == ["t.danger", "t.echo", "t.long"]
    with_server(make_engine(), go)


def test_state_shows_disabled_flag():
    async def go(c):
        assert (await (await c.get("/api/engine/state")).json())["enabled"] is False
    with_server(make_engine(), go, enabled=False)


def test_plan_endpoint_is_a_dry_run_that_never_executes():
    eng = make_engine(plan_json(arguments={"text": "про интегралы"}))
    ran = []
    eng.registry.get("t.echo").handler = lambda a, c: ran.append(a) or ToolResult(True, "x")

    async def go(c):
        r = await c.post("/api/engine/plan", json={"text": "расскажи про интегралы"})
        d = await r.json()
        assert r.status == 200 and d["ok"] and d["verdict"] == "run" and d["source"] == "llm"
        assert d["plan"]["tool"] == "t.echo" and d["plan"]["arguments"] == {"text": "про интегралы"} and d["plan"]["confidence"] == 0.95
        assert ran == [], "сухой прогон ничего не запускает"
    with_server(eng, go)


def test_plan_endpoint_flags_clarification_forbidden_and_fast_commands():
    eng = make_engine(plan_json(confidence=0.3), plan_json(arguments={"text": "переведи 500 долларов"}))

    async def go(c):
        d = await (await c.post("/api/engine/plan", json={"text": "сделай что-то"})).json()
        assert d["verdict"] == "clarify"
        d = await (await c.post("/api/engine/plan", json={"text": "переведи 500 долларов маме"})).json()
        assert d["verdict"] == "deny_forbidden"
    with_server(eng, go)


def test_plan_endpoint_answers_offline_when_the_model_is_down():
    async def go(c):
        d = await (await c.post("/api/engine/plan", json={"text": "что-нибудь странное"})).json()
        assert d["ok"] is False and "недоступна" in d["error"]
    with_server(make_engine(), go)


def test_bad_requests_get_clear_4xx_not_500():
    async def go(c):
        r = await c.post("/api/engine/plan", data=b"\xff\xfe not json", headers={"Content-Type": "application/json"})
        assert r.status == 400
        r = await c.post("/api/engine/plan", json=[1, 2])
        assert r.status == 400
        r = await c.post("/api/engine/plan", json={"text": "   "})
        assert r.status == 400
        r = await c.post("/api/engine/plan", json={"text": "я" * 1001})
        assert r.status == 413
        assert (await c.post("/api/engine/approve", json={})).status == 400
        assert (await c.post("/api/engine/deny", json={"id": ""})).status == 400
        assert (await c.post("/api/engine/approve", json={"id": "ap_нет"})).status == 404
        assert (await c.get("/api/engine/trace?limit=abc")).status == 400
        assert (await c.post("/api/engine/prefs", json={"kind": "xx", "text": "a"})).status == 400
        assert (await c.get("/api/engine/нет")).status == 404
    with_server(make_engine(), go)


def test_trace_follows_one_request_end_to_end():
    eng = make_engine()

    async def go(c):
        reply = await asyncio.to_thread(eng.handle, "громче", ActiveContext())     # быстрая команда без инструмента: просто след
        tid = reply.trace_id
        d = await (await c.get(f"/api/engine/trace?id={tid}")).json()
        assert [e["stage"] for e in d["events"]][0] == "input" and all(e["trace_id"] == tid for e in d["events"])
        allv = await (await c.get("/api/engine/trace?limit=2")).json()
        assert len(allv["events"]) <= 2
        assert (await (await c.get("/api/engine/trace?id=tr_нет")).json())["events"] == []
    with_server(eng, go)


def test_stop_button_cancels_a_running_task_over_http():
    eng = make_engine(plan_json(tool="t.long", arguments={}))

    async def go(c):
        reply = await asyncio.to_thread(eng.handle, "учи долго", ActiveContext())
        assert reply.mode == "task"
        await asyncio.sleep(0.2)
        st = await (await c.get("/api/engine/state")).json()
        assert [t["status"] for t in st["tasks"]] == ["running"]
        t0 = time.perf_counter()
        d = await (await c.post("/api/engine/stop", json={"task_id": reply.task_id})).json()
        assert d == {"ok": True, "cancelled": 1} and time.perf_counter() - t0 < 0.5
        st = await (await c.get("/api/engine/state")).json()
        assert st["tasks"][0]["status"] == "cancelled"
        again = await (await c.post("/api/engine/stop", json={"task_id": reply.task_id})).json()
        assert again["cancelled"] == 0
    with_server(eng, go)


def test_stop_without_a_body_stops_everything():
    eng = make_engine(plan_json(tool="t.long", arguments={}))

    async def go(c):
        await asyncio.to_thread(eng.handle, "учи долго", ActiveContext())
        await asyncio.sleep(0.2)
        d = await (await c.post("/api/engine/stop")).json()
        assert d["cancelled"] == 1 and eng.queue.active() == []
    with_server(eng, go)


def test_approval_card_is_listed_then_approved_over_http():
    eng = make_engine(plan_json(tool="t.danger", arguments={}, risk_level="confirm_required"))

    async def go(c):
        reply = await asyncio.to_thread(eng.handle, "удали что-нибудь", ActiveContext())
        assert reply.mode == "approval"
        await asyncio.sleep(0.2)
        st = await (await c.get("/api/engine/state")).json()
        assert len(st["approvals"]) == 1 and st["approvals"][0]["id"] == reply.approval.id and st["tasks"][0]["status"] == "waiting_approval"
        assert (await c.post("/api/engine/approve", json={"id": reply.approval.id})).status == 200
        t = await asyncio.to_thread(eng.queue.wait_for, reply.task_id, 3)
        assert t.status == TaskStatus.done and t.result == "удалено"
        assert (await c.post("/api/engine/approve", json={"id": reply.approval.id})).status == 404, "второй раз нельзя"
    with_server(eng, go)


def test_denying_over_http_runs_nothing():
    eng = make_engine(plan_json(tool="t.danger", arguments={}, risk_level="confirm_required"))
    ran = []
    eng.registry.get("t.danger").handler = lambda a, c: ran.append(1) or ToolResult(True, "удалено")

    async def go(c):
        reply = await asyncio.to_thread(eng.handle, "удали", ActiveContext())
        await asyncio.sleep(0.2)
        assert (await c.post("/api/engine/deny", json={"id": reply.approval.id})).status == 200
        t = await asyncio.to_thread(eng.queue.wait_for, reply.task_id, 3)
        assert ran == [] and "не делаю" in t.result.lower()
    with_server(eng, go)


def test_preferences_roundtrip_over_http():
    eng = make_engine()

    async def go(c):
        d = await (await c.post("/api/engine/prefs", json={"kind": "dont", "text": "не включать музыку ночью"})).json()
        assert "не включать музыку ночью" in d["text"]
        assert "не включать музыку ночью" in (await (await c.get("/api/engine/prefs")).json())["text"]
    with_server(eng, go)


def test_concurrent_requests_do_not_break_the_server():
    eng = make_engine(plan_json())

    async def go(c):
        rs = await asyncio.gather(*[c.get("/api/engine/state") for _ in range(20)],
                                  *[c.post("/api/engine/plan", json={"text": f"привет {i}"}) for i in range(5)])
        assert all(r.status == 200 for r in rs)
    with_server(eng, go)


def test_the_plugin_registers_its_routes_once_on_the_real_core():
    import core
    import test_stage36_wayvel_plus as s36
    s36.setup()
    before = [r for r in core.API_ROUTES if r[1].startswith("/api/engine/")]
    assert len(before) == len(api.build_routes(lambda: None)) and len({(m, p) for m, p, _ in before}) == len(before)
    core.load_plugins()                                  # перезагрузка плагинов не плодит дубли
    after = [r for r in core.API_ROUTES if r[1].startswith("/api/engine/")]
    assert len({(m, p) for m, p, _ in after}) == len(after) == len(before)


# --------------------------------------------------------------------------- B. функции на реальных навыках

def real_registry():
    pass
    import test_stage36_wayvel_plus as s36
    s36.setup()
    reg = ToolRegistry()
    n = intent_engine.register_core_tools(reg)
    return reg, n


def test_every_project_skill_becomes_a_valid_tool():
    pass
    reg, n = real_registry()
    assert n > 150, f"подключено {n} навыков"
    names = set(reg.names())
    assert len(names) == n and all(x.startswith("skill.") for x in names)
    for name in names:
        t = reg.get(name)
        assert t.params["required"] == ["text"] and t.description and isinstance(t.domain, Domain)
    assert not any(x.startswith(("skill.llm.", "skill.basics.")) for x in names), "болтовню и базовое движок не берёт"
    # опасные навыки (выключение, отправка, очистка…) всегда спрашивают подтверждение
    assert reg.get("skill.system.shutdown") is None or reg.get("skill.system.shutdown").always_confirm


def test_fast_rules_point_to_real_skills_and_phrases_actually_run_them():
    import core
    reg, _ = real_registry()
    for rule in default_fast_rules():
        assert reg.get(rule.tool), f"быстрое правило «{rule.name}» ссылается на несуществующий навык {rule.tool}"
        sk = next(s for s in core.SKILLS if f"skill.{s.name}" == rule.tool)
        phrases = {"volume_up": "громче", "volume_down": "тише", "mute": "выключи звук", "pause": "пауза",
                   "screenshot": "скриншот", "timer": "таймер на 5 минут"}
        m = rule.pattern.search(phrases[rule.name])
        assert m, rule.name
        text = rule.args(m)["text"]
        norm = core.normalize(text, "ru")
        assert any(p.search(norm) for p in sk.patterns["ru"]), f"навык {sk.name} не узнаёт фразу «{text}», которую передаёт правило"


def test_a_real_skill_runs_through_the_engine_with_a_mocked_handler():
    import core
    reg, _ = real_registry()
    sk = next(s for s in core.SKILLS if s.name == "system.volume_up")
    calls = []
    with mock.patch.object(sk, "handler", lambda ctx: calls.append(ctx.text) or "Громче."):
        eng = IntentEngine(reg, LLMGateway(lambda t: [Fake(ProviderError("нет"))]), TaskQueue(workers=1).start(),
                           fast_rules=default_fast_rules(), trace=TraceRecorder())
        t0 = time.perf_counter()
        r = eng.handle("Джарвис, громче", ActiveContext())
        ms = (time.perf_counter() - t0) * 1000
        eng.queue.shutdown()
    assert r.text == "Громче." and r.mode == "fast" and calls == ["сделай громче"] and ms < 50, f"{ms:.1f} мс"


def test_dangerous_real_skills_need_an_approval_card_and_never_run_unasked():
    import core
    reg, _ = real_registry()
    danger = [n for n in reg.names() if reg.get(n).always_confirm]
    assert danger, "должны быть навыки с подтверждением"
    for n in danger:
        t = reg.get(n)
        assert t.side_effects and t.risk.value == "confirm_required", n
    sk = next(s for s in core.SKILLS if f"skill.{s.name}" == danger[0])
    ran = []
    backend = Fake(plan_json(tool=danger[0], arguments={"text": "сделай"}, domain="windows_os", risk_level="confirm_required"))
    eng = IntentEngine(reg, LLMGateway(lambda t: [backend]), TaskQueue(workers=1).start(), fast_rules=[], trace=TraceRecorder())
    with mock.patch.object(sk, "handler", lambda ctx: ran.append(1) or "сделано"):
        r = eng.handle("выполни опасное", ActiveContext())
        time.sleep(0.2)
        assert r.mode == "approval" and ran == []
        eng.deny(r.approval.id)
        eng.queue.wait_for(r.task_id, 3)
    assert ran == []
    eng.queue.shutdown()


def test_study_tools_work_on_a_real_lesson_folder():
    import study
    d = Path(tempfile.mkdtemp(prefix="lessons-"))
    study.ROOT, study.TRASH = d, d / "_trash"
    reg = ToolRegistry()
    intent_engine.register_study_tools(reg)
    assert set(reg.names()) == {"study.autopilot", "study.ask_lesson", "study.list_lessons"}
    assert reg.get("study.autopilot").long_running and reg.get("study.autopilot").side_effects
    ctx = intent_engine.ToolContext(plan=intent_engine.IntentPlan(), task=None, trace_id="t")
    assert "пока нет" in reg.get("study.list_lessons").handler({}, ctx).text
    study.create("Физика")
    assert "Физика" in reg.get("study.list_lessons").handler({}, ctx).text
    study.set_active(study.find("Физика")["folder"]) if hasattr(study, "set_active") else None
    res = reg.get("study.ask_lesson").handler({"question": "что такое сила"}, ctx)
    assert isinstance(res, ToolResult) and res.text


def test_study_autopilot_stops_when_the_task_is_cancelled():
    import study
    reg = ToolRegistry()
    intent_engine.register_study_tools(reg)
    started = threading.Event()

    def fake_autopilot(topic, n, say):
        started.set()
        for _ in range(100):
            if study.AUTO["cancel"].is_set():
                return {"videos": [], "stopped": True}
            time.sleep(0.02)
        return {"videos": ["v"]}

    q = TaskQueue(workers=1).start()
    with mock.patch.object(study, "autopilot", fake_autopilot), mock.patch.object(study, "autopilot_report", lambda r: "готово"):
        t = q.submit("учу", lambda tctx: reg.get("study.autopilot").handler(
            {"topic": "интегралы"}, intent_engine.ToolContext(plan=intent_engine.IntentPlan(), task=tctx, trace_id="x")))
        assert started.wait(2)
        t0 = time.perf_counter()
        q.cancel(t.id)
        time.sleep(0.3)
    assert q.get(t.id).status == TaskStatus.cancelled and time.perf_counter() - t0 < 1.5
    assert study.AUTO["cancel"].is_set(), "автопилот учёбы получил сигнал остановки"
    q.shutdown()


def test_core_route_uses_the_engine_only_when_enabled():
    import core
    import test_stage36_wayvel_plus as s36
    s36.setup()
    eng = make_engine(plan_json(arguments={"text": "из движка"}))
    sentinel = []
    import gemini_agent
    # Gemini-агент — первый мозг; здесь он «недоступен», и фразу берёт ядро понимания
    with mock.patch.object(intent_engine, "get_engine", lambda: eng), mock.patch.object(core, "emit", lambda e: None), \
            mock.patch.object(gemini_agent, "wanted", lambda t: False):
        core.CONFIG["engine"] = {"enabled": True}
        out = core.route("расскажи мне про интегралы подробно пожалуйста", "ru", "текст", core.CONFIG)
        assert out == "Готово: из движка", out
        core.CONFIG["engine"] = {"enabled": False}
        with mock.patch.object(intent_engine, "handle_for_core", lambda *a: sentinel.append(1)):
            core.route("расскажи мне про интегралы подробно пожалуйста", "ru", "текст", core.CONFIG)
        assert sentinel == [], "выключенный движок не вызывается"
    core.CONFIG["engine"] = {"enabled": False}
    eng.queue.shutdown()


def test_a_broken_engine_falls_back_to_the_classic_path():
    import core
    import test_stage36_wayvel_plus as s36
    s36.setup()
    core.CONFIG["engine"] = {"enabled": True}
    try:
        with mock.patch.object(intent_engine, "handle_for_core", side_effect=RuntimeError("сломался")):
            out = core.route("сколько будет два плюс два", "ru", "текст", core.CONFIG)
        assert isinstance(out, str), "ответ приходит и без движка"
    finally:
        core.CONFIG["engine"] = {"enabled": False}


def test_engine_clarification_survives_core_route_round_trip():
    import core
    import test_stage36_wayvel_plus as s36
    s36.setup()
    eng = make_engine(plan_json(confidence=0.4, arguments={}, missing_slots=["text"], clarifying_question="Что сказать?"),
                      plan_json(arguments={"text": "физика"}))
    import gemini_agent
    # Gemini-агент — первый мозг; здесь он «недоступен», и фразу берёт ядро понимания
    with mock.patch.object(intent_engine, "get_engine", lambda: eng), mock.patch.object(core, "emit", lambda e: None), \
            mock.patch.object(gemini_agent, "wanted", lambda t: False):
        core.CONFIG["engine"] = {"enabled": True}
        try:
            q = core.route("расскажи мне что-нибудь интересное", "ru", "текст", core.CONFIG)
            assert q.startswith("Что сказать?") and eng.has_pending()
            out = core.route("физика", "ru", "текст", core.CONFIG)
            assert out == "Готово: физика", out
        finally:
            core.CONFIG["engine"] = {"enabled": False}
    eng.queue.shutdown()


def test_a_skill_gets_its_own_example_when_the_user_words_it_differently():
    import core
    reg, _ = real_registry()
    sk = next(s for s in core.SKILLS if s.name == "more.memory")
    seen = []
    backend = Fake(plan_json(tool="skill.more.memory", arguments={"text": "Сколько свободно памяти"}, domain="windows_os"))
    eng = IntentEngine(reg, LLMGateway(lambda t: [backend]), TaskQueue(workers=1).start(), fast_rules=[], trace=TraceRecorder())
    with mock.patch.object(sk, "handler", lambda ctx: seen.append(ctx.text) or "Свободно 8 ГБ."):
        r = eng.handle("Сколько свободно памяти", ActiveContext())
    eng.queue.shutdown()
    assert r.text == "Свободно 8 ГБ." and seen and seen[0] != "Сколько свободно памяти", (r.text, seen)


def test_a_skill_that_declines_hands_the_phrase_back_to_the_classic_path():
    import core
    reg, _ = real_registry()
    sk = next(s for s in core.SKILLS if s.name == "weather.now")
    backend = Fake(plan_json(tool="skill.weather.now", arguments={"text": "погода в никуда"}, domain="windows_os"))
    eng = IntentEngine(reg, LLMGateway(lambda t: [backend]), TaskQueue(workers=1).start(), fast_rules=[], trace=TraceRecorder())
    with mock.patch.object(sk, "handler", lambda ctx: None):
        r = eng.handle("погода в никуда", ActiveContext())
    eng.queue.shutdown()
    assert not r.handled and r.mode == "declined" and "Не получилось" not in (r.text or "")


if __name__ == "__main__":
    n = 0
    for name, fn in list(globals().items()):
        if name.startswith("test_") and callable(fn):
            fn()
            print("OK  ", name)
            n += 1
    print(f"stage53: all {n} passed")
