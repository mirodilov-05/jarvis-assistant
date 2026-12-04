"""Контракты данных нового ядра: понимание намерения, проверка результата, задачи, подтверждения, трассировка.

Все модели — Pydantic v2. Их же отдаёт окно (3D-сфера, лента задач, карточки подтверждения): `model_dump(mode="json")`
даёт чистый JSON. Идентификаторы узлов `Node` совпадают с модулями-источниками на 3D-сфере.
"""

from __future__ import annotations

import time
import uuid
from enum import Enum
from typing import Any, Optional

from pydantic import BaseModel, ConfigDict, Field, field_validator


def new_id(prefix: str = "") -> str:
    return f"{prefix}{uuid.uuid4().hex[:10]}"


class _Model(BaseModel):
    model_config = ConfigDict(extra="ignore", use_enum_values=False, validate_assignment=True)


# ---------------------------------------------------------------------------
# перечисления
# ---------------------------------------------------------------------------

class Domain(str, Enum):
    study = "study"
    windows_os = "windows_os"
    files = "files"
    media = "media"
    messengers = "messengers"
    memory = "memory"
    cloud_relay = "cloud_relay"
    dev_git = "dev_git"
    chat = "chat"             # просто разговор: инструментов не нужно


class RiskLevel(str, Enum):
    safe = "safe"
    confirm_required = "confirm_required"
    forbidden = "forbidden"


class AccessLevel(str, Enum):
    """Что ядру разрешено делать само. «forbidden» запрещено на любом уровне."""
    read_only = "read_only"            # только чтение и ответы
    confirm = "confirm"                # любое изменение — через карточку подтверждения
    autopilot = "autopilot"            # безопасное и обратимое — без вопросов; деньги, пароли, экзамены — никогда


class TaskStatus(str, Enum):
    queued = "queued"
    running = "running"
    waiting_approval = "waiting_approval"
    done = "done"
    failed = "failed"
    cancelled = "cancelled"


FINAL_STATUSES = {TaskStatus.done, TaskStatus.failed, TaskStatus.cancelled}


class Decision(str, Enum):
    pending = "pending"
    approved = "approved"
    denied = "denied"
    expired = "expired"


class Node(str, Enum):
    """Узлы источников на 3D-сфере. Трассировка подсвечивает именно их."""
    voice = "voice"
    llm = "llm"
    memory = "memory"
    study = "study"
    windows = "windows"
    cloud = "cloud"
    vision = "vision"
    comms = "comms"


class Stage(str, Enum):
    input = "input"
    context = "context"
    intent = "intent"
    clarify = "clarify"
    approval = "approval"
    tool = "tool"
    verify = "verify"
    result = "result"
    error = "error"


# ---------------------------------------------------------------------------
# понимание запроса
# ---------------------------------------------------------------------------

class ActiveContext(_Model):
    window_title: str = ""
    process: str = ""
    lang: str = "ru"                  # ru | uz | ja | en
    ui_mode: str = ""                 # режим интерфейса: home, study, video…
    assistant_mode: str = ""          # работа, учёба, игра…
    in_game: bool = False


class IntentPlan(_Model):
    goal: str = Field("", description="итоговая цель простыми словами")
    domain: Domain = Domain.chat
    active_context: ActiveContext = Field(default_factory=ActiveContext)
    risk_level: RiskLevel = RiskLevel.safe
    confidence: float = Field(0.0, ge=0.0, le=1.0)
    missing_slots: list[str] = Field(default_factory=list)
    tool: Optional[str] = None
    arguments: dict[str, Any] = Field(default_factory=dict)
    plan_steps: list[str] = Field(default_factory=list, description="короткий план для составных задач (dry-run)")
    expected_artifact: Optional[str] = Field(None, description="что должно получиться в итоге: файл, окно, текст…")
    clarifying_question: Optional[str] = None
    options: list[str] = Field(default_factory=list, description="2–3 кнопки выбора при уточнении")
    reply: Optional[str] = Field(None, description="готовый ответ, если инструменты не нужны")
    source: str = "llm"               # fast | llm | offline | clarified

    @field_validator("confidence", mode="before")
    @classmethod
    def _clip(cls, v):
        try:
            return max(0.0, min(1.0, float(v)))
        except (TypeError, ValueError):
            return 0.0

    @field_validator("domain", mode="before")
    @classmethod
    def _domain(cls, v):
        if isinstance(v, Domain):
            return v
        try:
            return Domain(str(v).strip().lower())
        except ValueError:
            return Domain.chat

    @field_validator("risk_level", mode="before")
    @classmethod
    def _risk(cls, v):
        if isinstance(v, RiskLevel):
            return v
        try:
            return RiskLevel(str(v).strip().lower())
        except ValueError:
            return RiskLevel.confirm_required         # непонятный риск = как опасный: лучше спросить

    @field_validator("missing_slots", "plan_steps", "options", mode="before")
    @classmethod
    def _list(cls, v):
        if v in (None, ""):
            return []
        return [str(x) for x in v] if isinstance(v, (list, tuple)) else [str(v)]

    @field_validator("arguments", mode="before")
    @classmethod
    def _args(cls, v):
        return v if isinstance(v, dict) else {}

    @property
    def needs_clarification(self) -> bool:
        return bool(self.missing_slots) or bool(self.clarifying_question)


# ---------------------------------------------------------------------------
# проверка результата
# ---------------------------------------------------------------------------

class CheckItem(_Model):
    name: str
    passed: bool
    detail: str = ""


class VerificationResult(_Model):
    ok: bool
    checks: list[CheckItem] = Field(default_factory=list)
    verdict: str = ""
    retry_hint: str = ""              # что исправить при повторе

    @classmethod
    def from_checks(cls, checks: list[CheckItem]) -> "VerificationResult":
        failed = [c for c in checks if not c.passed]
        return cls(ok=not failed, checks=checks,
                   verdict="Проверено" if not failed else "Не прошло: " + "; ".join(f"{c.name} ({c.detail})" for c in failed),
                   retry_hint="; ".join(f"{c.name}: {c.detail}" for c in failed))


# ---------------------------------------------------------------------------
# задачи и подтверждения
# ---------------------------------------------------------------------------

class ApprovalRequest(_Model):
    id: str = Field(default_factory=lambda: new_id("ap_"))
    task_id: str = ""
    title: str
    preview: dict[str, Any] = Field(default_factory=dict)     # что именно будет сделано: адресат, текст, пути…
    risk: RiskLevel = RiskLevel.confirm_required
    created: float = Field(default_factory=time.time)
    expires_at: float = Field(default_factory=lambda: time.time() + 120)
    decision: Decision = Decision.pending
    channels: list[str] = Field(default_factory=lambda: ["ui", "telegram"])
    rollback: Optional[str] = Field(None, description="точка отката/бэкап, созданные перед действием")

    @property
    def expired(self) -> bool:
        return time.time() > self.expires_at


class TaskItem(_Model):
    id: str = Field(default_factory=lambda: new_id("t_"))
    title: str
    kind: str = "generic"
    status: TaskStatus = TaskStatus.queued
    progress: int = Field(0, ge=0, le=100)
    message: str = ""
    source: str = "voice"             # voice | telegram | ui | cloud | engine
    domain: Domain = Domain.chat
    priority: int = 5                 # меньше = раньше
    created: float = Field(default_factory=time.time)
    started: Optional[float] = None
    finished: Optional[float] = None
    result: Optional[str] = None
    error: Optional[str] = None
    cancel_requested: bool = False
    approval_id: Optional[str] = None
    trace_id: str = ""
    meta: dict[str, Any] = Field(default_factory=dict)

    @field_validator("progress", mode="before")
    @classmethod
    def _pct(cls, v):
        try:
            return max(0, min(100, int(v)))
        except (TypeError, ValueError):
            return 0

    @property
    def finished_ok(self) -> bool:
        return self.status == TaskStatus.done


# ---------------------------------------------------------------------------
# трассировка
# ---------------------------------------------------------------------------

class TraceEvent(_Model):
    trace_id: str
    stage: Stage
    ts: float = Field(default_factory=time.time)
    nodes: list[Node] = Field(default_factory=list)           # какие источники участвуют сейчас
    detail: str = ""
    ok: bool = True
    ms: Optional[int] = None
    data: dict[str, Any] = Field(default_factory=dict)


# ---------------------------------------------------------------------------
# шаги действий и журнал косяков («где и что накосячил»)
# ---------------------------------------------------------------------------

class StepStatus(str, Enum):
    passed = "passed"
    retried = "retried"            # прошёл, но не с первой попытки
    failed = "failed"
    cancelled = "cancelled"
    needs_approval = "needs_approval"
    unverified = "unverified"      # действие сделано, но проверить результат нечем (честно, а не «готово»)
    skipped = "skipped"


class StepTrace(_Model):
    step_id: str
    module: str = ""
    action_or_tool: str = ""
    pre_condition: str = ""
    post_condition: str = ""
    actual_result: str = ""
    status: StepStatus = StepStatus.passed
    attempts: int = 1
    ms: int = 0
    root_cause_code: str = ""
    human_reason: str = ""
    fix_hint: str = ""


class DiagnosticFailure(_Model):
    """Один косяк: какое действие, на каком шаге оборвалось, почему и что с этим делать."""
    id: str = Field(default_factory=lambda: new_id("df_"))
    ts: float = Field(default_factory=time.time)
    action: str = ""                 # «открыть чат в Telegram»
    module: str = ""
    step_id: str = ""
    root_cause_code: str = ""        # chat_not_found | window_not_ready | wrong_chat_opened | post_condition_failed | not_playing | …
    human_reason: str = ""
    fix_hint: str = ""
    steps: list[StepTrace] = Field(default_factory=list)
    trace_id: str = ""
    fixed: bool = False              # отметка «исправлено» (после фикса кода или ручного разбора)


class UserPreferenceRule(_Model):
    """«Как люблю» (do) и «чего не надо» (dont): подмешивается в контекст движка."""
    id: str = Field(default_factory=lambda: new_id("pr_"))
    kind: str = "do"
    text: str
    scope: str = "*"                 # домен или «*»
    created: float = Field(default_factory=time.time)

    @field_validator("kind", mode="before")
    @classmethod
    def _kind(cls, v):
        return v if v in ("do", "dont") else "do"

    @field_validator("text", mode="before")
    @classmethod
    def _text(cls, v):
        v = str(v or "").strip()
        if not v:
            raise ValueError("пустое правило")
        return v[:300]
