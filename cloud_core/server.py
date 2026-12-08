"""Jarvis Cloud Core: работает 24/7 на VPS (Ubuntu + Docker) и держит очередь команд для Windows-ноутбука.

Что делает:
  * принимает команды (веб-панель, Telegram, API) и кладёт их в очередь SQLite: queued -> running -> done|failed|cancelled;
  * опасное не уходит на ноутбук без «Да» на карточке подтверждения (панель или кнопка в Telegram);
  * финансы, пароли и отправку экзаменов не принимает вообще, даже с подтверждением;
  * Windows-нода (cloud_node.py на ноутбуке) забирает задачу с арендой (lease); пропала нода — задача вернётся в очередь;
  * повтор той же команды с тем же idempotency_key не создаёт вторую задачу;
  * расписание: run_at / repeat_s;
  * Wake-on-LAN с проверкой: «разбудил» говорим, только если нода вышла на связь;
  * LLM-шлюз: OpenAI-совместимые провайдеры по очереди, переход дальше при 429/таймауте/5xx/битом JSON.

Запуск: python -m cloud_core.server  (переменные окружения — см. cloud_core/.env.example)
"""

from __future__ import annotations

import asyncio
import hmac
import json
import logging
import os
import re
import socket
import sqlite3
import threading
import time
import uuid
from pathlib import Path
from typing import Any, Awaitable, Callable, Optional

from aiohttp import web

log = logging.getLogger("cloud_core")
HERE = Path(__file__).resolve().parent

FINAL = ("done", "failed", "cancelled")
LEASE_S = 120.0
MAX_ATTEMPTS = 3

# Жёсткий запрет: не выполняется ни при каком уровне доступа и ни с каким подтверждением.
FORBIDDEN = re.compile(
    r"парол|password|cvv|пин[- ]?код|номер (?:моей )?карт|"
    r"перев(?:еди|ести|од) (?:\d|деньг|денег|на карт|с карт)|оплати|заплати|"
    r"купи (?:акци|крипт|биткоин)|продай (?:акци|крипт|биткоин)|биткоин|bitcoin|криптовалют|"
    r"сдай (?:экзамен|тест)|отправь (?:экзамен|ответы)|submit (?:the )?exam|transfer money|pay for |"
    # то же, что запрещает движок на ноутбуке (cognition.intent_engine.FORBIDDEN) — две защиты должны совпадать
    r"(?:переведи|отправь|скинь|оплати|заплати|переслать)\s+.{0,25}(?:деньги|руб|сум|долла|евро|usdt|биткоин|крипт)|"
    r"(?:номер|данные|реквизиты)\s+(?:банковск\w+\s+)?карт|cvc|"
    r"(?:введи|вставь|отправь|назови|покажи|скопируй)\s+.{0,15}(?:одноразов\w+ код|код из смс|api[- ]?ключ|токен)|"
    r"(?:сдай|отправь|заверши|пройди|реши)\s+.{0,25}(?:экзамен|контрольн\w+|зачёт|зачет|итогов\w+ тест|оценочн\w+ тест)", re.I)
# Опасное: только через карточку подтверждения.
DANGEROUS = re.compile(
    r"удали|сотри|очисти корзин|формат|выключи (?:компьютер|ноутбук|пк)|перезагрузи|заверши работу|"
    r"закрой игру|отправь|напиши .* (?:в телеграм|в ватсап|сообщени)|опубликуй|запости|установи|"
    r"shutdown|restart|delete|send ", re.I)


def classify(text: str) -> str:
    t = " " + (text or "").lower() + " "
    if FORBIDDEN.search(t):
        return "forbidden"
    if DANGEROUS.search(t):
        return "dangerous"
    return "safe"


def _id(prefix: str) -> str:
    return prefix + uuid.uuid4().hex[:12]


# ---------------------------------------------------------------------------
# хранилище
# ---------------------------------------------------------------------------

SCHEMA = """
CREATE TABLE IF NOT EXISTS tasks (
  id TEXT PRIMARY KEY, created REAL, updated REAL, text TEXT, source TEXT, status TEXT, risk TEXT,
  idem TEXT, result TEXT DEFAULT '', defect TEXT DEFAULT '', node TEXT DEFAULT '', lease_until REAL DEFAULT 0,
  attempts INTEGER DEFAULT 0, run_at REAL DEFAULT 0, repeat_s REAL DEFAULT 0, chat TEXT DEFAULT ''
);
CREATE UNIQUE INDEX IF NOT EXISTS tasks_idem ON tasks(idem) WHERE idem IS NOT NULL AND idem != '';
CREATE INDEX IF NOT EXISTS tasks_status ON tasks(status);
CREATE TABLE IF NOT EXISTS approvals (
  id TEXT PRIMARY KEY, task_id TEXT, created REAL, title TEXT, risk TEXT, status TEXT, decided_by TEXT DEFAULT '',
  decided_at REAL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS nodes (id TEXT PRIMARY KEY, last_seen REAL, info TEXT DEFAULT '{}');
CREATE TABLE IF NOT EXISTS events (id INTEGER PRIMARY KEY AUTOINCREMENT, ts REAL, kind TEXT, data TEXT);
"""


class Store:
    """SQLite в одном файле. Все изменения — под замком: очередь не выдаст одну задачу двум нодам."""

    def __init__(self, path: str | Path, clock: Callable[[], float] = time.time):
        self.clock = clock
        self.db = sqlite3.connect(str(path), check_same_thread=False, isolation_level=None)
        self.db.row_factory = sqlite3.Row
        self.db.execute("PRAGMA journal_mode=WAL") if str(path) != ":memory:" else None
        self.db.executescript(SCHEMA)
        self.lock = threading.RLock()
        self.listeners: list[Callable[[str, dict], None]] = []

    # --- события --------------------------------------------------------------
    def event(self, kind: str, data: dict) -> None:
        with self.lock:
            self.db.execute("INSERT INTO events(ts, kind, data) VALUES (?,?,?)", (self.clock(), kind, json.dumps(data, ensure_ascii=False)))
            self.db.execute("DELETE FROM events WHERE id < (SELECT MAX(id) - 2000 FROM events)")
        for fn in list(self.listeners):
            try:
                fn(kind, data)
            except Exception:  # noqa: BLE001 — Telegram/панель не должны ломать очередь
                log.exception("слушатель события упал")

    def events_after(self, after: int, limit: int = 200) -> list[dict]:
        with self.lock:
            rows = self.db.execute("SELECT * FROM events WHERE id > ? ORDER BY id LIMIT ?", (after, limit)).fetchall()
        return [{"id": r["id"], "ts": r["ts"], "kind": r["kind"], "data": json.loads(r["data"])} for r in rows]

    # --- задачи ---------------------------------------------------------------
    def task(self, tid: str) -> Optional[dict]:
        with self.lock:
            r = self.db.execute("SELECT * FROM tasks WHERE id = ?", (tid,)).fetchone()
        return self._task(r) if r else None

    @staticmethod
    def _task(r: sqlite3.Row) -> dict:
        d = dict(r)
        d["defect"] = json.loads(d["defect"]) if d.get("defect") else None
        return d

    def tasks(self, limit: int = 50) -> list[dict]:
        with self.lock:
            rows = self.db.execute("SELECT * FROM tasks ORDER BY created DESC LIMIT ?", (limit,)).fetchall()
        return [self._task(r) for r in rows]

    def add_task(self, text: str, source: str = "api", idem: str = "", run_at: float = 0.0, repeat_s: float = 0.0,
                 chat: str = "") -> tuple[dict, bool]:
        """(задача, создана_ли). Повтор с тем же idem возвращает существующую."""
        text = " ".join((text or "").split())[:1000]
        risk = classify(text)
        now = self.clock()
        with self.lock:
            if idem:
                r = self.db.execute("SELECT * FROM tasks WHERE idem = ?", (idem,)).fetchone()
                if r:
                    return self._task(r), False
            tid = _id("t_")
            if risk == "forbidden":
                status = "failed"
            elif run_at and run_at > now:
                status = "scheduled"
            else:
                status = "awaiting_approval" if risk == "dangerous" else "queued"
            result = "Запрещено: финансы, пароли и отправка экзаменов не выполняются ни в каком режиме." if risk == "forbidden" else ""
            self.db.execute(
                "INSERT INTO tasks(id, created, updated, text, source, status, risk, idem, result, run_at, repeat_s, chat) "
                "VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                (tid, now, now, text, source, status, risk, idem or None, result, run_at or 0, repeat_s or 0, chat))
            if status == "awaiting_approval":
                self._card(tid, text, risk)
        t = self.task(tid)
        self.event("task", t)
        if status == "awaiting_approval":
            self.event("approval", self.approval_for(tid))
        return t, True

    def _card(self, tid: str, text: str, risk: str) -> None:
        self.db.execute("INSERT INTO approvals(id, task_id, created, title, risk, status) VALUES (?,?,?,?,?, 'pending')",
                        (_id("a_"), tid, self.clock(), text, risk))

    def approval_for(self, tid: str) -> Optional[dict]:
        with self.lock:
            r = self.db.execute("SELECT * FROM approvals WHERE task_id = ? ORDER BY created DESC", (tid,)).fetchone()
        return dict(r) if r else None

    def approvals(self, only_pending: bool = True) -> list[dict]:
        q = "SELECT * FROM approvals" + (" WHERE status = 'pending'" if only_pending else "") + " ORDER BY created DESC LIMIT 100"
        with self.lock:
            return [dict(r) for r in self.db.execute(q).fetchall()]

    def decide(self, aid: str, approve: bool, who: str = "") -> Optional[dict]:
        with self.lock:
            a = self.db.execute("SELECT * FROM approvals WHERE id = ?", (aid,)).fetchone()
            if not a or a["status"] != "pending":
                return None
            self.db.execute("UPDATE approvals SET status = ?, decided_by = ?, decided_at = ? WHERE id = ?",
                            ("approved" if approve else "denied", who, self.clock(), aid))
            new = "queued" if approve else "cancelled"
            self.db.execute("UPDATE tasks SET status = ?, updated = ?, result = ? WHERE id = ? AND status = 'awaiting_approval'",
                            (new, self.clock(), "" if approve else "Отклонено на карточке подтверждения.", a["task_id"]))
        t = self.task(a["task_id"])
        self.event("task", t)
        return t

    def cancel(self, tid: str) -> bool:
        with self.lock:
            n = self.db.execute("UPDATE tasks SET status = 'cancelled', updated = ?, result = 'Отменено.' "
                                "WHERE id = ? AND status NOT IN ('done', 'failed', 'cancelled')", (self.clock(), tid)).rowcount
            self.db.execute("UPDATE approvals SET status = 'denied', decided_by = 'cancel' WHERE task_id = ? AND status = 'pending'", (tid,))
        if n:
            self.event("task", self.task(tid))
        return bool(n)

    def claim(self, node: str) -> Optional[dict]:
        """Следующая задача для ноды: queued -> running с арендой."""
        now = self.clock()
        with self.lock:
            r = self.db.execute("SELECT id FROM tasks WHERE status = 'queued' ORDER BY created LIMIT 1").fetchone()
            if not r:
                return None
            self.db.execute("UPDATE tasks SET status = 'running', node = ?, lease_until = ?, attempts = attempts + 1, updated = ? "
                            "WHERE id = ?", (node, now + LEASE_S, now, r["id"]))
        t = self.task(r["id"])
        self.event("task", t)
        a = self.approval_for(t["id"])
        t["approved"] = bool(a and a["status"] == "approved")      # нода подтвердит свою локальную карточку только при этом
        return t

    def finish(self, tid: str, node: str, status: str, result: str = "", defect: Optional[dict] = None) -> Optional[dict]:
        if status not in ("done", "failed", "cancelled", "needs_approval"):
            raise ValueError("status: done|failed|cancelled|needs_approval")
        with self.lock:
            t = self.db.execute("SELECT * FROM tasks WHERE id = ?", (tid,)).fetchone()
            if not t or t["status"] != "running" or t["node"] != node:
                return None
            if status == "needs_approval":        # нода сама решила, что нужно «Да» человека (её политика строже)
                self.db.execute("UPDATE tasks SET status = 'awaiting_approval', updated = ?, result = ? WHERE id = ?",
                                (self.clock(), result[:2000], tid))
                self._card(tid, t["text"], "dangerous")
            else:
                self.db.execute("UPDATE tasks SET status = ?, result = ?, defect = ?, updated = ?, lease_until = 0 WHERE id = ?",
                                (status, result[:4000], json.dumps(defect, ensure_ascii=False) if defect else "", self.clock(), tid))
        out = self.task(tid)
        self.event("task", out)
        if status == "needs_approval":
            self.event("approval", self.approval_for(tid))
        return out

    def extend(self, tid: str, node: str) -> bool:
        with self.lock:
            return bool(self.db.execute("UPDATE tasks SET lease_until = ? WHERE id = ? AND node = ? AND status = 'running'",
                                        (self.clock() + LEASE_S, tid, node)).rowcount)

    def reap(self) -> list[str]:
        """Аренда истекла (нода пропала посреди задачи): вернуть в очередь или, после MAX_ATTEMPTS, честно провалить."""
        now, changed = self.clock(), []
        with self.lock:
            rows = self.db.execute("SELECT * FROM tasks WHERE status = 'running' AND lease_until < ?", (now,)).fetchall()
            for r in rows:
                if r["attempts"] >= MAX_ATTEMPTS:
                    defect = {"root_cause_code": "node_lost", "step_id": "lease", "human_reason":
                              f"ноутбук {MAX_ATTEMPTS} раза пропадал посреди задачи", "fix_hint": "Проверьте сеть и сон ноутбука"}
                    self.db.execute("UPDATE tasks SET status = 'failed', result = ?, defect = ?, updated = ? WHERE id = ?",
                                    ("Ноутбук пропал посреди задачи.", json.dumps(defect, ensure_ascii=False), now, r["id"]))
                else:
                    self.db.execute("UPDATE tasks SET status = 'queued', node = '', lease_until = 0, updated = ? WHERE id = ?",
                                    (now, r["id"]))
                changed.append(r["id"])
        for tid in changed:
            self.event("task", self.task(tid))
        return changed

    def due(self) -> list[str]:
        """Наступившие задачи по расписанию -> в очередь (или на карточку); повторяющиеся — создать следующий запуск."""
        now, moved = self.clock(), []
        with self.lock:
            rows = self.db.execute("SELECT * FROM tasks WHERE status = 'scheduled' AND run_at <= ?", (now,)).fetchall()
            for r in rows:
                new = "awaiting_approval" if r["risk"] == "dangerous" else "queued"
                self.db.execute("UPDATE tasks SET status = ?, updated = ? WHERE id = ?", (new, now, r["id"]))
                if new == "awaiting_approval":
                    self._card(r["id"], r["text"], r["risk"])
                moved.append(r["id"])
                if r["repeat_s"] and r["repeat_s"] >= 60:
                    nxt = r["run_at"] + r["repeat_s"] * max(1, int((now - r["run_at"]) // r["repeat_s"]) + 1)
                    self.db.execute(
                        "INSERT INTO tasks(id, created, updated, text, source, status, risk, idem, run_at, repeat_s, chat) "
                        "VALUES (?,?,?,?,?, 'scheduled', ?, NULL, ?, ?, ?)",
                        (_id("t_"), now, now, r["text"], r["source"], r["risk"], nxt, r["repeat_s"], r["chat"]))
        for tid in moved:
            self.event("task", self.task(tid))
        return moved

    # --- ноды -----------------------------------------------------------------
    def heartbeat(self, node: str, info: dict) -> None:
        with self.lock:
            was = self.db.execute("SELECT last_seen FROM nodes WHERE id = ?", (node,)).fetchone()
            self.db.execute("INSERT INTO nodes(id, last_seen, info) VALUES (?,?,?) ON CONFLICT(id) DO UPDATE SET "
                            "last_seen = excluded.last_seen, info = excluded.info",
                            (node, self.clock(), json.dumps(info, ensure_ascii=False)[:4000]))
        if not was or self.clock() - was["last_seen"] > 90:
            self.event("node", {"id": node, "online": True})

    def nodes(self, online_s: float = 90.0) -> list[dict]:
        now = self.clock()
        with self.lock:
            rows = self.db.execute("SELECT * FROM nodes ORDER BY last_seen DESC").fetchall()
        return [{"id": r["id"], "last_seen": r["last_seen"], "online": now - r["last_seen"] <= online_s,
                 "info": json.loads(r["info"] or "{}")} for r in rows]

    def node_online(self) -> bool:
        return any(n["online"] for n in self.nodes())


# ---------------------------------------------------------------------------
# Wake-on-LAN с проверкой
# ---------------------------------------------------------------------------

def magic_packet(mac: str) -> bytes:
    raw = re.sub(r"[^0-9a-fA-F]", "", mac or "")
    if len(raw) != 12:
        raise ValueError(f"неверный MAC: {mac!r}")
    return bytes.fromhex("FF" * 6 + raw * 16)


def udp_wol_sender(target: str, port: int = 9) -> Callable[[str], None]:
    """WOL_TARGET — адрес, через который пакет дойдёт до домашней сети (подсеть Tailscale/WireGuard с directed broadcast)."""
    def send(mac: str) -> None:
        pkt = magic_packet(mac)
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
            s.sendto(pkt, (target, port))
    return send


async def wake_and_verify(store: Store, send: Optional[Callable[[str], None]], mac: str, timeout: float = 120.0,
                          poll: float = 2.0, sleep: Callable[[float], Awaitable[None]] = asyncio.sleep) -> dict:
    """«Разбудил» — только когда нода прислала пульс. Иначе честно: пакет ушёл, но ноутбук не проснулся."""
    if store.node_online():
        return {"ok": True, "status": "online", "human": "Ноутбук и так на связи."}
    if not send or not mac:
        return {"ok": False, "status": "failed", "root_cause_code": "wol_not_configured",
                "human": "Будить нечем: не задан WOL_MAC или WOL_TARGET.", "fix_hint": "Заполните WOL_MAC и WOL_TARGET в .env"}
    try:
        send(mac)
    except (OSError, ValueError) as e:
        return {"ok": False, "status": "failed", "root_cause_code": "wol_send_failed", "human": f"Пакет не отправлен: {e}",
                "fix_hint": "Проверьте WOL_TARGET и маршрут до домашней сети"}
    waited = 0.0
    while waited < timeout:
        await sleep(poll)
        waited += poll
        if store.node_online():
            store.event("wake", {"ok": True, "after_s": waited})
            return {"ok": True, "status": "woken", "human": f"Ноутбук проснулся и вышел на связь через {int(waited)} с."}
    out = {"ok": False, "status": "failed", "root_cause_code": "node_not_woken",
           "human": f"Пакет Wake-on-LAN отправлен, но ноутбук не вышел на связь за {int(timeout)} с.",
           "fix_hint": "Включите Wake-on-LAN в BIOS и в свойствах сетевой карты; по Wi-Fi пробуждение часто не работает"}
    store.event("wake", out)
    return out


# ---------------------------------------------------------------------------
# LLM-шлюз
# ---------------------------------------------------------------------------

def clean_json(text: str) -> Optional[str]:
    s = re.sub(r"^```(?:json)?\s*|\s*```$", "", (text or "").strip())
    for cand in (s, s[s.find("{"): s.rfind("}") + 1] if "{" in s else ""):
        try:
            if cand:
                json.loads(cand)
                return cand
        except json.JSONDecodeError:
            continue
    return None


class LLMRelay:
    """Провайдеры по очереди (LLM_PROVIDERS — JSON-список {name, base, model, key_env}); 429/таймаут/5xx/битый JSON -> следующий."""

    def __init__(self, providers: list[dict], post: Optional[Callable[..., Awaitable[tuple[int, Any]]]] = None,
                 clock: Callable[[], float] = time.monotonic):
        self.providers, self._post, self.clock = providers, post or self._http_post, clock
        self.cool: dict[str, float] = {}

    @staticmethod
    async def _http_post(url: str, headers: dict, body: dict, timeout: float) -> tuple[int, Any]:
        import aiohttp
        async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=timeout)) as s:
            async with s.post(url, headers=headers, json=body) as r:
                try:
                    return r.status, await r.json(content_type=None)
                except (ValueError, aiohttp.ContentTypeError):
                    return r.status, {"raw": (await r.text())[:300]}

    async def chat(self, messages: list[dict], json_mode: bool = False, max_tokens: int = 500, timeout: float = 20.0) -> dict:
        attempts = []
        for p in self.providers:
            name = p.get("name", "?")
            if self.cool.get(name, 0) > self.clock():
                attempts.append({"provider": name, "status": "cooling"})
                continue
            key = os.environ.get(p.get("key_env", ""), "")
            body = {"model": p["model"], "messages": messages, "max_tokens": max_tokens, "temperature": 0.2}
            if json_mode:
                body["response_format"] = {"type": "json_object"}
            try:
                code, data = await self._post(p["base"].rstrip("/") + "/chat/completions",
                                              {"Authorization": f"Bearer {key}"} if key else {}, body, timeout)
            except (asyncio.TimeoutError, OSError) as e:
                self.cool[name] = self.clock() + 15
                attempts.append({"provider": name, "status": "timeout", "error": type(e).__name__})
                continue
            if code == 429 or code >= 500:
                self.cool[name] = self.clock() + (20 if code == 429 else 10)
                attempts.append({"provider": name, "status": str(code)})
                continue
            if code != 200:
                attempts.append({"provider": name, "status": str(code)})
                continue
            text = (((data or {}).get("choices") or [{}])[0].get("message") or {}).get("content") or ""
            if json_mode:
                fixed = clean_json(text)
                if fixed is None:
                    attempts.append({"provider": name, "status": "bad_json"})
                    continue
                text = fixed
            if not text.strip():
                attempts.append({"provider": name, "status": "empty"})
                continue
            attempts.append({"provider": name, "status": "200"})
            return {"ok": True, "text": text, "provider": name, "attempts": attempts}
        return {"ok": False, "text": "", "provider": "", "attempts": attempts,
                "human": "Ни одна модель не ответила (лимиты или сеть). Попробуйте через минуту."}


# ---------------------------------------------------------------------------
# Telegram: команды и карточки подтверждения
# ---------------------------------------------------------------------------

class TelegramBridge:
    """Облачный бот Джарвиса (отдельный токен: бот на ноутбуке и облачный не могут читать один токен — 409 Conflict).
    Слушает только владельца. С мозгом (brain) отвечает сам: заметки, дела, напоминания, разговор с ИИ, голосовые;
    команды для компьютера — в очередь ноутбуку, опасное — карточка «Да / Нет». Без мозга — как раньше: текст -> задача."""

    def __init__(self, store: Store, token: str, owner: int, call: Optional[Callable[..., Awaitable[dict]]] = None,
                 brain=None, public_url: str = "", transcribe: Optional[Callable[[bytes, str], Awaitable[str]]] = None,
                 download: Optional[Callable[[str], Awaitable[bytes]]] = None):
        self.store, self.token, self.owner = store, token, int(owner)
        self._call = call or self._http_call
        self.brain, self.public_url = brain, public_url.rstrip("/")
        self._transcribe, self._download = transcribe, download or self._http_download
        self.offset = 0
        self.outbox: asyncio.Queue = asyncio.Queue()
        store.listeners.append(self._on_event)

    async def _http_call(self, method: str, **params) -> dict:
        import aiohttp
        async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=40)) as s:
            async with s.post(f"https://api.telegram.org/bot{self.token}/{method}", json=params) as r:
                return await r.json(content_type=None)

    async def _http_download(self, file_id: str) -> bytes:
        import aiohttp
        info = await self._call("getFile", file_id=file_id)
        path = (info.get("result") or {}).get("file_path")
        if not path:
            raise ValueError("Telegram не отдал файл")
        async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=60)) as s:
            async with s.get(f"https://api.telegram.org/file/bot{self.token}/{path}") as r:
                return await r.read()

    def _on_event(self, kind: str, data: dict) -> None:
        if kind == "approval" and data and data.get("status") == "pending":
            self.outbox.put_nowait(("card", data))
        elif kind == "task" and data and data.get("source") in ("telegram", "app") and data.get("status") in FINAL:
            self.outbox.put_nowait(("result", data))

    @staticmethod
    def card(a: dict) -> tuple[str, dict]:
        text = f"⚠️ Подтвердите действие на ноутбуке:\n«{a['title']}»\n\nБез вашего «Да» оно не выполнится."
        kb = {"inline_keyboard": [[{"text": "✅ Да", "callback_data": f"ap:{a['id']}"},
                                   {"text": "✖ Нет", "callback_data": f"dn:{a['id']}"}]]}
        return text, kb

    @staticmethod
    def result_text(t: dict) -> str:
        if t["status"] == "done":
            return "✅ " + (t["result"] or "Готово.")
        d = t.get("defect") or {}
        extra = f"\nПричина: {d.get('human_reason')}" if d.get("human_reason") else ""
        extra += f"\nЧто сделать: {d.get('fix_hint')}" if d.get("fix_hint") else ""
        return ("✖ " if t["status"] == "failed" else "⏹ ") + (t["result"] or "Не выполнено.") + extra

    def app_button(self) -> Optional[dict]:
        if not self.public_url.startswith("https://"):
            return None              # Telegram открывает Mini App только по https
        return {"inline_keyboard": [[{"text": "🔵 Открыть Джарвиса", "web_app": {"url": self.public_url + "/app"}}]]}

    async def say(self, text: str, **extra) -> None:
        for i in range(0, max(1, len(text)), 4000):          # лимит Telegram — 4096 символов
            await self._call("sendMessage", chat_id=self.owner, text=text[i:i + 4000] or "…", **extra)

    async def flush(self) -> int:
        n = 0
        while not self.outbox.empty():
            kind, data = self.outbox.get_nowait()
            if kind == "card":
                text, kb = self.card(data)
                await self._call("sendMessage", chat_id=self.owner, text=text, reply_markup=kb)
            elif kind == "remind":
                await self._call("sendMessage", chat_id=self.owner, text=data)
            else:
                await self._call("sendMessage", chat_id=self.owner, text=self.result_text(data))
            n += 1
        return n

    async def setup(self) -> None:
        """Меню бота: команды и кнопка Mini App слева от поля ввода."""
        await self._call("setMyCommands", commands=[
            {"command": "app", "description": "Открыть окно Джарвиса"}, {"command": "todo", "description": "Мои дела"},
            {"command": "notes", "description": "Мои заметки"}, {"command": "remind", "description": "Мои напоминания"},
            {"command": "me", "description": "Что Джарвис помнит обо мне"}, {"command": "status", "description": "Ноутбук на связи?"}])
        if self.app_button():
            await self._call("setChatMenuButton", chat_id=self.owner,
                             menu_button={"type": "web_app", "text": "Джарвис", "web_app": {"url": self.public_url + "/app"}})

    SLASH = {"/todo": "мои дела", "/notes": "мои заметки", "/remind": "мои напоминания", "/me": "что ты знаешь обо мне",
             "/status": "статус"}

    async def handle(self, u: dict) -> None:
        uid_ = u.get("update_id", 0)
        if uid_ and uid_ < self.offset:
            return                  # Telegram прислал то же обновление повторно — второй раз не выполняем
        self.offset = max(self.offset, uid_ + 1)
        if "callback_query" in u:
            q = u["callback_query"]
            if (q.get("from") or {}).get("id") != self.owner:
                return
            kind, _, aid = (q.get("data") or "").partition(":")
            t = self.store.decide(aid, kind == "ap", who="telegram") if kind in ("ap", "dn") else None
            note = ("Принято, выполняю." if kind == "ap" else "Отменено.") if t else "Карточка уже закрыта."
            await self._call("answerCallbackQuery", callback_query_id=q.get("id"), text=note)
            return
        m = u.get("message") or {}
        if (m.get("from") or {}).get("id") != self.owner:
            return
        text = (m.get("text") or m.get("caption") or "").strip()
        voice = m.get("voice") or m.get("audio") or m.get("video_note")
        if voice and self.brain:
            if not self._transcribe:
                await self.say("Голосовые я пойму, когда в облаке будет ключ Groq (GROQ_API_KEY).")
                return
            await self._call("sendChatAction", chat_id=self.owner, action="typing")
            try:
                text = (await self._transcribe(await self._download(voice["file_id"]), "voice.ogg")).strip()
            except Exception:  # noqa: BLE001 — сеть или лимит распознавания
                log.exception("распознавание голоса")
                await self.say("Не смог распознать голосовое. Попробуйте ещё раз или напишите текстом.")
                return
            if not text:
                await self.say("В голосовом не услышал слов.")
                return
            await self.say(f"🎙 «{text}»")
        if not text:
            return
        if text.split()[0].split("@")[0] in ("/start", "/app", "/help"):
            kb = self.app_button()
            intro = ("Я Джарвис — работаю здесь круглосуточно, даже когда ноутбук выключен.\n"
                     "Пишите или говорите голосовым: «запиши…», «добавь дело…», «напомни через 20 минут…», "
                     "«запомни, что я…», «мои дела», или просто спрашивайте. Команды для компьютера выполню, когда он включится.")
            await self.say(intro if kb else intro + "\n\n(Окно-приложение появится, когда у облака будет https-адрес: PUBLIC_URL.)",
                           **({"reply_markup": kb} if kb else {}))
            return
        if text.split()[0].split("@")[0] in self.SLASH:
            text = self.SLASH[text.split()[0].split("@")[0]]
        if self.brain:
            await self._call("sendChatAction", chat_id=self.owner, action="typing")
            out = await self.brain.handle(text, source="telegram", chat=str(self.owner), idem=f"tg:{m.get('message_id')}")
            await self.say(out["text"])
            return
        # без мозга: как раньше — каждое сообщение становится задачей для ноутбука
        if text in ("/status", "статус"):
            on = self.store.node_online()
            await self._call("sendMessage", chat_id=self.owner, text="Ноутбук на связи." if on else "Ноутбук не на связи.")
            return
        t, _ = self.store.add_task(text, source="telegram", idem=f"tg:{m.get('message_id')}", chat=str(self.owner))
        msg = {"queued": "Принял, передаю ноутбуку." + ("" if self.store.node_online() else " Он сейчас не на связи — выполню, когда появится."),
               "awaiting_approval": "Это действие нужно подтвердить — пришлю карточку.",
               "failed": t["result"]}.get(t["status"], "Принял.")
        await self._call("sendMessage", chat_id=self.owner, text=msg)

    def remind(self, text: str) -> None:
        self.outbox.put_nowait(("remind", text))

    async def run(self, stop: asyncio.Event) -> None:
        backoff = 2.0
        try:
            await self.setup()
        except Exception:  # noqa: BLE001 — меню не критично
            log.warning("Telegram: не удалось настроить меню бота")
        await self._call("deleteWebhook")       # опрос и вебхук вместе не работают
        while not stop.is_set():
            try:
                await self.flush()
                r = await self._call("getUpdates", offset=self.offset, timeout=20, allowed_updates=["message", "callback_query"])
                for u in r.get("result") or []:
                    try:
                        await self.handle(u)
                    except Exception:  # noqa: BLE001 — одна плохая фраза не роняет бота
                        log.exception("Telegram: сообщение не обработано")
                        await self.say("Что-то пошло не так с этой фразой. Попробуйте сказать иначе.")
                await self.flush()
                backoff = 2.0
            except Exception:  # noqa: BLE001 — сеть: подождать и продолжить, а не умереть
                log.exception("Telegram: сбой, повтор через %.0f c", backoff)
                await asyncio.sleep(backoff)
                backoff = min(backoff * 2, 60)


async def groq_transcribe(data: bytes, filename: str) -> str:
    """Голосовое -> текст через Groq Whisper (тот же ключ, что у ИИ)."""
    import aiohttp
    key = os.environ.get("GROQ_API_KEY", "")
    form = aiohttp.FormData()
    form.add_field("file", data, filename=filename, content_type="audio/ogg")
    form.add_field("model", os.environ.get("WHISPER_MODEL", "whisper-large-v3-turbo"))
    form.add_field("response_format", "json")
    async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=60)) as s:
        async with s.post("https://api.groq.com/openai/v1/audio/transcriptions", data=form,
                          headers={"Authorization": f"Bearer {key}"}) as r:
            d = await r.json(content_type=None)
            if r.status != 200:
                raise RuntimeError(f"распознавание: {r.status}")
            return str(d.get("text") or "")


# ---------------------------------------------------------------------------
# HTTP
# ---------------------------------------------------------------------------

def _json(data: Any, status: int = 200) -> web.Response:
    return web.json_response(data, status=status, dumps=lambda o: json.dumps(o, ensure_ascii=False))


class CloudCore:
    def __init__(self, store: Store, admin_token: str, node_token: str, wol: Optional[Callable[[str], None]] = None,
                 wol_mac: str = "", llm: Optional[LLMRelay] = None, telegram: Optional[TelegramBridge] = None,
                 wake_timeout: float = 120.0, brain=None, miniapp=None):
        if len(admin_token) < 16 or len(node_token) < 16 or admin_token == node_token:
            raise ValueError("ADMIN_TOKEN и NODE_TOKEN: разные, не короче 16 символов")
        self.store, self.admin_token, self.node_token = store, admin_token, node_token
        self.wol, self.wol_mac, self.llm, self.telegram, self.wake_timeout = wol, wol_mac, llm, telegram, wake_timeout
        self.brain, self.miniapp = brain, miniapp
        self.json = _json
        self._new = asyncio.Event()
        store.listeners.append(lambda k, d: self._new.set() if k == "task" and d and d.get("status") == "queued" else None)

    def _auth(self, r: web.Request, *roles: str) -> str:
        h = r.headers.get("Authorization", "")
        tok = h[7:] if h.startswith("Bearer ") else ""
        for role in roles:
            want = self.admin_token if role == "admin" else self.node_token
            if tok and hmac.compare_digest(tok.encode(), want.encode()):
                return role
        raise web.HTTPUnauthorized(text='{"error": "нужен токен"}', content_type="application/json")

    @staticmethod
    async def _body(r: web.Request) -> dict:
        try:
            d = await r.json()
        except (ValueError, UnicodeDecodeError):
            raise web.HTTPBadRequest(text='{"error": "нужен JSON"}', content_type="application/json")
        if not isinstance(d, dict):
            raise web.HTTPBadRequest(text='{"error": "нужен объект JSON"}', content_type="application/json")
        return d

    # --- админ / панель -------------------------------------------------------
    async def add_task(self, r):
        self._auth(r, "admin")
        b = await self._body(r)
        text = str(b.get("text", "")).strip()
        if not text:
            return _json({"error": "нужен text"}, 400)
        try:
            run_at, repeat_s = float(b.get("run_at") or 0), float(b.get("repeat_s") or 0)
        except (TypeError, ValueError):
            return _json({"error": "run_at/repeat_s — числа"}, 400)
        if repeat_s and repeat_s < 60:
            return _json({"error": "повтор не чаще раза в минуту"}, 400)
        t, created = self.store.add_task(text, str(b.get("source") or "panel")[:20], str(b.get("idempotency_key") or "")[:120],
                                         run_at, repeat_s)
        return _json({"task": t, "created": created}, 201 if created else 200)

    async def list_tasks(self, r):
        self._auth(r, "admin")
        try:
            limit = max(1, min(int(r.query.get("limit", "50")), 300))
        except ValueError:
            return _json({"error": "limit — число"}, 400)
        return _json({"tasks": self.store.tasks(limit)})

    async def cancel(self, r):
        self._auth(r, "admin")
        ok = self.store.cancel(r.match_info["id"])
        return _json({"ok": ok}, 200 if ok else 404)

    async def approvals(self, r):
        self._auth(r, "admin")
        return _json({"approvals": self.store.approvals(r.query.get("all") != "1")})

    async def decide(self, r):
        self._auth(r, "admin")
        b = await self._body(r)
        if b.get("decision") not in ("approve", "deny"):
            return _json({"error": "decision: approve|deny"}, 400)
        t = self.store.decide(r.match_info["id"], b["decision"] == "approve", who="panel")
        return _json({"ok": bool(t), "task": t}, 200 if t else 404)

    async def nodes(self, r):
        self._auth(r, "admin")
        return _json({"nodes": self.store.nodes()})

    async def events(self, r):
        self._auth(r, "admin")
        try:
            after = int(r.query.get("after", "0"))
        except ValueError:
            return _json({"error": "after — число"}, 400)
        return _json({"events": self.store.events_after(after)})

    async def wake(self, r):
        self._auth(r, "admin")
        return _json(await wake_and_verify(self.store, self.wol, self.wol_mac, self.wake_timeout))

    async def llm_chat(self, r):
        self._auth(r, "admin", "node")
        if not self.llm:
            return _json({"ok": False, "human": "LLM_PROVIDERS не заданы"}, 503)
        b = await self._body(r)
        msgs = b.get("messages")
        if not isinstance(msgs, list) or not msgs:
            return _json({"error": "нужен messages"}, 400)
        out = await self.llm.chat(msgs, bool(b.get("json_mode")), int(b.get("max_tokens") or 500))
        return _json(out, 200 if out["ok"] else 502)

    # --- нода -----------------------------------------------------------------
    @staticmethod
    def _node_name(b: dict) -> str:
        return re.sub(r"[^\w.-]", "", str(b.get("node") or "laptop"))[:40] or "laptop"

    async def heartbeat(self, r):
        self._auth(r, "node")
        b = await self._body(r)
        info = b.get("info") if isinstance(b.get("info"), dict) else {}
        self.store.heartbeat(self._node_name(b), info)
        return _json({"ok": True})

    async def claim(self, r):
        self._auth(r, "node")
        b = await self._body(r)
        node = self._node_name(b)
        self.store.heartbeat(node, b.get("info") if isinstance(b.get("info"), dict) else {})
        wait = max(0.0, min(float(b.get("wait") or 0), 25.0))
        end = time.monotonic() + wait
        while True:
            t = self.store.claim(node)
            if t or time.monotonic() >= end:
                break
            self._new.clear()
            try:
                await asyncio.wait_for(self._new.wait(), timeout=max(0.05, end - time.monotonic()))
            except asyncio.TimeoutError:
                pass
        return _json({"task": t}) if t else web.Response(status=204)

    async def result(self, r):
        self._auth(r, "node")
        b = await self._body(r)
        try:
            t = self.store.finish(str(b.get("id", "")), self._node_name(b), str(b.get("status", "")),
                                  str(b.get("result") or ""), b.get("defect") if isinstance(b.get("defect"), dict) else None)
        except ValueError as e:
            return _json({"error": str(e)}, 400)
        return _json({"ok": bool(t), "task": t}, 200 if t else 409)

    async def extend(self, r):
        self._auth(r, "node")
        b = await self._body(r)
        ok = self.store.extend(str(b.get("id", "")), self._node_name(b))
        return _json({"ok": ok}, 200 if ok else 409)

    async def sync(self, r):
        """Ноутбук присылает свои заметки/дела/напоминания/факты/историю и забирает облачные новее своего курсора."""
        self._auth(r, "node")
        if not self.brain:
            return _json({"error": "память облака выключена"}, 503)
        b = await self._body(r)
        push = b.get("push") if isinstance(b.get("push"), dict) else {}
        applied: dict = {}
        for kind in ("notes", "todos", "reminders", "facts", "chat"):
            rows = push.get(kind) if isinstance(push.get(kind), list) else []
            for row in rows[:2000]:
                if isinstance(row, dict):
                    res = self.brain.m.apply(kind, row)
                    applied[res] = applied.get(res, 0) + 1
        try:
            cursor = float(b.get("cursor") or 0)
        except (TypeError, ValueError):
            return _json({"error": "cursor — число"}, 400)
        return _json({"applied": applied, "changes": self.brain.m.changes_since(cursor)})

    async def health(self, _r):
        return _json({"ok": True, "node_online": self.store.node_online()})

    async def panel(self, _r):
        return web.FileResponse(HERE / "static" / "index.html")

    def app(self) -> web.Application:
        a = web.Application(client_max_size=4 * 1024 * 1024)
        a.add_routes([
            web.get("/", self.panel), web.get("/health", self.health),
            web.post("/api/tasks", self.add_task), web.get("/api/tasks", self.list_tasks),
            web.post("/api/tasks/{id}/cancel", self.cancel),
            web.get("/api/approvals", self.approvals), web.post("/api/approvals/{id}", self.decide),
            web.get("/api/nodes", self.nodes), web.get("/api/events", self.events),
            web.post("/api/wake", self.wake), web.post("/api/llm/chat", self.llm_chat),
            web.post("/api/node/heartbeat", self.heartbeat), web.post("/api/node/claim", self.claim),
            web.post("/api/node/result", self.result), web.post("/api/node/extend", self.extend),
            web.post("/api/node/sync", self.sync),
        ])
        if self.miniapp:
            a.add_routes(self.miniapp.routes())
        a.router.add_static("/static", HERE / "static")
        a.on_startup.append(self._start_bg)
        a.on_cleanup.append(self._stop_bg)
        return a

    async def tick(self) -> None:
        self.store.reap()
        if self.brain:
            for rem in self.brain.m.due_reminders():      # напоминания приходят в Telegram, даже когда ноутбук выключен
                self.brain.m.say("jarvis", self.brain.reminder_text(rem), "напоминание")
                if self.telegram:
                    self.telegram.remind(self.brain.reminder_text(rem))
        if self.store.due():
            self._new.set()

    async def _start_bg(self, app):
        self._stop = asyncio.Event()
        self._new = asyncio.Event()

        async def loop():
            while not self._stop.is_set():
                try:
                    await self.tick()
                except Exception:  # noqa: BLE001
                    log.exception("планировщик")
                try:
                    await asyncio.wait_for(self._stop.wait(), 5)
                except asyncio.TimeoutError:
                    pass
        app["bg"] = [asyncio.create_task(loop())]
        if self.telegram:
            app["bg"].append(asyncio.create_task(self.telegram.run(self._stop)))

    async def _stop_bg(self, app):
        self._stop.set()
        for t in app.get("bg", []):
            t.cancel()


def from_env() -> CloudCore:
    from .brain import Brain, Clock
    from .memory import Memory
    from .webapp import MiniApp
    env = os.environ
    store = Store(env.get("DB_PATH", "/data/jarvis_cloud.db"))
    providers = json.loads(env.get("LLM_PROVIDERS", "[]") or "[]")
    if not providers and env.get("GROQ_API_KEY"):        # достаточно одного ключа Groq
        providers = [{"name": "groq", "base": "https://api.groq.com/openai/v1", "model": env.get("GROQ_MODEL", "openai/gpt-oss-120b"),
                      "key_env": "GROQ_API_KEY"},
                     {"name": "groq-fast", "base": "https://api.groq.com/openai/v1", "model": "llama-3.1-8b-instant", "key_env": "GROQ_API_KEY"}]
    if env.get("GEMINI_API_KEY"):
        providers.append({"name": "gemini", "base": "https://generativelanguage.googleapis.com/v1beta/openai",
                          "model": env.get("GEMINI_MODEL", "gemini-2.5-flash"), "key_env": "GEMINI_API_KEY"})
    llm = LLMRelay(providers) if providers else None
    brain = Brain(Memory(store.db, store.lock), store, llm, Clock(env.get("USER_TZ", "Asia/Tashkent")), env.get("BOT_NAME", "Джарвис"))
    public = env.get("PUBLIC_URL", "").rstrip("/")
    tg_token, owner = env.get("TG_TOKEN", ""), int(env.get("TG_OWNER_ID", "0") or 0)
    tg = TelegramBridge(store, tg_token, owner, brain=brain, public_url=public,
                        transcribe=groq_transcribe if env.get("GROQ_API_KEY") else None) if tg_token and owner else None
    wol = udp_wol_sender(env["WOL_TARGET"], int(env.get("WOL_PORT", "9"))) if env.get("WOL_TARGET") else None
    core = CloudCore(store, env.get("ADMIN_TOKEN", ""), env.get("NODE_TOKEN", ""), wol=wol, wol_mac=env.get("WOL_MAC", ""),
                     llm=llm, telegram=tg, wake_timeout=float(env.get("WAKE_TIMEOUT", "120")), brain=brain)
    core.miniapp = MiniApp(core, tg_token, owner)
    return core


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    web.run_app(from_env().app(), host=os.environ.get("HOST", "0.0.0.0"), port=int(os.environ.get("PORT", "8787")))
