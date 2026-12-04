"""Единая очередь фоновых задач: статусы, прогресс, реальная отмена («Стоп»), подтверждения и события для 3D UI.

Жизненный цикл: queued → running (0–100 %) → waiting_approval ↔ running → done | failed | cancelled.

Отмена кооперативная, но мгновенная для наблюдателя: `cancel()` сразу переводит задачу в `cancelled`, взводит
`cancel_event` и будит все ожидания (пауза `ctx.wait`, ожидание подтверждения). Код задачи обязан изредка вызывать
`ctx.check_cancel()` или ждать через `ctx.wait()`; результат отменённой задачи отбрасывается и статус не перезаписывается.
"""

from __future__ import annotations

import heapq
import itertools
import json
import logging
import os
import threading
import time
from collections import deque
from pathlib import Path
from typing import Any, Callable, Optional

from cognition.schemas import (FINAL_STATUSES, ApprovalRequest, Decision, Domain, Stage, TaskItem, TaskStatus,
                               TraceEvent)

log = logging.getLogger("jarvis.queue")


class TaskCancelled(Exception):
    """Задачу остановили кнопкой «Стоп» (или Telegram)."""


class TaskContext:
    """Что получает функция задачи: токен отмены, прогресс, подтверждение, трассировка."""

    def __init__(self, queue: "TaskQueue", task: TaskItem, cancel_event: threading.Event):
        self._q, self.task, self.cancel_event = queue, task, cancel_event

    @property
    def cancelled(self) -> bool:
        return self.cancel_event.is_set()

    def check_cancel(self) -> None:
        if self.cancel_event.is_set():
            raise TaskCancelled(self.task.id)

    def progress(self, pct: int, message: str = "") -> None:
        self.check_cancel()
        self._q._set(self.task.id, progress=pct, **({"message": message} if message else {}))

    def wait(self, seconds: float) -> None:
        """Пауза, которую «Стоп» прерывает сразу. Бросает TaskCancelled."""
        if self.cancel_event.wait(seconds):
            raise TaskCancelled(self.task.id)

    def require_approval(self, request: ApprovalRequest, timeout: Optional[float] = None) -> bool:
        return self._q._await_approval(self, request, timeout)

    def trace(self, stage: Stage, detail: str = "", **kw: Any) -> None:
        self._q._emit({"type": "trace", "trace": TraceEvent(trace_id=self.task.trace_id or self.task.id, stage=stage,
                                                            detail=detail, **kw).model_dump(mode="json")})


class _Entry:
    __slots__ = ("task", "fn", "cancel", "done", "timeout", "timer")

    def __init__(self, task: TaskItem, fn: Callable[[TaskContext], Any], timeout: Optional[float]):
        self.task, self.fn, self.timeout = task, fn, timeout
        self.cancel = threading.Event()
        self.done = threading.Event()
        self.timer: Optional[threading.Timer] = None


class TaskQueue:
    def __init__(self, workers: int = 2, persist_path: Optional[Path] = None, history: int = 100):
        self._lock = threading.RLock()
        self._cv = threading.Condition(self._lock)
        self._heap: list[tuple[int, int, str]] = []
        self._seq = itertools.count()
        self._entries: dict[str, _Entry] = {}
        self._approvals: dict[str, tuple[ApprovalRequest, threading.Event]] = {}
        self._listeners: list[Callable[[dict], None]] = []
        self._history: deque[TaskItem] = deque(maxlen=history)
        self._persist = persist_path
        self._stop = False
        self._threads: list[threading.Thread] = []
        self._workers = max(1, workers)
        self._load()

    # --- жизнь -----------------------------------------------------------------
    def start(self) -> "TaskQueue":
        with self._lock:
            if self._threads:
                return self
            self._stop = False
            for i in range(self._workers):
                t = threading.Thread(target=self._worker, name=f"task-worker-{i}", daemon=True)
                t.start()
                self._threads.append(t)
        return self

    def shutdown(self, wait: float = 2.0) -> None:
        with self._cv:
            self._stop = True
            for e in self._entries.values():
                e.cancel.set()
            for _, ev in self._approvals.values():
                ev.set()
            self._cv.notify_all()
        for t in self._threads:
            t.join(wait)
        self._threads.clear()

    # --- события ---------------------------------------------------------------
    def subscribe(self, fn: Callable[[dict], None]) -> None:
        self._listeners.append(fn)

    def _emit(self, event: dict) -> None:
        for fn in list(self._listeners):
            try:
                fn(event)
            except Exception:  # noqa: BLE001 — слушатель (окно, 3D) не должен ломать очередь
                log.exception("слушатель очереди упал")

    def _publish(self, task: TaskItem) -> None:
        self._emit({"type": "task", "task": task.model_dump(mode="json")})

    # --- постановка ------------------------------------------------------------
    def submit(self, title: str, fn: Callable[[TaskContext], Any], *, kind: str = "generic", source: str = "engine",
               domain: Domain = Domain.chat, priority: int = 5, timeout: Optional[float] = None,
               trace_id: str = "", meta: Optional[dict] = None, dedupe_key: str = "") -> TaskItem:
        """dedupe_key: пока задача с тем же ключом не завершена, повтор возвращает её же (двойное срабатывание
        микрофона, повтор из Telegram, ретрай облака) — второй копии действия не будет."""
        meta = dict(meta or {})
        if dedupe_key:
            meta["dedupe_key"] = dedupe_key
        task = TaskItem(title=title, kind=kind, source=source, domain=domain, priority=priority,
                        trace_id=trace_id, meta=meta)
        entry = _Entry(task, fn, timeout)
        with self._cv:
            if dedupe_key:
                same = next((e for e in self._entries.values()
                             if e.task.meta.get("dedupe_key") == dedupe_key and e.task.status not in FINAL_STATUSES), None)
                if same:
                    return same.task.model_copy()
            self._entries[task.id] = entry
            heapq.heappush(self._heap, (priority, next(self._seq), task.id))
            self._cv.notify()
        self._publish(task)
        return task.model_copy()

    # --- чтение ----------------------------------------------------------------
    def get(self, task_id: str) -> Optional[TaskItem]:
        with self._lock:
            e = self._entries.get(task_id)
            if e:
                return e.task.model_copy()
            return next((t.model_copy() for t in self._history if t.id == task_id), None)

    def snapshot(self) -> list[TaskItem]:
        """Активные задачи, затем недавно завершённые (новые сверху)."""
        with self._lock:
            live = sorted((e.task for e in self._entries.values()), key=lambda t: (t.priority, t.created))
            return [t.model_copy() for t in live] + [t.model_copy() for t in reversed(self._history)]

    def active(self) -> list[TaskItem]:
        return [t for t in self.snapshot() if t.status not in FINAL_STATUSES]

    def wait_for(self, task_id: str, timeout: float = 5.0) -> Optional[TaskItem]:
        with self._lock:
            e = self._entries.get(task_id)
        if e and not e.done.wait(timeout):
            return self.get(task_id)
        return self.get(task_id)

    # --- изменение -------------------------------------------------------------
    def _set(self, task_id: str, **changes: Any) -> Optional[TaskItem]:
        with self._lock:
            e = self._entries.get(task_id)
            if not e or e.task.status in FINAL_STATUSES:
                return None
            for k, v in changes.items():
                setattr(e.task, k, v)
            snap = e.task.model_copy()
        self._publish(snap)
        return snap

    def _finish(self, entry: _Entry, status: TaskStatus, *, result: Optional[str] = None, error: Optional[str] = None) -> bool:
        """Переход в конечный статус. Только один раз: кто первым — того и статус (отмена не затирается результатом)."""
        with self._lock:
            t = entry.task
            if t.status in FINAL_STATUSES:
                return False
            t.status = status
            t.finished = time.time()
            if status == TaskStatus.done:
                t.progress = 100
            t.result, t.error = result, error
            snap = t.model_copy()
            self._history.append(snap)
            self._entries.pop(t.id, None)
            if entry.timer:
                entry.timer.cancel()
        entry.done.set()
        self._publish(snap)
        self._save()
        return True

    def cancel(self, task_id: str, reason: str = "остановлено пользователем") -> bool:
        """«Стоп»: из очереди убирает сразу, у работающей задачи будит все ожидания. Статус `cancelled` ставится мгновенно."""
        with self._cv:
            entry = self._entries.get(task_id)
            if not entry or entry.task.status in FINAL_STATUSES:
                return False
            entry.task.cancel_requested = True
            entry.cancel.set()
            for ap_id, (req, ev) in list(self._approvals.items()):
                if req.task_id == task_id:
                    req.decision = Decision.denied
                    ev.set()
            self._cv.notify_all()
        return self._finish(entry, TaskStatus.cancelled, error=reason)

    def cancel_all(self) -> int:
        with self._lock:
            ids = list(self._entries)
        return sum(1 for i in ids if self.cancel(i))

    # --- подтверждения ---------------------------------------------------------
    def pending_approvals(self) -> list[ApprovalRequest]:
        with self._lock:
            return [r.model_copy() for r, ev in self._approvals.values() if r.decision == Decision.pending and not r.expired]

    def _decide(self, approval_id: str, decision: Decision) -> bool:
        with self._lock:
            item = self._approvals.get(approval_id)
            if not item or item[0].decision != Decision.pending:
                return False
            if item[0].expired:
                item[0].decision = Decision.expired
                item[1].set()
                return False
            item[0].decision = decision
            item[1].set()
        return True

    def approve(self, approval_id: str) -> bool:
        return self._decide(approval_id, Decision.approved)

    def deny(self, approval_id: str) -> bool:
        return self._decide(approval_id, Decision.denied)

    def _await_approval(self, ctx: TaskContext, request: ApprovalRequest, timeout: Optional[float]) -> bool:
        request.task_id = ctx.task.id
        ev = threading.Event()
        with self._lock:
            self._approvals[request.id] = (request, ev)
        self._set(ctx.task.id, status=TaskStatus.waiting_approval, approval_id=request.id, message="Жду подтверждения")
        self._emit({"type": "approval", "approval": request.model_dump(mode="json")})
        wait = max(0.0, request.expires_at - time.time()) if timeout is None else timeout
        ev.wait(wait)
        with self._lock:
            if request.decision == Decision.pending:
                request.decision = Decision.expired
            decision = request.decision
            self._approvals.pop(request.id, None)
        self._emit({"type": "approval", "approval": request.model_dump(mode="json")})
        ctx.check_cancel()
        self._set(ctx.task.id, status=TaskStatus.running, approval_id=None,
                  message="Подтверждено" if decision == Decision.approved else "Отказано")
        return decision == Decision.approved

    # --- рабочие потоки ----------------------------------------------------------
    def _next(self) -> Optional[_Entry]:
        with self._cv:
            while not self._stop:
                while self._heap:
                    _, _, tid = heapq.heappop(self._heap)
                    e = self._entries.get(tid)
                    if e and e.task.status == TaskStatus.queued:
                        e.task.status = TaskStatus.running
                        e.task.started = time.time()
                        return e
                self._cv.wait(0.5)
        return None

    def _worker(self) -> None:
        while True:
            entry = self._next()
            if entry is None:
                return
            self._publish(entry.task.model_copy())
            if entry.timeout:
                def on_timeout(e=entry):
                    e.cancel.set()
                    self._finish(e, TaskStatus.failed, error=f"превышено время: {e.timeout:.0f} с")
                entry.timer = threading.Timer(entry.timeout, on_timeout)
                entry.timer.daemon = True
                entry.timer.start()
            ctx = TaskContext(self, entry.task, entry.cancel)
            try:
                out = entry.fn(ctx)
                text = out.get("text") if isinstance(out, dict) else (None if out is None else str(out))
                if entry.cancel.is_set():
                    self._finish(entry, TaskStatus.cancelled, error="остановлено пользователем")
                else:
                    self._finish(entry, TaskStatus.done, result=text)
            except TaskCancelled:
                self._finish(entry, TaskStatus.cancelled, error="остановлено пользователем")
            except Exception as e:  # noqa: BLE001 — упавшая задача не должна ронять рабочий поток
                log.exception("задача %s упала", entry.task.id)
                self._finish(entry, TaskStatus.failed, error=f"{e.__class__.__name__}: {e}"[:300])

    # --- сохранение истории -------------------------------------------------------
    def _save(self) -> None:
        if not self._persist:
            return
        try:
            data = [t.model_dump(mode="json") for t in self._history]
            self._persist.parent.mkdir(parents=True, exist_ok=True)
            tmp = self._persist.with_suffix(".tmp")
            tmp.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
            os.replace(tmp, self._persist)
        except OSError:
            log.warning("не удалось сохранить историю задач")

    def _load(self) -> None:
        if not self._persist or not self._persist.exists():
            return
        try:
            for d in json.loads(self._persist.read_text(encoding="utf-8")):
                self._history.append(TaskItem(**d))
        except (OSError, ValueError):
            log.warning("история задач повреждена, начинаю заново")


_QUEUE: Optional[TaskQueue] = None


def get_queue() -> TaskQueue:
    global _QUEUE
    if _QUEUE is None:
        try:
            import core
            path = core.DATA / "task_history.json"
        except Exception:  # noqa: BLE001
            path = None
        _QUEUE = TaskQueue(persist_path=path).start()
    return _QUEUE
