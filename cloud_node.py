"""Windows-нода Jarvis: ноутбук забирает команды из Cloud Core (VPS 24/7) и возвращает честный результат.

Цикл: пульс -> claim (long-poll до 25 с) -> локальная проверка политики -> выполнение через обычный маршрут Джарвиса ->
результат: done | failed (с косяком: шаг, причина, подсказка) | needs_approval (локальный движок требует «Да»).

* Финансы, пароли и сдача экзаменов отклоняются и здесь, даже если облако по ошибке их пропустило.
* Если локальный движок открыл карточку подтверждения, а в облаке на эту задачу «Да» ещё не было — карточка
  закрывается, задача уходит в облако как needs_approval (карточка появится в панели и Telegram).
  Если «Да» в облаке уже нажато — локальная карточка подтверждается.
* Ошибки сети не роняют цикл: пауза растёт 2 -> 60 с.
"""

from __future__ import annotations

import logging
import socket
import threading
import time
from typing import Any, Callable, Optional

log = logging.getLogger("cloud_node")


class CloudNode:
    def __init__(self, base_url: str, token: str, execute: Callable[[str], str], *, name: str = "",
                 forbidden: Callable[[str], bool] = lambda t: False,
                 approvals: Callable[[], list[str]] = lambda: [], approve: Callable[[str], Any] = lambda a: None,
                 deny: Callable[[str], Any] = lambda a: None, defects: Optional[Callable[[Callable[[dict], None]], Callable[[], None]]] = None,
                 http: Any = None, sleep: Callable[[float], None] = time.sleep, info: Callable[[], dict] = dict):
        self.base, self.token = base_url.rstrip("/"), token
        self.name = name or socket.gethostname()[:40]
        self.execute, self.forbidden = execute, forbidden
        self.approvals, self.approve, self.deny, self.defects = approvals, approve, deny, defects
        self.sleep, self.info = sleep, info
        if http is None:
            import requests
            http = requests.Session()
        self.http = http
        self.stop_event = threading.Event()
        self.state = {"online": False, "error": "", "last_task": "", "done": 0, "failed": 0}

    # --- HTTP -----------------------------------------------------------------
    def _post(self, path: str, body: dict, timeout: float = 15.0):
        body = {"node": self.name, **body}
        return self.http.post(self.base + path, json=body, timeout=timeout, headers={"Authorization": f"Bearer {self.token}"})

    def heartbeat(self) -> bool:
        r = self._post("/api/node/heartbeat", {"info": self.info()})
        if r.status_code == 401:
            raise PermissionError("облако не принимает токен ноды")
        return r.status_code == 200

    def claim(self, wait: float = 25.0) -> Optional[dict]:
        r = self._post("/api/node/claim", {"wait": wait, "info": self.info()}, timeout=wait + 15)
        if r.status_code == 401:
            raise PermissionError("облако не принимает токен ноды")
        if r.status_code == 204:
            return None
        r.raise_for_status()
        return (r.json() or {}).get("task")

    def report(self, task_id: str, status: str, result: str, defect: Optional[dict] = None) -> bool:
        for attempt in range(3):                     # результат важнее всего: несколько попыток
            try:
                r = self._post("/api/node/result", {"id": task_id, "status": status, "result": result[:3900], "defect": defect})
                return r.status_code == 200
            except OSError:
                self.sleep(2 * (attempt + 1))
        return False

    # --- выполнение -----------------------------------------------------------
    def run_task(self, task: dict) -> tuple[str, str, Optional[dict]]:
        """(status, result, defect) для одной задачи облака."""
        text = (task.get("text") or "").strip()
        if not text:
            return "failed", "Пустая команда.", {"root_cause_code": "empty_command", "human_reason": "облако прислало пустую команду"}
        if self.forbidden(text):
            return "failed", "Этого я не делаю ни при каких настройках.", {
                "root_cause_code": "forbidden_locally", "step_id": "policy",
                "human_reason": "команда попадает под запрет (деньги, пароли, экзамены)", "fix_hint": "Сделайте это сами"}
        seen: list[dict] = []
        unsubscribe = self.defects(lambda e: seen.append(e)) if self.defects else (lambda: None)
        before = set(self.approvals())
        try:
            reply = self.execute(text) or ""
        except Exception as e:  # noqa: BLE001 — сбой навыка = провал задачи с причиной
            log.exception("задача облака упала")
            return "failed", "Команда упала с ошибкой.", {"root_cause_code": "exception", "step_id": "execute",
                                                         "human_reason": f"{type(e).__name__}: {e}"[:200]}
        finally:
            unsubscribe()
        new = [a for a in self.approvals() if a not in before]
        if new:
            if task.get("approved"):
                for a in new:
                    self.approve(a)
                return "done", reply or "Подтверждено и выполнено.", None
            for a in new:
                self.deny(a)
            return "needs_approval", reply or "Нужно подтверждение.", None
        defects = [e.get("defect") or e for e in seen if (e.get("type") in (None, "defect"))]
        if defects:
            d = defects[-1]
            return "failed", reply or d.get("human_reason") or "Не выполнено.", {
                k: d.get(k) for k in ("root_cause_code", "step_id", "module", "human_reason", "fix_hint", "action")}
        if not reply.strip():
            return "failed", "Джарвис не понял команду.", {"root_cause_code": "not_understood", "step_id": "route",
                                                           "human_reason": "ни навык, ни ИИ не ответили",
                                                           "fix_hint": "Переформулируйте команду"}
        return "done", reply, None

    def step(self, wait: float = 25.0) -> Optional[str]:
        """Один цикл: забрать задачу, выполнить, отчитаться. Возвращает статус или None (задач нет)."""
        task = self.claim(wait)
        if not task:
            return None
        self.state["last_task"] = task.get("text", "")[:80]
        status, result, defect = self.run_task(task)
        self.report(task["id"], status, result, defect)
        if status in ("done", "failed"):
            self.state[status] += 1
        return status

    def loop(self) -> None:
        backoff = 2.0
        while not self.stop_event.is_set():
            try:
                self.step()
                self.state.update(online=True, error="")
                backoff = 2.0
            except PermissionError as e:
                self.state.update(online=False, error=str(e))
                log.error("облако: %s — нода остановлена", e)
                return
            except Exception as e:  # noqa: BLE001 — сеть/облако недоступны: ждать и пробовать снова
                self.state.update(online=False, error=type(e).__name__)
                self.stop_event.wait(backoff)
                backoff = min(backoff * 2, 60.0)

    def start(self) -> threading.Thread:
        t = threading.Thread(target=self.loop, name="cloud-node", daemon=True)
        t.start()
        return t

    def stop(self) -> None:
        self.stop_event.set()
