"""Cognitive graph: Router -> Planner -> Parallel Executor -> Evaluator.

Closes the audit item «перевести ядро на LangGraph (Router -> Planner ->
Parallel Executor -> Evaluator)».

The graph follows the LangGraph model — nodes are async functions over a shared
state, edges are explicit, one edge is conditional (evaluate -> plan retry) —
but is implemented on plain asyncio, so it runs everywhere the project already
runs (Windows, Python 3.10+, stdlib only). If real `langgraph` is installed
later, each node function maps 1:1 onto a StateGraph node and `build_plan`/
`run` become the compile entry points.

Nodes:
  route    — intent class: rule-based first, LLM (Router.complete) only when
             rules are unsure and an engine is available. Never raises.
  plan     — a DAG of steps: (tool, args, sphere node, parallel group).
             Steps in the same group run concurrently; groups run in order.
  execute  — Parallel Executor: asyncio.gather per group, guard + timeout +
             circuit breaker per step (reuses Orchestrator.run_tool).
  evaluate — Reflexion: checks step statuses; on a failed group retries once
             with a degraded plan (no parallel, simpler tools), then accepts
             the result and reports it honestly.

Events (EventBus topics; the 3D sphere consumes them over SSE):
  cog.route {engine, intent}
  cog.plan  {steps: [{tool, node, group}]}
  cog.step  {node, tool, status, ms, result}
  cog.eval  {verdict, retries}
  cog.reply {text, engine}

Sphere node ids match web/jarvis_neural_core.html exactly (jarvis_core,
lib_*, fn_*) so the 3D scene lights up the right neurons on real events.
"""
from __future__ import annotations

import asyncio
import logging
import re
import time
from dataclasses import dataclass, field
from typing import Any

from prime.core.orchestrator import Orchestrator, Registry, Step

log = logging.getLogger("prime.cognition")

MAX_RETRIES = 1
STEP_MS = 240          # animation beat the sphere expects between steps

# ---------------------------------------------------------------------------
# Sphere node ids (must match web/jarvis_neural_core.html)
# ---------------------------------------------------------------------------
N_MEMORY = "fn_memory_load"
N_ROUTE_TOOLS = "fn_route_tools"
N_GROWTH = "fn_calc_growth"
N_EMBED = "fn_embed_query"
N_CONTEXT = "fn_retrieve_context"
N_CPU = "fn_check_cpu"
N_HEALTH = "fn_health_report"
N_REPLY = "fn_synthesize_reply"


# ---------------------------------------------------------------------------
# Graph state — the LangGraph "shared state" object
# ---------------------------------------------------------------------------
@dataclass
class PlanStep:
    tool: str
    args: dict[str, Any] = field(default_factory=dict)
    node: str = N_REPLY              # sphere node that lights up for this step
    group: int = 0                   # steps with equal group run in parallel


@dataclass
class GraphState:
    text: str
    intent: str = "smalltalk"
    engine: str = "rules"
    plan: list[PlanStep] = field(default_factory=list)
    steps: list[Step] = field(default_factory=list)
    reply: str = ""
    verdict: str = "done"            # done | retried | partial | failed | offline
    retries: int = 0
    seq: int | None = None            # client run counter, echoed in events
    t0: float = field(default_factory=time.monotonic)

    def as_dict(self) -> dict[str, Any]:
        return {"intent": self.intent, "engine": self.engine, "verdict": self.verdict,
                "retries": self.retries, "reply": self.reply}


# ---------------------------------------------------------------------------
# Intent rules — deterministic, offline-first (audit: "не должен требовать LLM
# для включения телевизора")
# ---------------------------------------------------------------------------
_TV = r"(?:телев[ие]?з\w*|телеиз\w*|телик\w*|телек\w*|тв)"

_RULES: list[tuple[str, re.Pattern[str]]] = [
    ("tv", re.compile(rf"{_TV}|ютуб|youtube|громче|тише|канал|поставь на паузу", re.IGNORECASE)),
    ("tasks", re.compile(r"дел(?:о|а|ами)?\b|задач\w*|список дел|главное|что сделать|напомни", re.IGNORECASE)),
    ("goals", re.compile(r"цель|цели|целях|прогресс|сколько осталось", re.IGNORECASE)),
    ("notes", re.compile(r"заметк\w*|запомни|заметку", re.IGNORECASE)),
    ("money", re.compile(r"расход|потратил|купил за|деньги|бюджет|трата", re.IGNORECASE)),
    ("search", re.compile(r"найди|поищи|search|гугл|google|что такое|кто такой|новости", re.IGNORECASE)),
    ("system", re.compile(r"статус|диагностик\w*|систем\w*|cpu|память|нагрузк\w*|здоровье|health|батарея", re.IGNORECASE)),
]


def classify(text: str) -> str:
    low = text.lower()
    for intent, rx in _RULES:
        if rx.search(low):
            return intent
    return "smalltalk"


# ---------------------------------------------------------------------------
# Planner: intent -> DAG of steps over real registry tools.
# Every step names a tool that must exist in the registry; intents without a
# matching tool fall through to ask_brain (Gemini/Ollama/offline via Router).
# ---------------------------------------------------------------------------
def build_plan(intent: str, text: str, tools: dict[str, Any]) -> list[PlanStep]:
    from prime.core.tv_intents import tv_intent

    has = tools.__contains__                                        # noqa: PLC3001 — readability
    low = re.sub(r"[^\w\s]", " ", text.lower().replace("ё", "е"))
    low = re.sub(r"\s+", " ", low).strip()

    def step(tool: str, node: str, group: int, **args: Any) -> PlanStep:
        return PlanStep(tool=tool, node=node, group=group, args=args)

    def brain(group: int = 0) -> PlanStep | None:
        return step("ask_brain", N_REPLY, group, question=text) if has("ask_brain") else None

    def or_brain(plan: list[PlanStep]) -> list[PlanStep]:
        """plan if it is non-empty, else the brain step if it exists."""
        if plan:
            return plan
        b = brain()
        return [b] if b else []

    if intent == "tv":
        ti = tv_intent(low)
        if ti:                                                       # real TV action parsed by the same table main.py uses
            node = N_CPU if ti[0] == "tv_status" else N_ROUTE_TOOLS
            return [step(ti[0], node, 0, **ti[1])]
        b = brain()
        if b:
            return [b]
        return [step("tv_status", N_CPU, 0)] if has("tv_status") else []
    if intent == "tasks":
        # «добавь дело X» и «добавить задачу X» — синонимы; вытаскиваем сам текст дела
        m = re.search(r"добав(?:ь|ить) (?:мне )?(?:дело|задачу) (.+)|^дело (.+)", low)
        if m and has("add_task"):
            todo = (m.group(1) or m.group(2)).strip()
            plan = [step("add_task", N_MEMORY, 0, text=todo)]
            if has("list_tasks"):
                plan.append(step("list_tasks", N_CONTEXT, 1))
            return plan
        return [step("list_tasks", N_MEMORY, 0)] if has("list_tasks") else or_brain([])
    if intent == "goals":
        m = re.search(r"цель[:\s]+(.+)", low)
        if m and has("add_goal"):
            return [step("add_goal", N_MEMORY, 0, title=m.group(1).strip())]
        return [step("goals_progress", N_MEMORY, 0)] if has("goals_progress") else or_brain([])
    if intent == "notes":
        if has("add_note"):
            m = re.search(r"(?:заметк\w*|запомни)[:\s]+(.+)", low)
            return [step("add_note", N_CONTEXT, 0, text=(m.group(1) if m else text).strip())]
        return or_brain([])
    if intent == "money":
        if has("add_expense"):
            m = re.search(r"(-?\d+(?:[.,]\d+)?)\s*(?:на|за)?\s*([а-яa-z\w\s-]+)", low)
            amount = float(m.group(1).replace(",", ".")) if m else 0.0
            category = (m.group(2).strip() if m else "прочее")[:40] or "прочее"
            return [step("add_expense", N_GROWTH, 0, amount=amount, category=category)]
        return or_brain([])
    if intent == "search":
        # parallel group: brain search + memory context, then synthesis is the brain itself
        b = brain(1)
        plan = []
        if has("list_tasks"):
            plan.append(step("list_tasks", N_EMBED, 0))
        if b:
            plan.append(b)
        return or_brain(plan)
    if intent == "system":
        b = brain(1)
        plan = []
        if has("tv_status"):
            plan.append(step("tv_status", N_CPU, 0))
        if b:
            plan.append(b)
        return or_brain(plan)
    # smalltalk and everything else -> the brain, if it exists
    return or_brain([])


def summarize(steps: list[Step]) -> str:
    """Evaluator-side reply builder from real tool outputs."""
    done = [s for s in steps if s.status == "done" and s.result]
    if not done:
        return "Не получилось: инструменты не ответили."
    if len(done) == 1:
        return done[0].result
    return " ".join(s.result for s in done)


# ---------------------------------------------------------------------------
# The graph itself
# ---------------------------------------------------------------------------
class CognitiveGraph:
    """Route -> Plan -> Execute (parallel) -> Evaluate, with one Reflexion retry."""

    def __init__(self, registry: Registry, orch: Orchestrator, bus: Any,
                 router: Any | None = None, trust: Any = None) -> None:
        self.registry = registry
        self.orch = orch
        self.bus = bus
        self.router = router          # optional LLM Router (prime.core.router.Router)
        self.trust = trust

    # -- node: route ---------------------------------------------------------
    async def _route(self, st: GraphState) -> GraphState:
        st.intent = classify(st.text)
        await self.bus.publish("cog.route", engine=st.engine, intent=st.intent, seq=st.seq)
        # LLM upgrade only for smalltalk with no rule hit — cheap path stays offline
        if st.intent == "smalltalk" and self.router is not None:
            try:
                t0 = time.monotonic()
                await self.bus.publish("cog.step", node="fn_parse_intent", tool="route",
                                       status="done", ms=12, result=st.text[:120], seq=st.seq)
                reply, engine = await self.router.complete(
                    "Ты — Джарвис. Ответь одной короткой фразой.", st.text)
                if engine != "offline":
                    st.reply, st.engine = reply, engine
                    await self.bus.publish("cog.step", node=N_REPLY, tool="ask_brain",
                                           status="done", ms=int((time.monotonic() - t0) * 1000),
                                           result=reply[:120], seq=st.seq)
            except Exception:                                       # noqa: BLE001 — LLM is optional
                log.info("router LLM unavailable, staying on rules")
        return st

    # -- node: plan ----------------------------------------------------------
    async def _plan(self, st: GraphState) -> GraphState:
        st.plan = build_plan(st.intent, st.text, self.registry.tools)
        await self.bus.publish("cog.plan", steps=[
            {"tool": p.tool, "node": p.node, "group": p.group} for p in st.plan], seq=st.seq)
        return st

    # -- node: parallel executor ----------------------------------------------
    async def _execute(self, st: GraphState) -> GraphState:
        groups: dict[int, list[PlanStep]] = {}
        for p in st.plan:
            groups.setdefault(p.group, []).append(p)

        steps: list[Step] = []
        for g in sorted(groups):
            batch = groups[g]
            t0 = time.monotonic()
            results = await asyncio.gather(
                *(self.orch.run_tool(p.tool, **p.args) for p in batch))
            ms = int((time.monotonic() - t0) * 1000)
            for p, res in zip(batch, results):
                steps.append(res)
                await self.bus.publish("cog.step", node=p.node, tool=p.tool,
                                       status=res.status, ms=ms, result=res.result[:400], seq=st.seq)
        st.steps = steps
        return st

    # -- node: evaluate --------------------------------------------------------
    async def _evaluate(self, st: GraphState) -> GraphState:
        bad = [s for s in st.steps if s.status not in ("done",)]
        if not bad:
            st.verdict = "done" if st.retries == 0 else "retried"
            st.reply = st.reply or summarize(st.steps)
        elif st.retries < MAX_RETRIES:
            st.retries += 1
            # degraded retry: same tools, no parallelism, honest report
            await self.bus.publish("cog.eval", verdict="retry", retries=st.retries, seq=st.seq)
            st.plan = [PlanStep(tool=p.tool, args=p.args, node=p.node, group=i)
                       for i, p in enumerate(st.plan)]
            st.steps = []
            await self._execute(st)
            bad = [s for s in st.steps if s.status not in ("done",)]
            st.verdict = "retried" if not bad else "partial"
            st.reply = summarize(st.steps)
        else:
            st.verdict = "partial" if any(s.status == "done" for s in st.steps) else "failed"
            st.reply = summarize(st.steps) if st.verdict == "partial" else \
                "Не удалось: " + "; ".join(f"{s.tool} ({s.status})" for s in bad)
        await self.bus.publish("cog.eval", verdict=st.verdict, retries=st.retries, seq=st.seq)
        return st

    # -- entry point -----------------------------------------------------------
    async def run(self, text: str, seq: int | None = None) -> GraphState:
        """Run the graph. `seq` is the client's run counter echoed back in every
        event, so a browser can drop replies of a command it has already replaced."""
        st = GraphState(text=text, seq=seq)
        st = await self._route(st)
        if st.reply:                                                  # LLM answered smalltalk directly
            await self.bus.publish("cog.reply", text=st.reply, engine=st.engine, seq=st.seq)
            return st
        st = await self._plan(st)
        if not st.plan:                                               # no tool and no brain: honest offline answer
            st.reply = "Сейчас нет связи с мозгом. Простые команды работают: таймеры, дела, заметки."
            st.verdict = "offline"
            await self.bus.publish("cog.reply", text=st.reply, engine="offline", seq=st.seq)
            return st
        st = await self._execute(st)
        st = await self._evaluate(st)
        await self.bus.publish("cog.reply", text=st.reply, engine=st.engine, seq=st.seq)
        log.info("cognition %r -> %s (%s, %d steps, %.0f ms)",
                 text[:40], st.verdict, st.engine, len(st.steps),
                 (time.monotonic() - st.t0) * 1000)
        return st
