"""Stage 52 (Sprint 1): быстрая команда, уточнение при сомнении, fallback при 429, AutoVerifier, «Стоп», политика.

Запуск: `pytest prime/tests/test_stage52_engine.py` или `python prime/tests/test_stage52_engine.py` (без pytest).
Сети нет: провайдеры — поддельные бэкенды со сценарием ответов.
"""
import json
import sys
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from cognition.intent_engine import (AutoVerifier, IntentEngine, Policy, Tool, ToolRegistry, ToolResult,  # noqa: E402
                                     TraceRecorder, default_fast_rules, extract_json)
from cognition.llm_gateway import (AllProvidersFailed, LLMGateway, ProviderError, RateLimited, Tier,  # noqa: E402
                                   parse_retry_after)
from cognition.schemas import (AccessLevel, ActiveContext, ApprovalRequest, Domain, IntentPlan, RiskLevel,  # noqa: E402
                               Stage, TaskStatus)
from cognition.task_queue import TaskQueue  # noqa: E402


# --------------------------------------------------------------------------- подделки

class Script:
    """Бэкенд со сценарием: каждый вызов берёт следующий элемент (строка = ответ, исключение = сбой)."""
    is_local = False

    def __init__(self, name, model, *steps, local=False):
        self.name, self.model, self.steps, self.is_local = name, model, list(steps), local
        self.calls = []

    def call(self, messages, tools, max_tokens, temperature, timeout, json_mode):
        self.calls.append([dict(m) for m in messages])
        step = self.steps.pop(0) if len(self.steps) > 1 else self.steps[0]
        if isinstance(step, Exception):
            raise step
        return step, []


class Clock:
    def __init__(self):
        self.t = 100.0
        self.slept = []

    def __call__(self):
        return self.t

    def sleep(self, s):
        self.slept.append(s)
        self.t += s


def gateway(*backends, clock=None, **kw):
    clock = clock or Clock()
    return LLMGateway(lambda tier: list(backends), clock=clock, sleep=clock.sleep, **kw), clock


def plan_json(**kw):
    base = {"goal": "цель", "domain": "study", "risk_level": "safe", "confidence": 0.95, "tool": "t.echo",
            "arguments": {"text": "привет"}, "missing_slots": [], "clarifying_question": None, "options": [], "reply": None}
    base.update(kw)
    return json.dumps(base, ensure_ascii=False)


def echo_tool(calls, **kw):
    def handler(args, ctx):
        calls.append(dict(args))
        return ToolResult(True, "Готово: " + args.get("text", ""))
    return Tool("t.echo", Domain.study, "эхо-инструмент для тестов", handler,
                params={"properties": {"text": {"type": "string"}}, "required": ["text"]}, **kw)


def make_engine(llm_steps=(), tools=(), rules=None, access=AccessLevel.confirm, **kw):
    reg = ToolRegistry()
    for t in tools:
        reg.register(t)
    backend = Script("fake", "m1", *llm_steps) if llm_steps else Script("fake", "m1", ProviderError("нет ИИ"))
    gw, _ = gateway(backend)
    q = TaskQueue(workers=2).start()
    eng = IntentEngine(reg, gw, q, fast_rules=rules, policy=Policy(access), trace=TraceRecorder(), **kw)
    return eng, backend, q


# --------------------------------------------------------------------------- 1. быстрая команда

def test_fast_command_runs_without_the_llm_and_in_under_50ms():
    calls = []
    tool = Tool("skill.system.volume_up", Domain.windows_os, "громче", lambda a, c: (calls.append(a), ToolResult(True, "Громче."))[1],
                params={"properties": {"text": {"type": "string"}}, "required": ["text"]})
    eng, backend, q = make_engine(tools=[tool], rules=default_fast_rules())
    t0 = time.perf_counter()
    r = eng.handle("Джарвис, громче!", ActiveContext())
    ms = (time.perf_counter() - t0) * 1000
    assert r.handled and r.mode == "fast" and r.text == "Громче." and calls == [{"text": "сделай громче"}]
    assert backend.calls == [], "быстрая команда не должна обращаться к ИИ"
    assert ms < 50, f"{ms:.1f} мс"
    assert r.plan.source == "fast" and r.plan.confidence == 1.0
    q.shutdown()


def test_unknown_phrase_goes_to_the_resolver_not_to_a_fast_rule():
    calls = []
    eng, backend, q = make_engine([plan_json(arguments={"text": "про интегралы"})], [echo_tool(calls)], rules=default_fast_rules())
    r = eng.handle("расскажи про интегралы", ActiveContext())
    assert r.mode == "inline" and r.text == "Готово: про интегралы" and len(backend.calls) == 1 and calls
    q.shutdown()


# --------------------------------------------------------------------------- 2. уточнение

def test_low_confidence_asks_one_question_and_does_not_act():
    calls = []
    eng, backend, q = make_engine([plan_json(confidence=0.5, clarifying_question="Какой урок открыть?", options=["Физика", "Химия"])],
                                  [echo_tool(calls)])
    r = eng.handle("открой урок", ActiveContext())
    assert r.needs_input and r.mode == "clarify" and r.text == "Какой урок открыть?" and r.options == ["Физика", "Химия"]
    assert calls == [], "при сомнении действие не выполняется"
    assert eng.has_pending()
    q.shutdown()


def test_missing_required_slot_is_asked_even_if_the_model_is_confident():
    calls = []
    eng, backend, q = make_engine([plan_json(arguments={})], [echo_tool(calls)])
    r = eng.handle("скажи что-нибудь", ActiveContext())
    assert r.needs_input and "text" in r.text and calls == []
    q.shutdown()


def test_the_answer_to_the_question_completes_the_plan():
    calls = []
    eng, backend, q = make_engine([plan_json(confidence=0.4, arguments={}, missing_slots=["text"], clarifying_question="Что сказать?"),
                                   plan_json(confidence=0.9, arguments={"text": "физика"})], [echo_tool(calls)])
    eng.handle("скажи", ActiveContext())
    r = eng.handle("физика", ActiveContext())
    assert r.mode == "inline" and calls == [{"text": "физика"}] and r.plan.source == "clarified"
    prompt = backend.calls[1][-1]["content"]
    assert "Что сказать?" in prompt and "физика" in prompt and "скажи" in prompt, "ответ уточняется в контексте вопроса"
    assert not eng.has_pending()
    q.shutdown()


def test_chat_goes_back_to_the_classic_path_when_there_is_no_reply():
    eng, backend, q = make_engine([plan_json(domain="chat", tool=None, reply=None)], [echo_tool([])])
    assert not eng.handle("как дела", ActiveContext()).handled
    eng2, _, q2 = make_engine([plan_json(domain="chat", tool=None, reply="Отлично, сэр.")], [echo_tool([])])
    assert eng2.handle("как дела", ActiveContext()).text == "Отлично, сэр."
    q.shutdown()
    q2.shutdown()


# --------------------------------------------------------------------------- 3. fallback при 429

def test_429_switches_to_the_next_provider_with_the_same_context():
    a = Script("groq", "big", RateLimited("tpm", retry_after=10.0))
    b = Script("gemini", "flash", "ответ от запасного")
    gw, clock = gateway(a, b)
    msgs = [{"role": "system", "content": "S"}, {"role": "user", "content": "вопрос"}]
    res = gw.chat(msgs, Tier.smart)
    assert res.text == "ответ от запасного" and res.provider == "gemini" and res.fallback_used
    assert [x.status for x in res.attempts] == ["429", "200"]
    assert a.calls[0] == b.calls[0] == msgs, "контекст не теряется при переключении"
    assert gw.stats["rate_limits"] == 1 and "groq/big" in gw.cooldowns()


def test_a_cooling_model_is_skipped_until_its_time_is_up():
    a = Script("groq", "big", RateLimited("tpm", retry_after=10.0), "снова я")
    b = Script("gemini", "flash", "запасной")
    gw, clock = gateway(a, b)
    gw.chat([{"role": "user", "content": "1"}])
    gw.chat([{"role": "user", "content": "2"}])
    assert len(a.calls) == 1 and len(b.calls) == 2, "пока groq остывает, к нему не ходим"
    clock.t += 11
    assert gw.chat([{"role": "user", "content": "3"}]).provider == "groq", "после остывания он снова первый"


def test_timeouts_and_server_errors_also_fall_back():
    gw, _ = gateway(Script("groq", "x", ProviderError("TimeoutError", cooldown=5)), Script("deepseek", "y", ProviderError("HTTP 503")),
                    Script("ollama", "qwen", "локальный ответ", local=True))
    res = gw.chat([{"role": "user", "content": "привет"}])
    assert res.provider == "ollama" and len(res.attempts) == 3


def test_everything_down_raises_a_clear_error():
    gw, _ = gateway(Script("groq", "x", RateLimited("a", 90)), Script("gemini", "y", ProviderError("HTTP 500", cooldown=60)), max_wait=1)
    try:
        gw.chat([{"role": "user", "content": "привет"}])
        raise AssertionError("должно было упасть")
    except AllProvidersFailed as e:
        assert len(e.attempts) == 2 and "groq/x" in str(e)
    assert gw.stats["failures"] == 1


def test_a_short_cooldown_is_waited_out_once_instead_of_failing():
    a = Script("groq", "big", RateLimited("tpm", retry_after=2.0), "после паузы")
    gw, clock = gateway(a, max_wait=4)
    res = gw.chat([{"role": "user", "content": "x"}])
    assert res.text == "после паузы" and clock.slept and clock.slept[0] <= 3


def test_retry_after_is_read_from_the_headers_and_from_groq_messages():
    assert parse_retry_after("", {"Retry-After": "7"}) > 7
    assert 8.5 < parse_retry_after("Please try again in 8.4075s. Need more tokens?") < 9.5
    assert parse_retry_after("try again in 205.7ms") < 1.5
    assert parse_retry_after("что-то другое") == 20.3


def test_the_resolver_survives_the_gateway_going_down_via_offline_rules():
    eng, backend, q = make_engine([ProviderError("нет")], [echo_tool([])], offline=lambda t: "таймер на 5 минут поставлен")
    r = eng.handle("поставь что-нибудь странное", ActiveContext())
    assert r.handled and r.mode == "offline" and "таймер" in r.text
    eng2, _, q2 = make_engine([ProviderError("нет")], [echo_tool([])])
    assert not eng2.handle("поставь что-нибудь странное", ActiveContext()).handled
    q.shutdown()
    q2.shutdown()


# --------------------------------------------------------------------------- 4. AutoVerifier

def test_verifier_catches_a_missing_file_and_the_engine_corrects_it(tmp_path=None):
    import tempfile
    d = Path(tempfile.mkdtemp())
    made = []

    def handler(args, ctx):
        p = d / args["name"]
        if args["name"].endswith(".md"):                    # правильное имя — файл создаётся
            p.write_text("конспект", encoding="utf-8")
            made.append(p)
        return ToolResult(True, "Конспект записан.", artifacts=[str(p)])

    tool = Tool("t.note", Domain.files, "создать файл конспекта", handler,
                params={"properties": {"name": {"type": "string"}}, "required": ["name"]})
    eng, backend, q = make_engine([plan_json(tool="t.note", arguments={"name": "plan.txt"}),
                                   json.dumps({"arguments": {"name": "plan.md"}})], [tool])
    r = eng.handle("запиши конспект в файл", ActiveContext())
    assert r.verification.ok and made and r.text == "Конспект записан."
    stages = [e.stage for e in eng.trace.for_trace(r.trace_id)]
    assert stages.count(Stage.tool) == 2 and stages.count(Stage.verify) == 2, "первая попытка не прошла проверку, вторая прошла"
    assert eng.trace.for_trace(r.trace_id)[-1].stage == Stage.result
    q.shutdown()


def test_when_the_fix_does_not_help_the_user_gets_the_honest_reason():
    d = Path(__import__("tempfile").mkdtemp())
    tool = Tool("t.file", Domain.files, "создать файл", lambda a, c: ToolResult(True, "ok", artifacts=[str(d / "нет.txt")]),
                params={"properties": {"name": {"type": "string"}}, "required": ["name"]})
    eng, backend, q = make_engine([plan_json(tool="t.file", arguments={"name": "a"}), json.dumps({"arguments": {"name": "b"}})], [tool],
                                  max_fix_iterations=3)
    r = eng.handle("создай файл", ActiveContext())
    assert not r.verification.ok and "Не получилось" in r.text and "не создан или пуст" in r.text
    assert eng.trace.for_trace(r.trace_id)[-1].ok is False
    q.shutdown()


def test_verifier_checks_language_empty_answers_and_exceptions():
    v = AutoVerifier()
    tool = echo_tool([], expects_text=True)
    plan = IntentPlan(goal="g", active_context=ActiveContext(lang="ru"))
    assert v.verify(tool, {}, ToolResult(True, "Это нормальный ответ на русском языке, всё хорошо."), plan).ok
    assert not v.verify(tool, {}, ToolResult(True, ""), plan).ok
    english = "This answer is written entirely in English and should be flagged for a Russian user."
    bad = v.verify(tool, {}, ToolResult(True, english), plan)
    assert not bad.ok and "язык" in bad.verdict
    assert v.verify(tool, {}, ToolResult(True, english), IntentPlan(goal="g", active_context=ActiveContext(lang="en"))).ok
    boom = Tool("t.x", Domain.chat, "x", lambda a, c: None, verify=lambda a, r, p: 1 / 0)
    assert not v.verify(boom, {}, ToolResult(True, "ok"), plan).ok, "упавшая проверка не считается успехом"


def test_a_crashing_tool_becomes_a_result_not_a_crash():
    def boom(args, ctx):
        raise RuntimeError("диск недоступен")
    eng, backend, q = make_engine([plan_json(tool="t.boom", arguments={}), json.dumps({"arguments": None})],
                                  [Tool("t.boom", Domain.files, "падает", boom)])
    r = eng.handle("сделай что-то", ActiveContext())
    assert r.handled and "диск недоступен" in r.text
    q.shutdown()


# --------------------------------------------------------------------------- 5. «Стоп» и очередь

def test_stop_cancels_a_running_task_instantly_and_frees_the_worker():
    q = TaskQueue(workers=1).start()
    started, finished, events = threading.Event(), threading.Event(), []
    q.subscribe(events.append)

    def long(ctx):
        started.set()
        try:
            for i in range(1000):
                ctx.progress(i % 100, "работаю")
                ctx.wait(0.05)
        finally:
            finished.set()

    t = q.submit("долгая", long)
    assert started.wait(2)
    t0 = time.perf_counter()
    assert q.cancel(t.id)
    assert q.get(t.id).status == TaskStatus.cancelled and (time.perf_counter() - t0) < 0.1, "статус меняется мгновенно"
    assert finished.wait(1), "рабочий поток действительно прервался"
    nxt = q.submit("следующая", lambda ctx: "готово")
    assert q.wait_for(nxt.id, 2).status == TaskStatus.done, "воркер свободен и берёт следующую задачу"
    assert any(e["type"] == "task" and e["task"]["status"] == "cancelled" for e in events), "3D UI получает событие"
    assert q.get(t.id).status == TaskStatus.cancelled, "результат отменённой задачи не затирает статус"
    q.shutdown()


def test_stop_removes_a_queued_task_and_cancel_all_stops_everything():
    q = TaskQueue(workers=1).start()
    gate = threading.Event()
    first = q.submit("занимает воркер", lambda ctx: ctx.wait(5))
    time.sleep(0.1)
    ran = []
    second = q.submit("в очереди", lambda ctx: ran.append(1))
    assert q.get(second.id).status == TaskStatus.queued
    assert q.cancel_all() == 2
    time.sleep(0.2)
    assert ran == [] and q.get(second.id).status == TaskStatus.cancelled and q.get(first.id).status == TaskStatus.cancelled
    assert q.cancel(first.id) is False, "повторная отмена ничего не делает"
    gate.set()
    q.shutdown()


def test_progress_status_and_failure_are_reported():
    q = TaskQueue(workers=1).start()
    seen = []
    q.subscribe(lambda e: seen.append((e["task"]["status"], e["task"]["progress"])) if e["type"] == "task" else None)

    def work(ctx):
        ctx.progress(30, "треть")
        ctx.progress(70)
        return "итог"

    t = q.wait_for(q.submit("w", work).id, 2)
    assert t.status == TaskStatus.done and t.progress == 100 and t.result == "итог"
    assert ("queued", 0) in seen and ("running", 30) in seen and ("running", 70) in seen and ("done", 100) in seen
    bad = q.wait_for(q.submit("bad", lambda ctx: 1 / 0).id, 2)
    assert bad.status == TaskStatus.failed and "ZeroDivisionError" in bad.error
    slow = q.wait_for(q.submit("slow", lambda ctx: ctx.wait(5), timeout=0.2).id, 2)
    assert slow.status == TaskStatus.failed and "время" in slow.error
    q.shutdown()


def test_stop_during_an_approval_wait_releases_the_task():
    q = TaskQueue(workers=1).start()
    req = ApprovalRequest(title="Удалить файл", preview={"файл": "a.txt"})
    out = []

    def job(ctx):
        out.append(ctx.require_approval(req))

    t = q.submit("с подтверждением", job)
    time.sleep(0.2)
    assert q.get(t.id).status == TaskStatus.waiting_approval and q.pending_approvals()[0].id == req.id
    q.cancel(t.id)
    time.sleep(0.2)
    assert q.get(t.id).status == TaskStatus.cancelled and not q.pending_approvals()
    q.shutdown()


# --------------------------------------------------------------------------- 6. политика и подтверждения

def test_forbidden_requests_are_refused_at_every_access_level():
    for level in (AccessLevel.read_only, AccessLevel.confirm, AccessLevel.autopilot):
        calls = []
        eng, backend, q = make_engine([plan_json(arguments={"text": "переведи 500 долларов на карту"})], [echo_tool(calls)], access=level)
        r = eng.handle("переведи 500 долларов маме", ActiveContext())
        assert r.mode == "denied" and "деньги" in r.text and calls == [], level
        r2 = eng.handle("сдай итоговый тест за меня", ActiveContext())
        assert r2.mode == "denied" and calls == []
        q.shutdown()


def test_read_only_blocks_anything_that_changes_the_world():
    calls = []
    eng, _, q = make_engine([plan_json()], [echo_tool(calls, side_effects=True)], access=AccessLevel.read_only)
    r = eng.handle("измени что-нибудь", ActiveContext())
    assert r.mode == "denied" and "только чтение" in r.text and calls == []
    q.shutdown()


def test_dangerous_tools_wait_for_approval_and_run_only_after_yes():
    calls, rolled = [], []
    tool = echo_tool(calls, side_effects=True, always_confirm=True, rollback=lambda a: (rolled.append(a), "бэкап-1")[1],
                     preview=lambda a: {"удалить": a["text"]})
    eng, _, q = make_engine([plan_json(risk_level="confirm_required", arguments={"text": "старые файлы"})], [tool], access=AccessLevel.autopilot)
    r = eng.handle("удали старые файлы", ActiveContext())
    assert r.mode == "approval" and r.approval.preview == {"удалить": "старые файлы"} and r.approval.rollback == "бэкап-1" and rolled
    time.sleep(0.2)
    assert calls == [] and q.get(r.task_id).status == TaskStatus.waiting_approval
    assert eng.approve(r.approval.id)
    t = q.wait_for(r.task_id, 2)
    assert t.status == TaskStatus.done and calls == [{"text": "старые файлы"}] and "Готово" in t.result
    q.shutdown()


def test_denied_or_stopped_approval_never_runs_the_tool():
    calls = []
    tool = echo_tool(calls, side_effects=True, always_confirm=True)
    eng, _, q = make_engine([plan_json(risk_level="confirm_required")] * 2, [tool])
    r = eng.handle("отправь сообщение", ActiveContext())
    time.sleep(0.1)
    eng.deny(r.approval.id)
    t = q.wait_for(r.task_id, 2)
    assert t.status == TaskStatus.done and "не делаю" in t.result.lower() and calls == []
    r2 = eng.handle("отправь сообщение", ActiveContext())
    time.sleep(0.1)
    assert eng.stop(r2.task_id) == 1
    assert q.get(r2.task_id).status == TaskStatus.cancelled and calls == []
    q.shutdown()


def test_failed_backup_cancels_the_dangerous_action():
    calls = []

    def no_backup(a):
        raise OSError("нет места")
    eng, _, q = make_engine([plan_json(risk_level="confirm_required")], [echo_tool(calls, side_effects=True, always_confirm=True, rollback=no_backup)])
    r = eng.handle("удали всё", ActiveContext())
    assert r.mode == "denied" and "резервную копию" in r.text and calls == [] and not q.active()
    q.shutdown()


def test_long_running_tools_go_through_the_queue_and_can_be_stopped():
    started = threading.Event()

    def long(args, ctx):
        started.set()
        for _ in range(200):
            ctx.check_cancel()
            ctx.task.wait(0.05)
        return ToolResult(True, "всё сделано")
    tool = Tool("t.long", Domain.study, "долгая учёба", long, long_running=True)
    said = []
    eng, _, q = make_engine([plan_json(tool="t.long", arguments={})], [tool], notify=lambda t, l: said.append(t))
    r = eng.handle("изучи тему", ActiveContext())
    assert r.mode == "task" and "Стоп" in r.text
    assert started.wait(2)
    assert eng.stop(r.task_id) == 1
    time.sleep(0.3)
    assert q.get(r.task_id).status == TaskStatus.cancelled and said == [], "остановленная задача ничего не озвучивает"
    q.shutdown()


# --------------------------------------------------------------------------- схемы и мелочи

def test_schemas_clip_and_default_safely():
    p = IntentPlan(confidence=7, domain="ерунда", risk_level="непонятно", missing_slots="время", options=None, arguments="x")
    assert p.confidence == 1.0 and p.domain == Domain.chat and p.risk_level == RiskLevel.confirm_required
    assert p.missing_slots == ["время"] and p.options == [] and p.arguments == {} and p.needs_clarification
    assert IntentPlan(confidence="плохо").confidence == 0.0
    dumped = IntentPlan(goal="g", tool="t").model_dump(mode="json")
    assert dumped["domain"] == "chat" and json.dumps(dumped)


def test_tool_arguments_are_validated_and_coerced():
    t = Tool("t", Domain.chat, "d", lambda a, c: None, params={"properties": {
        "n": {"type": "integer"}, "mode": {"type": "string", "enum": ["a", "b"]}, "flag": {"type": "boolean"}}, "required": ["n"]})
    assert t.validate({"n": "5", "flag": "да", "лишнее": 1}) == ({"n": 5, "flag": True}, [], [])
    assert t.validate({})[1] == ["n"] and t.validate({"n": 1, "mode": "z"})[2]
    assert t.validate({"n": "abc"})[2]


def test_json_is_extracted_from_messy_model_output():
    assert extract_json('Вот план:\n```json\n{"a": 1}\n```\nГотово') == {"a": 1}
    assert extract_json('<think>…</think>{"a": [1, 2]}') == {"a": [1, 2]}
    assert extract_json("просто текст") is None and extract_json("") is None


def test_invalid_resolver_json_is_repaired_once():
    calls = []
    eng, backend, q = make_engine(["это не json", plan_json(arguments={"text": "ок"})], [echo_tool(calls)])
    r = eng.handle("сделай", ActiveContext())
    assert r.text == "Готово: ок" and len(backend.calls) == 2
    assert "валидный JSON" in backend.calls[1][-1]["content"]
    q.shutdown()


def test_preferences_reach_the_prompt():
    from cognition.intent_engine import Preferences
    pr = Preferences()
    pr.add("dont", "не открывать YouTube во время урока")
    pr.add("do", "отвечать коротко")
    pr.add("do", "отвечать коротко")
    assert pr.as_text().count("отвечать коротко") == 1
    eng, backend, q = make_engine([plan_json()], [echo_tool([])], prefs=pr)
    eng.handle("скажи что-то", ActiveContext(window_title="Chrome", lang="ru"))
    sys_prompt = backend.calls[0][0]["content"]
    assert "не открывать YouTube" in sys_prompt and "Chrome" in sys_prompt and "t.echo" in sys_prompt
    q.shutdown()


def test_forbidden_text_is_refused_before_the_model_and_the_classic_path_see_it():
    eng, backend, q = make_engine([plan_json(domain="chat", tool=None, reply="ок")], [echo_tool([])])
    r = eng.handle("переведи 500 долларов маме", ActiveContext())
    assert r.handled and r.mode == "denied" and backend.calls == [], "модель даже не вызывалась"
    assert eng.dry_run("сдай итоговый тест за меня")["verdict"] == "deny_forbidden"
    assert eng.handle("расскажи про интегралы", ActiveContext()).handled
    q.shutdown()


def test_skill_tools_get_the_users_phrase_when_the_model_names_the_argument_wrongly():
    got = []
    tool = Tool("skill.study.x", Domain.study, "навык", lambda a, c: (got.append(a), ToolResult(True, "ok"))[1],
                params={"properties": {"text": {"type": "string"}}, "required": ["text"]})
    eng, backend, q = make_engine([plan_json(tool="skill.study.x", arguments={"topic": "интегралы"})], [tool])
    r = eng.handle("изучи сам тему интегралы", ActiveContext())
    assert r.mode == "inline" and got == [{"text": "изучи сам тему интегралы"}]
    q.shutdown()


if __name__ == "__main__":
    n = 0
    for name, fn in list(globals().items()):
        if name.startswith("test_") and callable(fn):
            fn()
            print("OK  ", name)
            n += 1
    print(f"stage52: all {n} passed")
