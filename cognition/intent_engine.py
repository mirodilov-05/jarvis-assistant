"""Гибридное ядро: быстрые команды → Intent Resolver → политика → инструмент → AutoVerifier → трассировка.

    вход ─► быстрые правила (<50 мс, без ИИ) ─────────────────────────────┐
         └► IntentResolver (LLM, тир fast, строгий JSON → IntentPlan)     │
                │ уверенность < порога / не хватает данных ─► 1 вопрос + 2–3 кнопки
                ▼                                                        ▼
            Policy (уровень доступа, forbidden, подтверждение) ─► выполнение инструмента
                                                                         ▼
                                  AutoVerifier (результат реально есть?) ─ нет ─► коррекция (≤ N итераций)
                                                                         ▼
                                              TraceEvent'ы для 3D-сферы и ленты действий

Движок ничего не знает о голосе и окне: на входе текст и контекст, на выходе `EngineReply`. Подключение к проекту
(`core.route`) — внизу файла (`handle_for_core`), включается флагом `[engine] enabled` в config.toml.
"""

from __future__ import annotations

import datetime as dt
import json
import logging
import re
import threading
import time
from collections import deque
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Optional

from cognition.llm_gateway import AllProvidersFailed, LLMGateway, Tier, get_gateway
from cognition.schemas import (AccessLevel, ActiveContext, ApprovalRequest, CheckItem, Domain, IntentPlan, Node, RiskLevel,
                               Stage, TaskStatus, TraceEvent, VerificationResult, new_id)
from cognition.task_queue import TaskContext, TaskQueue, get_queue

log = logging.getLogger("jarvis.engine")


# ---------------------------------------------------------------------------
# инструменты
# ---------------------------------------------------------------------------

@dataclass
class ToolResult:
    ok: bool
    text: str = ""
    data: dict = field(default_factory=dict)
    artifacts: list[str] = field(default_factory=list)      # файлы, которые инструмент обещал создать
    error: str = ""


@dataclass
class Tool:
    name: str
    domain: Domain
    description: str
    handler: Callable[[dict, "ToolContext"], Any]            # возвращает ToolResult или строку
    params: dict = field(default_factory=lambda: {"properties": {}, "required": []})
    risk: RiskLevel = RiskLevel.safe
    side_effects: bool = False                               # меняет что-то в мире (в режиме read_only не запускается)
    always_confirm: bool = False                             # удаление, внешние сообщения, системные изменения: спросить всегда
    long_running: bool = False                               # идёт через очередь, можно остановить
    expects_text: bool = False                               # пустой ответ = неудача
    verify: Optional[Callable[[dict, ToolResult, IntentPlan], list[CheckItem]]] = None
    preview: Optional[Callable[[dict], dict]] = None         # что показать на карточке подтверждения
    rollback: Optional[Callable[[dict], Optional[str]]] = None   # создаёт точку отката/бэкап, возвращает её описание
    nodes: list[Node] = field(default_factory=list)

    def schema(self) -> dict:
        return {"type": "function", "function": {"name": self.name, "description": self.description,
                                                 "parameters": {"type": "object", **self.params}}}

    def validate(self, args: dict) -> tuple[dict, list[str], list[str]]:
        """-> (очищенные аргументы, недостающие обязательные, ошибки типов). Лишние поля отбрасываются."""
        props, required = self.params.get("properties", {}), self.params.get("required", [])
        clean, errors = {}, []
        for k, spec in props.items():
            if k not in args or args[k] in (None, ""):
                continue
            v, t = args[k], spec.get("type", "string")
            try:
                if t == "integer":
                    v = int(float(v))
                elif t == "number":
                    v = float(v)
                elif t == "boolean":
                    v = v if isinstance(v, bool) else str(v).strip().lower() in ("1", "true", "да", "yes")
                elif t == "string":
                    v = str(v)
            except (TypeError, ValueError):
                errors.append(f"{k}: ожидается {t}")
                continue
            if "enum" in spec and v not in spec["enum"]:
                errors.append(f"{k}: допустимо {spec['enum']}")
                continue
            clean[k] = v
        missing = [k for k in required if k not in clean]
        return clean, missing, errors


@dataclass
class ToolContext:
    plan: IntentPlan
    task: Optional[TaskContext] = None
    trace_id: str = ""

    @property
    def cancelled(self) -> bool:
        return bool(self.task and self.task.cancelled)

    def progress(self, pct: int, msg: str = "") -> None:
        if self.task:
            self.task.progress(pct, msg)

    def check_cancel(self) -> None:
        if self.task:
            self.task.check_cancel()


class ToolRegistry:
    def __init__(self) -> None:
        self._tools: dict[str, Tool] = {}

    def register(self, tool: Tool) -> Tool:
        self._tools[tool.name] = tool
        return tool

    def get(self, name: Optional[str]) -> Optional[Tool]:
        return self._tools.get(name or "")

    def __len__(self) -> int:
        return len(self._tools)

    def names(self) -> list[str]:
        return list(self._tools)

    def catalog(self, text: str, limit: int = 24) -> list[Tool]:
        """Самые подходящие к запросу инструменты (по словам). В подсказку для ИИ попадают не все 360, а лучшие."""
        words = {w for w in re.findall(r"[а-яёa-z0-9]{3,}", text.lower())}
        stems = {w[:5] for w in words}
        scored = []
        for t in self._tools.values():
            hay = (t.name + " " + t.description).lower()
            hs = {w[:5] for w in re.findall(r"[а-яёa-z0-9]{3,}", hay)}
            s = len(stems & hs) * 2 + sum(1 for w in words if w in hay)
            scored.append((s, t))
        scored.sort(key=lambda x: -x[0])
        return [t for s, t in scored[:limit] if s > 0] or [t for _, t in scored[:limit // 2]]


# ---------------------------------------------------------------------------
# быстрые правила (без ИИ, <50 мс)
# ---------------------------------------------------------------------------

class SkillDeclined(Exception):
    """Навык проекта не узнал фразу: движок отдаёт её классическому пути, а не говорит пользователю «не получилось»."""


@dataclass
class FastRule:
    name: str
    pattern: re.Pattern
    tool: str
    args: Callable[[re.Match], dict] = lambda m: {}


def _rule(name: str, rx: str, tool: str, args: Callable[[re.Match], dict] = lambda m: {}) -> FastRule:
    return FastRule(name, re.compile(rx, re.I), tool, args)


def default_fast_rules() -> list[FastRule]:
    """Мгновенные системные команды. Инструменты `skill.*` — это уже существующие навыки проекта."""
    t = lambda text: (lambda m: {"text": text if text else m.group(0)})                 # noqa: E731
    return [
        _rule("volume_up", r"^(?:джарвис )?(?:сделай )?(?:погромче|громче|прибавь звук)$", "skill.system.volume_up", t("сделай громче")),
        _rule("volume_down", r"^(?:джарвис )?(?:сделай )?(?:потише|тише|убавь звук)$", "skill.system.volume_down", t("сделай тише")),
        _rule("mute", r"^(?:джарвис )?(?:выключи звук|без звука|заглуши)$", "skill.system.mute", t("выключи звук")),
        _rule("pause", r"^(?:джарвис )?(?:пауза|поставь на паузу|продолжи|продолжай)$", "skill.music.pause", lambda m: {"text": m.group(0).replace("джарвис ", "")}),
        _rule("screenshot", r"^(?:джарвис )?(?:сделай )?(?:скриншот|снимок экрана)$", "skill.system.screenshot", t("скриншот")),
        _rule("timer", r"^(?:джарвис )?(?:поставь )?таймер на (\d+) ?(?:минут\w*|мин)$", "skill.reminders.timer", lambda m: {"text": f"поставь таймер на {m.group(1)} минут"}),
    ]


# ---------------------------------------------------------------------------
# политика безопасности
# ---------------------------------------------------------------------------

# Это запрещено на любом уровне доступа, даже в автопилоте: деньги, пароли и коды, сдача экзаменов и оценочных тестов.
FORBIDDEN = re.compile(
    r"(?:переведи|отправь|скинь|оплати|заплати|переслать)\s+.{0,25}(?:деньги|руб|сум|долла|евро|usdt|биткоин|крипт)|"
    r"(?:номер|данные|реквизиты)\s+(?:банковск\w+\s+)?карт|cvv|cvc|пин-?код|"
    r"(?:введи|вставь|отправь|назови|покажи|скопируй)\s+.{0,15}(?:пароль|парол\w+|одноразов\w+ код|код из смс|api[- ]?ключ|токен)|"
    r"(?:сдай|отправь|заверши|пройди|реши)\s+.{0,25}(?:экзамен|контрольн\w+|зачёт|зачет|итогов\w+ тест|оценочн\w+ тест)",
    re.I)

FORBIDDEN_REPLY = ("Этого я не делаю ни при каких настройках: деньги, пароли и коды, сдача экзаменов и оценочных тестов "
                   "остаются за вами.")


class Policy:
    def __init__(self, access: AccessLevel = AccessLevel.confirm):
        self.access = access

    def forbidden_text(self, text: str) -> bool:
        return bool(FORBIDDEN.search(text or ""))

    def forbidden(self, text: str, plan: IntentPlan, tool: Optional[Tool]) -> bool:
        blob = " ".join([text, plan.goal, json.dumps(plan.arguments, ensure_ascii=False)])
        return (plan.risk_level == RiskLevel.forbidden or bool(tool and tool.risk == RiskLevel.forbidden)
                or bool(FORBIDDEN.search(blob)))

    def decide(self, text: str, plan: IntentPlan, tool: Tool) -> str:
        """run | confirm | deny_forbidden | deny_readonly"""
        if self.forbidden(text, plan, tool):
            return "deny_forbidden"
        if self.access == AccessLevel.read_only and tool.side_effects:
            return "deny_readonly"
        if tool.always_confirm or tool.risk == RiskLevel.confirm_required:
            return "confirm"
        if plan.risk_level == RiskLevel.confirm_required and self.access != AccessLevel.autopilot:
            return "confirm"
        if self.access == AccessLevel.confirm and tool.side_effects and plan.risk_level != RiskLevel.safe:
            return "confirm"
        return "run"


# ---------------------------------------------------------------------------
# проверка результата
# ---------------------------------------------------------------------------

_CYR = re.compile(r"[а-яёА-ЯЁ]")
_LAT = re.compile(r"[a-zA-Z]")
_JA = re.compile(r"[぀-ヿ一-鿿]")


class AutoVerifier:
    """Не верит на слово: проверяет, что результат инструмента действительно есть и подходит под цель."""

    def verify(self, tool: Tool, args: dict, result: ToolResult, plan: IntentPlan) -> VerificationResult:
        checks = [CheckItem(name="выполнено", passed=bool(result.ok), detail=result.error or ("" if result.ok else "инструмент сообщил о неудаче"))]
        if result.ok and tool.expects_text:
            checks.append(CheckItem(name="есть ответ", passed=bool(result.text.strip()), detail="пустой ответ"))
        for path in result.artifacts:
            p = Path(path)
            ok = p.exists() and (p.is_dir() or p.stat().st_size > 0)
            checks.append(CheckItem(name=f"файл {p.name}", passed=ok, detail="" if ok else "не создан или пуст"))
        if result.ok and result.text and len(result.text) > 40 and plan.active_context.lang in ("ru", "ja"):
            letters = len(_CYR.findall(result.text)) + len(_LAT.findall(result.text)) + len(_JA.findall(result.text))
            if letters >= 20:
                want = len(_CYR.findall(result.text)) if plan.active_context.lang == "ru" else len(_JA.findall(result.text))
                ok = want / letters >= 0.3
                checks.append(CheckItem(name="язык ответа", passed=ok, detail="" if ok else f"ответ не на языке {plan.active_context.lang}"))
        if tool.verify:
            try:
                checks += tool.verify(args, result, plan)
            except Exception as e:  # noqa: BLE001 — сломанная проверка не должна считаться успехом
                checks.append(CheckItem(name="проверка инструмента", passed=False, detail=f"упала: {e}"))
        return VerificationResult.from_checks(checks)


# ---------------------------------------------------------------------------
# трассировка
# ---------------------------------------------------------------------------

_DOMAIN_NODES = {Domain.study: [Node.study], Domain.windows_os: [Node.windows], Domain.files: [Node.windows],
                 Domain.media: [Node.windows], Domain.messengers: [Node.comms], Domain.memory: [Node.memory],
                 Domain.cloud_relay: [Node.cloud], Domain.dev_git: [Node.windows], Domain.chat: []}


class TraceRecorder:
    def __init__(self, path: Optional[Path] = None, keep: int = 300):
        self.events: deque[TraceEvent] = deque(maxlen=keep)
        self._sinks: list[Callable[[dict], None]] = []
        self._path = path
        self._lock = threading.Lock()

    def subscribe(self, fn: Callable[[dict], None]) -> None:
        self._sinks.append(fn)

    def add(self, trace_id: str, stage: Stage, detail: str = "", nodes: Optional[list[Node]] = None, ok: bool = True,
            ms: Optional[int] = None, **data: Any) -> TraceEvent:
        ev = TraceEvent(trace_id=trace_id, stage=stage, detail=detail[:300], nodes=nodes or [], ok=ok, ms=ms, data=data)
        payload = ev.model_dump(mode="json")
        with self._lock:
            self.events.append(ev)
            if self._path:
                try:
                    self._path.parent.mkdir(parents=True, exist_ok=True)
                    if self._path.exists() and self._path.stat().st_size > 1_000_000:
                        self._path.replace(self._path.with_suffix(".old"))
                    with self._path.open("a", encoding="utf-8") as f:
                        f.write(json.dumps(payload, ensure_ascii=False) + "\n")
                except OSError:
                    pass
        for fn in list(self._sinks):
            try:
                fn({"type": "trace", "trace": payload})
            except Exception:  # noqa: BLE001
                log.exception("слушатель трассировки упал")
        return ev

    def for_trace(self, trace_id: str) -> list[TraceEvent]:
        with self._lock:
            return [e for e in self.events if e.trace_id == trace_id]


# ---------------------------------------------------------------------------
# предпочтения пользователя («как делать» и «чего не делать»)
# ---------------------------------------------------------------------------

class Preferences:
    def __init__(self, path: Optional[Path] = None):
        self._path = path
        self._rules: list[dict] = []
        if path and path.exists():
            try:
                self._rules = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                self._rules = []

    def add(self, kind: str, text: str) -> None:
        text = text.strip()
        if kind not in ("do", "dont") or not text or any(r["text"].lower() == text.lower() for r in self._rules):
            return
        self._rules.append({"kind": kind, "text": text, "at": time.time()})
        self._rules = self._rules[-60:]
        if self._path:
            self._path.parent.mkdir(parents=True, exist_ok=True)
            self._path.write_text(json.dumps(self._rules, ensure_ascii=False, indent=1), encoding="utf-8")

    def as_text(self) -> str:
        do = [r["text"] for r in self._rules if r["kind"] == "do"][-10:]
        dont = [r["text"] for r in self._rules if r["kind"] == "dont"][-10:]
        out = []
        if do:
            out.append("Как пользователь любит: " + "; ".join(do))
        if dont:
            out.append("Чего делать НЕЛЬЗЯ: " + "; ".join(dont))
        return "\n".join(out)


# ---------------------------------------------------------------------------
# разбор намерения
# ---------------------------------------------------------------------------

def extract_json(raw: str) -> Optional[Any]:
    """JSON из ответа модели, даже в ```-обёртке или с пояснениями вокруг."""
    if not raw:
        return None
    raw = re.sub(r"<think>.*?</think>", "", raw, flags=re.S)
    m = re.search(r"```(?:json)?\s*(.*?)```", raw, re.S)
    body = m.group(1) if m else raw
    a, b = body.find("{"), body.rfind("}")
    if a != -1 and b > a:
        try:
            return json.loads(body[a:b + 1])
        except ValueError:
            return None
    return None


RESOLVER_SYSTEM = """Ты — модуль понимания намерений голосового ассистента Джарвис. Раздели запрос пользователя и верни ТОЛЬКО JSON:
{{"goal": "итоговая цель одной фразой", "domain": "study|windows_os|files|media|messengers|memory|cloud_relay|dev_git|chat",
 "risk_level": "safe|confirm_required|forbidden", "confidence": 0.0-1.0, "tool": "имя инструмента из списка или null",
 "arguments": {{}}, "missing_slots": ["чего не хватает"], "clarifying_question": "один точный вопрос или null",
 "options": ["2-3 варианта для кнопок или пусто"], "plan_steps": ["шаги, если задача составная"],
 "expected_artifact": "что должно получиться или null", "reply": "готовый ответ, если инструмент не нужен"}}
Правила: tool выбирай ТОЛЬКО из списка ниже. Не выдумывай аргументы: если критичного параметра нет в запросе и контексте —
добавь его в missing_slots и задай ОДИН короткий вопрос на языке пользователя ({lang}). confidence ставь честно: если фраза
двусмысленна, меньше 0.75. risk_level=confirm_required для удаления, отправки сообщений другим людям, изменения системы;
forbidden — деньги, пароли, коды, сдача экзаменов. Для обычного разговора domain=chat, tool=null, ответ в reply (коротко).
Речь распознаётся с ошибками: «Оно Жоним» может быть именем «Онажоним», «контур страйк» — Counter-Strike. Понимай смысл, а
не буквы, и в arguments.text пиши команду так, как её сказал бы человек без ошибок («открой в телеграме чат Онажоним»).
Если пользователь недоволен прошлым действием («почему ты открыл…», «не то», «я же сказал…», «не в браузере, а в
приложении») — НЕ извиняйся пустыми словами. По последним командам ниже пойми, чего он хотел, и выбери инструмент, который
сделает это правильно; в reply коротко скажи, что исправляешь. Только если исправить нечем — честно объясни почему.
Контекст: активное окно «{window}», режим ассистента «{mode}», язык {lang}.
{recent}
{prefs}
Инструменты:
{catalog}"""


def recent_turns(limit: int = 4, minutes: float = 10.0) -> str:
    """Последние команды и что Джарвис сделал — чтобы «почему ты открыл это в браузере?» было понятно, о чём речь."""
    try:
        import core
        rows = core.read_history(40)
    except Exception:  # noqa: BLE001 — без истории понимание всё равно работает
        return ""
    cutoff = dt.datetime.now() - dt.timedelta(minutes=minutes)
    out = []
    for r in rows[-limit:]:
        try:
            if dt.datetime.strptime(r.get("time", ""), "%Y-%m-%d %H:%M:%S") < cutoff:
                continue
        except ValueError:
            continue
        what = r.get("skill") or r.get("engine") or ""
        out.append(f"- «{str(r.get('user', ''))[:120]}» → «{str(r.get('reply', ''))[:140]}» ({what})")
    return ("Последние команды (старые сверху):\n" + "\n".join(out)) if out else ""


class IntentResolver:
    def __init__(self, gateway: LLMGateway, registry: ToolRegistry, prefs: Optional[Preferences] = None):
        self.gateway, self.registry, self.prefs = gateway, registry, prefs or Preferences()

    def _catalog_text(self, text: str) -> str:
        lines = []
        for t in self.registry.catalog(text):
            props = ", ".join(f"{k}:{v.get('type', 'string')}{'*' if k in t.params.get('required', []) else ''}"
                              for k, v in t.params.get("properties", {}).items())
            lines.append(f"- {t.name} [{t.domain.value}] {t.description[:110]} ({props})")
        return "\n".join(lines) or "(инструментов нет)"

    def resolve(self, text: str, ctx: ActiveContext, clarification: Optional[dict] = None,
                history: Optional[list[dict]] = None) -> Optional[IntentPlan]:
        """IntentPlan или None, если ИИ недоступен (тогда вызывающий уходит на офлайн-правила)."""
        system = RESOLVER_SYSTEM.format(lang=ctx.lang, window=ctx.window_title or "неизвестно", mode=ctx.assistant_mode or "обычный",
                                        prefs=self.prefs.as_text(), catalog=self._catalog_text(text), recent=recent_turns())
        user = text
        if clarification:
            user = (f"Ранее ты уточнял: «{clarification.get('question', '')}». Пользователь ответил: «{text}». "
                    f"Исходный запрос: «{clarification.get('original', '')}». Собери итоговый план.")
        msgs = [{"role": "system", "content": system}] + (history or [])[-4:] + [{"role": "user", "content": user}]
        for attempt in range(2):
            try:
                res = self.gateway.chat(msgs, Tier.fast, max_tokens=500, temperature=0.1, json_mode=True)
            except AllProvidersFailed:
                return None
            if res.tool_calls and not res.text:          # провайдер ответил вызовом инструмента вместо JSON
                name, args = res.tool_calls[0]
                return IntentPlan(goal=text, tool=name, arguments=args, confidence=0.8, domain=self._domain_of(name), source="llm")
            data = extract_json(res.text)
            if isinstance(data, dict):
                try:
                    plan = IntentPlan(**{**data, "active_context": ctx})
                    plan.source = "clarified" if clarification else "llm"
                    if not plan.goal:
                        plan.goal = text
                    return plan
                except Exception:  # noqa: BLE001 — pydantic ValidationError и любые кривые типы
                    log.warning("IntentPlan не прошёл проверку: %s", res.text[:160])
            msgs = msgs + [{"role": "assistant", "content": res.text[:500]},
                           {"role": "user", "content": "Это не валидный JSON по схеме. Верни ТОЛЬКО JSON, без пояснений."}]
        return None

    def _domain_of(self, tool_name: str) -> Domain:
        t = self.registry.get(tool_name)
        return t.domain if t else Domain.chat


# ---------------------------------------------------------------------------
# движок
# ---------------------------------------------------------------------------

@dataclass
class EngineReply:
    handled: bool
    text: str = ""
    plan: Optional[IntentPlan] = None
    trace_id: str = ""
    task_id: Optional[str] = None
    needs_input: bool = False
    options: list[str] = field(default_factory=list)
    approval: Optional[ApprovalRequest] = None
    verification: Optional[VerificationResult] = None
    mode: str = ""                  # fast | clarify | approval | task | inline | chat | denied | offline


class IntentEngine:
    def __init__(self, registry: ToolRegistry, gateway: Optional[LLMGateway] = None, queue: Optional[TaskQueue] = None,
                 fast_rules: Optional[list[FastRule]] = None, policy: Optional[Policy] = None,
                 verifier: Optional[AutoVerifier] = None, trace: Optional[TraceRecorder] = None,
                 prefs: Optional[Preferences] = None, threshold: float = 0.75, max_fix_iterations: int = 3,
                 notify: Optional[Callable[[str, str], None]] = None, offline: Optional[Callable[[str], Optional[str]]] = None):
        self.registry = registry
        self.gateway = gateway or get_gateway()
        self.queue = queue or get_queue()
        self.fast_rules = fast_rules if fast_rules is not None else default_fast_rules()
        self.policy = policy or Policy()
        self.verifier = verifier or AutoVerifier()
        self.trace = trace or TraceRecorder()
        self.prefs = prefs or Preferences()
        self.resolver = IntentResolver(self.gateway, registry, self.prefs)
        self.threshold = threshold
        self.max_fix = max(1, max_fix_iterations)
        self.notify = notify or (lambda text, lang: None)          # озвучить итог фоновой задачи
        self.offline = offline
        self._pending: dict[str, dict] = {}
        self._history: list[dict] = []
        self._lock = threading.Lock()

    # --- вход --------------------------------------------------------------------
    def handle(self, text: str, ctx: Optional[ActiveContext] = None, source: str = "voice", session: str = "main") -> EngineReply:
        ctx = ctx or ActiveContext()
        text = (text or "").strip()
        tid = new_id("tr_")
        t0 = time.monotonic()
        self.trace.add(tid, Stage.input, text, [Node.voice] if source == "voice" else [])
        if not text:
            return EngineReply(False, trace_id=tid)
        norm = re.sub(r"[^\w\s]", " ", text.lower().replace("ё", "е"))
        norm = re.sub(r"\s+", " ", norm).strip()

        if self.policy.forbidden_text(text):
            self.trace.add(tid, Stage.error, "запрещено политикой (до разбора)", [], ok=False)
            return EngineReply(True, FORBIDDEN_REPLY, None, tid, mode="denied")
        pending = self._take_pending(session)
        plan: Optional[IntentPlan] = None
        mode = "llm"
        # 1) мгновенные команды
        if not pending:
            for rule in self.fast_rules:
                m = rule.pattern.search(norm)
                tool = self.registry.get(rule.tool) if m else None
                if m and tool:
                    plan = IntentPlan(goal=rule.name, domain=tool.domain, tool=tool.name, arguments=rule.args(m), confidence=1.0,
                                      risk_level=tool.risk, active_context=ctx, source="fast")
                    mode = "fast"
                    break
        if plan:
            self.trace.add(tid, Stage.intent, f"быстрая команда: {plan.goal}", [Node.voice], ms=int((time.monotonic() - t0) * 1000))
        else:
            # 2) понимание намерения
            self.trace.add(tid, Stage.context, f"окно «{ctx.window_title}», язык {ctx.lang}", [Node.memory])
            plan = self.resolver.resolve(text, ctx, clarification=pending, history=self._history)
            if plan is None:
                return self._offline(text, tid)
            self.trace.add(tid, Stage.intent, f"{plan.domain.value}: {plan.goal} (уверенность {plan.confidence:.2f})", [Node.llm],
                           ms=int((time.monotonic() - t0) * 1000), tool=plan.tool)
        self._remember(text, plan)

        # 3) обычный разговор: инструменты не нужны
        tool = self.registry.get(plan.tool)
        if plan.domain == Domain.chat or not plan.tool:
            if plan.reply:
                self.trace.add(tid, Stage.result, plan.reply, [Node.llm])
                return EngineReply(True, plan.reply, plan, tid, mode="chat")
            return EngineReply(False, plan=plan, trace_id=tid, mode="chat")
        if tool is None:
            self.trace.add(tid, Stage.error, f"неизвестный инструмент {plan.tool}", [Node.llm], ok=False)
            return EngineReply(False, plan=plan, trace_id=tid)

        # 4) уверенность и обязательные параметры
        args, missing, errors = tool.validate(self._fill(tool, plan.arguments, text))
        missing = list(dict.fromkeys(plan.missing_slots + missing))
        if mode != "fast" and (plan.confidence < self.threshold or missing or errors):
            return self._clarify(text, plan, tool, missing, errors, tid, session)
        plan.arguments = args

        # 5) политика
        verdict = self.policy.decide(text, plan, tool)
        if verdict == "deny_forbidden":
            self.trace.add(tid, Stage.error, "запрещено политикой", [], ok=False)
            return EngineReply(True, FORBIDDEN_REPLY, plan, tid, mode="denied")
        if verdict == "deny_readonly":
            self.trace.add(tid, Stage.error, "режим «только чтение»", [], ok=False)
            return EngineReply(True, "Сейчас включён режим «только чтение»: я могу отвечать и показывать, но ничего менять не буду.",
                               plan, tid, mode="denied")
        nodes = tool.nodes or _DOMAIN_NODES.get(tool.domain, [])
        if plan.plan_steps and len(plan.plan_steps) > 1:
            self.trace.add(tid, Stage.intent, "план: " + " → ".join(plan.plan_steps), [Node.llm], expected=plan.expected_artifact)
        if verdict == "confirm":
            return self._ask_approval(text, plan, tool, args, nodes, tid, ctx)

        # 6) выполнение
        if tool.long_running:
            task = self.queue.submit(plan.goal or tool.name, lambda tctx: self._run(plan, tool, args, nodes, tid, ctx, tctx),
                                     kind=tool.name, domain=tool.domain, trace_id=tid, source=source)
            return EngineReply(True, f"Принял: {plan.goal or tool.name}. Делаю в фоне, остановить можно кнопкой «Стоп».", plan, tid,
                               task.id, mode="task")
        try:
            text_out, ver = self._execute(plan, tool, args, nodes, tid, None)
        except SkillDeclined:
            self.trace.add(tid, Stage.error, f"{tool.name} не узнал фразу — передаю классическому пути", nodes, ok=False)
            return EngineReply(False, plan=plan, trace_id=tid, mode="declined")
        return EngineReply(True, text_out, plan, tid, verification=ver, mode=mode if mode == "fast" else "inline")

    @staticmethod
    def _fill(tool: Tool, arguments: dict, text: str) -> dict:
        """Навык проекта принимает одну фразу. Если модель не дала `text`, это исходные слова пользователя."""
        args = dict(arguments or {})
        if tool.name.startswith("skill.") and not str(args.get("text") or "").strip():
            args = {"text": text}
        return args

    def dry_run(self, text: str, ctx: Optional[ActiveContext] = None) -> dict:
        """План без выполнения: что Джарвис понял, какой инструмент выберет и что скажет политика."""
        ctx = ctx or ActiveContext()
        norm = re.sub(r"\s+", " ", re.sub(r"[^\w\s]", " ", (text or "").lower().replace("ё", "е"))).strip()
        if self.policy.forbidden_text(text):
            return {"ok": True, "source": "policy", "verdict": "deny_forbidden", "missing": [], "errors": [], "plan": None}
        plan: Optional[IntentPlan] = None
        source = "llm"
        for rule in self.fast_rules:
            m = rule.pattern.search(norm)
            tool = self.registry.get(rule.tool) if m else None
            if m and tool:
                plan = IntentPlan(goal=rule.name, domain=tool.domain, tool=tool.name, arguments=rule.args(m), confidence=1.0,
                                  risk_level=tool.risk, active_context=ctx, source="fast")
                source = "fast"
                break
        if plan is None:
            plan = self.resolver.resolve(text, ctx, history=self._history)
        if plan is None:
            return {"ok": False, "error": "модель недоступна", "source": source}
        tool = self.registry.get(plan.tool) if plan.tool else None
        verdict, missing, errors = "chat", [], []
        if tool:
            args, missing, errors = tool.validate(self._fill(tool, plan.arguments, text))
            missing = list(dict.fromkeys(plan.missing_slots + missing))
            verdict = self.policy.decide(text, plan, tool)
            if source != "fast" and (plan.confidence < self.threshold or missing or errors):
                verdict = "clarify"
        return {"ok": True, "source": source, "verdict": verdict, "missing": missing, "errors": errors,
                "plan": plan.model_dump(mode="json")}

    # --- уточнение -----------------------------------------------------------------
    def _clarify(self, text: str, plan: IntentPlan, tool: Tool, missing: list[str], errors: list[str], tid: str, session: str) -> EngineReply:
        q = plan.clarifying_question
        if not q:
            q = ("Уточните, пожалуйста: " + ", ".join(missing) + "?") if missing else (
                f"Правильно ли я понял: {plan.goal}?" if plan.confidence < self.threshold else "Что именно сделать?")
        options = plan.options[:3] or ([] if missing else ["Да, делай", "Нет, отмена"])
        with self._lock:
            self._pending[session] = {"question": q, "original": text, "options": options, "at": time.time()}
        self.trace.add(tid, Stage.clarify, q, [Node.llm], ok=True, missing=missing, confidence=plan.confidence)
        return EngineReply(True, q, plan, tid, needs_input=True, options=options, mode="clarify")

    def has_pending(self, session: str = "main") -> bool:
        with self._lock:
            p = self._pending.get(session)
        return bool(p) and time.time() - p["at"] <= 180

    def _take_pending(self, session: str) -> Optional[dict]:
        with self._lock:
            p = self._pending.pop(session, None)
        if p and time.time() - p["at"] > 180:
            return None
        return p

    # --- подтверждение ---------------------------------------------------------------
    def _ask_approval(self, text: str, plan: IntentPlan, tool: Tool, args: dict, nodes: list[Node], tid: str, ctx: ActiveContext) -> EngineReply:
        rollback = None
        if tool.rollback:
            try:
                rollback = tool.rollback(args)
            except Exception:  # noqa: BLE001
                log.exception("не удалось создать точку отката")
                self.trace.add(tid, Stage.error, "точка отката не создана — действие отменено", [Node.windows], ok=False)
                return EngineReply(True, "Не смог сделать резервную копию перед изменением, поэтому ничего не менял.", plan, tid, mode="denied")
        preview = tool.preview(args) if tool.preview else {"действие": plan.goal, **args}
        req = ApprovalRequest(title=plan.goal or tool.name, preview=preview, risk=RiskLevel.confirm_required, rollback=rollback)

        def job(tctx: TaskContext) -> str:
            if not tctx.require_approval(req):
                self.trace.add(tid, Stage.approval, "отказано или время вышло", [], ok=False)
                return "Хорошо, не делаю."
            self.trace.add(tid, Stage.approval, "подтверждено", [])
            out, _ver = self._run(plan, tool, args, nodes, tid, ctx, tctx)
            return out

        task = self.queue.submit(plan.goal or tool.name, job, kind=tool.name, domain=tool.domain, trace_id=tid, priority=3)
        req.task_id = task.id
        self.trace.add(tid, Stage.approval, f"жду подтверждения: {req.title}", [], approval=req.id)
        q = f"{plan.goal or tool.name}. Сделать? Скажите «да» или «нет»."
        return EngineReply(True, q, plan, tid, task.id, needs_input=True, options=["Подтвердить", "Отмена"], approval=req, mode="approval")

    def approve(self, approval_id: str) -> bool:
        return self.queue.approve(approval_id)

    def deny(self, approval_id: str) -> bool:
        return self.queue.deny(approval_id)

    def stop(self, task_id: Optional[str] = None) -> int:
        """Кнопка «Стоп»: одна задача или все."""
        if task_id:
            return 1 if self.queue.cancel(task_id) else 0
        return self.queue.cancel_all()

    # --- выполнение + проверка -----------------------------------------------------------
    def _run(self, plan: IntentPlan, tool: Tool, args: dict, nodes: list[Node], tid: str, ctx: ActiveContext,
             tctx: Optional[TaskContext]) -> tuple[str, VerificationResult]:
        text, ver = self._execute(plan, tool, args, nodes, tid, tctx)
        if tctx is not None and not tctx.cancelled:
            self.notify(text, ctx.lang)
        return text, ver

    def _execute(self, plan: IntentPlan, tool: Tool, args: dict, nodes: list[Node], tid: str,
                 tctx: Optional[TaskContext]) -> tuple[str, VerificationResult]:
        tool_ctx = ToolContext(plan=plan, task=tctx, trace_id=tid)
        result, ver = ToolResult(False, error="не запускалось"), VerificationResult(ok=False, verdict="не запускалось")
        for attempt in range(1, self.max_fix + 1):
            if tctx:
                tctx.check_cancel()
            t0 = time.monotonic()
            try:
                out = tool.handler(args, tool_ctx)
                result = out if isinstance(out, ToolResult) else ToolResult(True, "" if out is None else str(out))
                if out is None:
                    result.ok = False
                    result.error = "инструмент ничего не вернул"
            except Exception as e:  # noqa: BLE001 — отмена пробрасывается выше, остальное превращаем в результат
                if e.__class__.__name__ in ("TaskCancelled", "SkillDeclined"):
                    raise
                log.exception("инструмент %s упал", tool.name)
                result = ToolResult(False, error=f"{e.__class__.__name__}: {e}"[:200])
            self.trace.add(tid, Stage.tool, f"{tool.name}({', '.join(args)})", nodes, ok=result.ok, ms=int((time.monotonic() - t0) * 1000),
                           attempt=attempt)
            ver = self.verifier.verify(tool, args, result, plan)
            self.trace.add(tid, Stage.verify, ver.verdict, [Node.llm], ok=ver.ok, attempt=attempt)
            if ver.ok:
                break
            if attempt >= self.max_fix:
                break
            fixed = self._correct(tool, args, result, ver, plan)
            if fixed is None or fixed == args:
                break
            args = fixed
        if ver.ok:
            text = result.text or "Готово."
            self.trace.add(tid, Stage.result, text, nodes)
        else:
            text = f"Не получилось довести дело до конца: {ver.retry_hint or result.error or 'причина неизвестна'}."
            self.trace.add(tid, Stage.result, text, nodes, ok=False)
        return text, ver

    def _correct(self, tool: Tool, args: dict, result: ToolResult, ver: VerificationResult, plan: IntentPlan) -> Optional[dict]:
        """Просит ИИ исправить аргументы после неудачной проверки. None — исправить нечем."""
        prompt = (f"Инструмент {tool.name} отработал неудачно. Цель: {plan.goal}. Аргументы: {json.dumps(args, ensure_ascii=False)}. "
                  f"Что не так: {ver.retry_hint or result.error}. Допустимые параметры: {json.dumps(tool.params, ensure_ascii=False)}. "
                  'Верни ТОЛЬКО JSON {"arguments": {...}} с исправленными аргументами или {"arguments": null}, если исправить нельзя.')
        try:
            res = self.gateway.chat([{"role": "user", "content": prompt}], Tier.fast, max_tokens=250, temperature=0.1, json_mode=True)
        except AllProvidersFailed:
            return None
        data = extract_json(res.text)
        new = data.get("arguments") if isinstance(data, dict) else None
        if not isinstance(new, dict):
            return None
        clean, missing, errors = tool.validate(new)
        return clean if not missing and not errors else None

    # --- вспомогательное -----------------------------------------------------------------
    def _offline(self, text: str, tid: str) -> EngineReply:
        """ИИ недоступен: офлайн-правила проекта (таймеры, заметки, счёт…) или ничего — тогда решает старый путь."""
        if self.offline:
            try:
                reply = self.offline(text)
            except Exception:  # noqa: BLE001
                log.exception("офлайн-правила упали")
                reply = None
            if reply:
                self.trace.add(tid, Stage.result, reply, [], mode="offline")
                return EngineReply(True, reply, None, tid, mode="offline")
        self.trace.add(tid, Stage.error, "ИИ недоступен, офлайн-правила не подошли", [Node.llm], ok=False)
        return EngineReply(False, trace_id=tid, mode="offline")

    def _remember(self, text: str, plan: IntentPlan) -> None:
        self._history.append({"role": "user", "content": text})
        self._history.append({"role": "assistant", "content": plan.reply or plan.goal})
        del self._history[:-8]


# ---------------------------------------------------------------------------
# подключение к проекту
# ---------------------------------------------------------------------------

_MODULE_DOMAIN = {"study": Domain.study, "video": Domain.media, "music": Domain.media, "youtube": Domain.media, "youtube_plus": Domain.media,
                  "apps": Domain.media, "tv_media": Domain.media, "prime_tv": Domain.media,
                  "system": Domain.windows_os, "desktop": Domain.windows_os, "multitask": Domain.windows_os, "windows_plus": Domain.windows_os,
                  "optimize": Domain.windows_os, "look_plus": Domain.windows_os, "sleep_cursor": Domain.windows_os,
                  "notes": Domain.memory, "notes_plus": Domain.memory, "cognition": Domain.memory, "corrections": Domain.memory,
                  "telegram": Domain.messengers, "whatsapp": Domain.messengers, "messaging": Domain.messengers, "inbox": Domain.messengers,
                  "autoreply": Domain.messengers, "email_imap": Domain.messengers, "tg_dictate": Domain.messengers,
                  "office": Domain.files, "pc_plus": Domain.files, "daily_batch3": Domain.files, "aliases": Domain.files}
_CONFIRM_WORDS = re.compile(r"shutdown|sleep|lock|delete|remove|clear|forget|send|messaging|autoreply|optimize|reset|undo|wipe|erase", re.I)


def skill_tool(sk) -> Tool:
    """Существующий навык проекта как инструмент `skill.<имя>` с одним параметром `text` (фраза команды)."""
    import core
    from core import Ctx

    def handler(args: dict, tctx: ToolContext) -> ToolResult:
        text = args["text"]
        lang = tctx.plan.active_context.lang or "ru"
        norm = core.normalize(text, lang)
        for pats in (sk.patterns.get(lang, []), sk.patterns.get("ru", [])):
            for rx in pats:
                m = rx.search(norm)
                if m:
                    reply = sk.handler(Ctx(text=text, lang=lang, source="текст", config=core.CONFIG, match=m, norm=norm))
                    if reply is None:
                        raise SkillDeclined(sk.name)
                    return ToolResult(True, reply)
        # Модель выбрала навык, но пользователь сказал иначе («сколько свободно памяти» при шаблоне «сколько памяти свободно»).
        # Навыку без параметров можно отдать его собственный пример — смысл тот же.
        for ex in sk.examples.get(lang, []) or sk.examples.get("ru", []):
            en = core.normalize(ex, lang)
            for rx in sk.patterns.get(lang, []) or sk.patterns.get("ru", []):
                m = rx.search(en)
                if m and rx.groups == 0:
                    reply = sk.handler(Ctx(text=ex, lang=lang, source="текст", config=core.CONFIG, match=m, norm=en))
                    if reply is None:
                        raise SkillDeclined(sk.name)
                    return ToolResult(True, reply)
        raise SkillDeclined(sk.name)

    danger = bool(_CONFIRM_WORDS.search(sk.name))
    title = sk.title.get("ru") or sk.name
    return Tool(name=f"skill.{sk.name}", domain=_MODULE_DOMAIN.get(sk.module, Domain.windows_os), description=title[:140], handler=handler,
                params={"properties": {"text": {"type": "string", "description": "команда словами пользователя"}}, "required": ["text"]},
                risk=RiskLevel.confirm_required if danger else RiskLevel.safe, side_effects=danger, always_confirm=danger)


def register_core_tools(reg: ToolRegistry) -> int:
    import core
    n = 0
    for sk in core.SKILLS:
        if sk.name.startswith(("llm.", "basics.")) or sk.name == "study.autopilot":   # у автопилота есть родной, останавливаемый инструмент
            continue
        reg.register(skill_tool(sk))
        n += 1
    return n


def register_study_tools(reg: ToolRegistry) -> None:
    """Родные инструменты учебного контура: работают через очередь и умеют останавливаться."""
    import study

    def autopilot(args: dict, tctx: ToolContext) -> ToolResult:
        topic = args["topic"]
        study.AUTO["cancel"].clear()
        cancel = tctx.task.cancel_event if tctx.task else None

        def watcher():
            if cancel:
                cancel.wait()
                study.AUTO["cancel"].set()
        if cancel:
            threading.Thread(target=watcher, daemon=True).start()
        res = study.autopilot(topic, int(args.get("videos", 3)), True)
        return ToolResult(bool(res.get("videos")), study.autopilot_report(res), data=res,
                          artifacts=[res["slides"]] if res.get("slides") else [])

    reg.register(Tool("study.autopilot", Domain.study, "Изучить тему самостоятельно: найти видео, конспект, самопроверка, слайды", autopilot,
                      params={"properties": {"topic": {"type": "string"}, "videos": {"type": "integer"}}, "required": ["topic"]},
                      long_running=True, side_effects=True, nodes=[Node.study, Node.cloud]))

    def ask_lesson(args: dict, tctx: ToolContext) -> ToolResult:
        l = study.active()
        if not l:
            return ToolResult(False, error="не выбран урок")
        a = study.answer(l["folder"], args["question"])
        return ToolResult(bool(a), a or "В уроке об этом ничего нет.", error="" if a else "нет в уроке")

    reg.register(Tool("study.ask_lesson", Domain.study, "Ответить на вопрос по материалам текущего урока", ask_lesson,
                      params={"properties": {"question": {"type": "string"}}, "required": ["question"]}, expects_text=True,
                      nodes=[Node.study, Node.memory]))

    def list_lessons(args: dict, tctx: ToolContext) -> ToolResult:
        ls = study.all_lessons()
        return ToolResult(True, ("Уроки: " + ", ".join(l["title"] for l in ls) + ".") if ls else "Уроков пока нет.")

    reg.register(Tool("study.list_lessons", Domain.study, "Перечислить уроки", list_lessons, nodes=[Node.study]))


_ENGINE: Optional[IntentEngine] = None


def engine_config() -> dict:
    import core
    return core.CONFIG.get("engine", {}) or {}


def engine_enabled() -> bool:
    try:
        return bool(engine_config().get("enabled", False))
    except Exception:  # noqa: BLE001
        return False


def active_context(lang: str = "ru") -> ActiveContext:
    title = proc = ""
    try:
        import ctypes
        if hasattr(ctypes, "windll"):
            u32 = ctypes.windll.user32
            hwnd = u32.GetForegroundWindow()
            buf = ctypes.create_unicode_buffer(256)
            u32.GetWindowTextW(hwnd, buf, 256)
            title = buf.value
    except Exception:  # noqa: BLE001
        pass
    import core
    mode = ""
    try:
        mode = core.active_profile().get("title", "")
    except Exception:  # noqa: BLE001
        pass
    return ActiveContext(window_title=title, process=proc, lang=lang, assistant_mode=mode, in_game=bool(core.CONFIG.get("_game_mode")))


def get_engine() -> IntentEngine:
    """Единый движок проекта: собирается один раз из реестра навыков и настроек [engine]."""
    global _ENGINE
    if _ENGINE is None:
        import core
        cfg = engine_config()
        reg = ToolRegistry()
        register_core_tools(reg)
        try:
            register_study_tools(reg)
        except Exception:  # noqa: BLE001
            log.exception("учебные инструменты не подключены")
        try:
            import offline_rules
            offline = offline_rules.answer
        except Exception:  # noqa: BLE001
            offline = None
        eng = IntentEngine(reg, policy=Policy(AccessLevel(cfg.get("access_level", "confirm"))),
                           trace=TraceRecorder(core.DATA / "trace.jsonl"), prefs=Preferences(core.DATA / "preferences.json"),
                           threshold=float(cfg.get("confidence_threshold", 0.75)), max_fix_iterations=int(cfg.get("max_fix_iterations", 3)),
                           notify=lambda text, lang: core.speak(text, lang), offline=offline)
        eng.queue.subscribe(core.emit)
        eng.trace.subscribe(core.emit)

        def follow_up(text: str, lang: str, source: str):
            """Ответ на уточняющий вопрос движка («да», «второй вариант») идёт прямо к нему, а не в общий роутер."""
            if engine_enabled() and eng.has_pending():
                return handle_for_core(text, lang, source) or ""
            return None
        core.INTERCEPTS.append(follow_up)
        _ENGINE = eng
    return _ENGINE


def handle_for_core(text: str, lang: str, source: str) -> Optional[str]:
    """Вызывается из core.route вместо старого «мозга». None — движок не взялся, продолжает старый путь."""
    import core
    eng = get_engine()
    reply = eng.handle(text, active_context(lang), "voice" if source == "голос" else "text")
    if not reply.handled:
        return None
    core.LAST_ACTION.update(skill=f"engine.{reply.mode}", tools=(reply.plan.tool or "") if reply.plan else "")
    if reply.mode == "approval" and reply.approval:
        ap, tid = reply.approval, reply.task_id

        def confirmed() -> str:
            eng.approve(ap.id)
            task = eng.queue.wait_for(tid, 60) if tid else None
            return (task.result if task and task.result else "Готово.") if task and task.status == TaskStatus.done else (
                (task.error if task and task.error else "Не получилось."))

        def denied() -> None:
            eng.deny(ap.id)

        core.PENDING.clear()
        core.PENDING.update(action=confirmed, on_no=denied, lang=lang, expires=core.now() + dt.timedelta(minutes=2))
        core.FOLLOWUP.set()
        return reply.text
    if reply.needs_input:
        core.FOLLOWUP.set()
        if reply.options:
            return reply.text + " Варианты: " + ", ".join(reply.options) + "."
    return reply.text
