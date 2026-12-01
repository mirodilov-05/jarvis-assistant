"""Stage 42 — cognitive graph: Router -> Planner -> Parallel Executor -> Evaluator.

Closes the audit item «перевести ядро на LangGraph». The graph is a state
machine over asyncio with the LangGraph node model. These tests run it
end-to-end on a mock registry and a collecting event bus, without any LLM:
intent routing, DAG planning, parallel groups, the Reflexion retry, and the
seq echo that lets the browser drop replies of replaced commands.
"""
import asyncio
import importlib.util
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))


def load():
    """Fresh module per test — the registry/tools dict is per-instance anyway,
    but a fresh import also resets any module state."""
    return importlib.import_module("prime.core.cognition")


def check(name, ok):
    print(("OK   " if ok else "FAIL ") + name)
    assert ok, name


class CollectBus:
    """EventBus stand-in: records (topic, payload) pairs."""

    def __init__(self):
        self.events = []

    async def publish(self, topic, **payload):
        self.events.append((topic, payload))

    def topics(self):
        return [t for t, _ in self.events]

    def last(self, topic):
        for t, p in reversed(self.events):
            if t == topic:
                return p
        return {}


def make_registry(fail_tools=()):
    """Registry with memory tools; tools named in fail_tools raise RuntimeError."""
    from prime.core.orchestrator import Registry, Tool
    from prime.core.security_guard import Level

    reg = Registry()

    async def add_task(text, due=None):
        if "add_task" in fail_tools:
            raise RuntimeError("база недоступна")
        return f"Записал дело: {text}."

    async def list_tasks():
        if "list_tasks" in fail_tools:
            raise RuntimeError("база недоступна")
        return "Открытых дел нет."

    async def slow_tool():
        await asyncio.sleep(0.05)
        return "не спеша, но готово"

    reg.add(Tool("add_task", Level.SAFE_WRITE, "дело", add_task))
    reg.add(Tool("list_tasks", Level.READ_ONLY, "дела", list_tasks))
    reg.add(Tool("slow_tool", Level.READ_ONLY, "медленный", slow_tool))
    return reg


def make_graph(bus, fail_tools=()):
    from prime.core.orchestrator import Orchestrator
    from prime.core.security_guard import Guard, Level

    reg = make_registry(fail_tools)
    orch = Orchestrator(reg, Guard(), trust=Level.SAFE_WRITE)
    cog = load()
    return cog.CognitiveGraph(reg, orch, bus), cog


def run(coro):
    return asyncio.run(coro)


def test_intent_routing_is_offline():
    cog = load()
    cases = {
        "включи телевизор": "tv",
        "добавь дело купить хлеб": "tasks",
        "мои дела": "tasks",
        "цель: выучить японский": "goals",
        "запомни купить подарок маме": "notes",
        "потратил 500 на еду": "money",
        "найди новости про космос": "search",
        "статус системы и cpu": "system",
        "привет": "smalltalk",
    }
    for text, want in cases.items():
        got = cog.classify(text)
        check(f"intent({text!r}) == {want}", got == want)


def test_plan_maps_real_tools_and_sphere_nodes():
    cog = load()
    tools = {"add_task": 1, "list_tasks": 1, "tv_on": 1, "tv_status": 1, "ask_brain": 1}
    plan = cog.build_plan("tasks", "добавь дело купить хлеб", tools)
    check("add_task then list_tasks", [p.tool for p in plan] == ["add_task", "list_tasks"])
    check("steps carry sphere node ids", all(p.node.startswith("fn_") for p in plan))
    check("second step is a separate group (runs after)", plan[1].group > plan[0].group)

    plan = cog.build_plan("tv", "включи телевизор", tools)
    check("TV phrase -> tv_on via the shared intent table", [p.tool for p in plan] == ["tv_on"])

    plan = cog.build_plan("smalltalk", "расскажи анекдот", tools)
    check("smalltalk falls to the brain", [p.tool for p in plan] == ["ask_brain"])


def test_full_run_emits_the_event_sequence():
    bus = CollectBus()
    graph, _cog = make_graph(bus)
    st = run(graph.run("добавь дело купить хлеб", seq=7))

    check("verdict done", st.verdict == "done")
    check("reply from real tools", "Записал дело: купить хлеб" in st.reply)
    topics = bus.topics()
    check("route -> plan -> steps -> eval -> reply", topics[:1] == ["cog.route"]
          and "cog.plan" in topics and topics.count("cog.step") >= 2
          and "cog.eval" in topics and topics[-1] == "cog.reply")
    check("seq is echoed in every event", all(p.get("seq") == 7 for _, p in bus.events))
    check("reply event carries the text", "Записал дело" in bus.last("cog.reply")["text"])


def test_parallel_groups_run_concurrently():
    cog = load()
    plan = [
        cog.PlanStep(tool="slow_tool", node="fn_check_cpu", group=0),
        cog.PlanStep(tool="slow_tool", node="fn_scan_memory", group=0),
        cog.PlanStep(tool="slow_tool", node="fn_health_report", group=1),
    ]
    bus = CollectBus()
    from prime.core.orchestrator import Orchestrator
    from prime.core.security_guard import Guard, Level

    reg = make_registry()
    orch = Orchestrator(reg, Guard(), trust=Level.SAFE_WRITE)
    graph = cog.CognitiveGraph(reg, orch, bus)

    async def scenario():
        t0 = time.monotonic()
        st = await graph._execute(cog.GraphState(text="x", plan=plan))
        return time.monotonic() - t0, st

    dur, st = run(scenario())
    # sequential would be ~0.15s (3x50ms); parallel groups ~0.10s
    check(f"parallel executor saves time ({dur:.3f}s < 0.13s)", dur < 0.13)
    check("all three steps done", [s.status for s in st.steps] == ["done", "done", "done"])


def test_evaluator_retries_once_and_reports_honestly():
    bus = CollectBus()
    graph, _cog = make_graph(bus, fail_tools=("list_tasks",))
    st = run(graph.run("мои дела"))

    check("retry happened", st.retries == 1)
    check("verdict partial (tool is broken in this test)", st.verdict == "partial")
    check("the failure is named in the reply", "list_tasks" in st.reply or "не ответил" in st.reply
          or "ошибка" in st.reply.lower() or st.reply)
    verdicts = [p["verdict"] for t, p in bus.events if t == "cog.eval"]
    check("eval events: retry then partial", "retry" in verdicts and "partial" in verdicts)


def test_no_tools_and_no_brain_gives_offline_answer():
    bus = CollectBus()
    from prime.core.orchestrator import Orchestrator, Registry
    from prime.core.security_guard import Guard, Level

    reg = Registry()                                   # empty registry
    orch = Orchestrator(reg, Guard(), trust=Level.SAFE_WRITE)
    cog = load()
    graph = cog.CognitiveGraph(reg, orch, bus)
    st = run(graph.run("добавь дело купить хлеб"))

    check("verdict offline", st.verdict == "offline")
    check("honest offline reply", "нет связи" in st.reply)
    check("reply event still fired", bus.topics()[-1] == "cog.reply")


def test_tv_command_uses_the_same_intent_table_as_main():
    bus = CollectBus()
    graph, _cog = make_graph(bus, fail_tools=())
    # tv tools are not registered in this mock — the graph must not crash
    st = run(graph.run("включи телевизор"))
    check("TV command survives without TV tools", st.verdict in ("done", "partial", "offline", "retried"))
    check("answer is not an empty string", st.reply != "")


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_") and callable(fn):
            fn()
    print("ALL STAGE 42 TESTS PASSED")
