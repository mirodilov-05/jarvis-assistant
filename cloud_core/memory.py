"""Облачная память Джарвиса: всё, что сказано боту или ноутбуку, живёт здесь 24/7.

Таблицы (в том же SQLite, что и очередь):
  notes      — заметки;
  todos      — дела (с отметкой «сделано» и сроком);
  reminders  — напоминания (бот присылает их в Telegram в нужное время, даже когда ноутбук выключен);
  facts      — факты о хозяине («я работаю программистом»), их ИИ видит в каждом разговоре;
  chat       — история разговора (и с ноутбука, и из Telegram) — Джарвис помнит контекст.

Синхронизация с ноутбуком: у каждой записи есть uid (одинаковый на обеих сторонах) и updated. Ноутбук присылает свои
изменения и забирает облачные новее своего курсора (`changes_since`). Удаление — не стирание, а deleted=1, чтобы оно
тоже доехало до другой стороны.
"""

from __future__ import annotations

import json
import sqlite3
import threading
import time
import uuid
from typing import Callable, Optional

SCHEMA = """
CREATE TABLE IF NOT EXISTS notes (uid TEXT PRIMARY KEY, created REAL, updated REAL, text TEXT, source TEXT DEFAULT '',
  deleted INTEGER DEFAULT 0);
CREATE TABLE IF NOT EXISTS todos (uid TEXT PRIMARY KEY, created REAL, updated REAL, text TEXT, done INTEGER DEFAULT 0,
  due REAL DEFAULT 0, source TEXT DEFAULT '', deleted INTEGER DEFAULT 0);
CREATE TABLE IF NOT EXISTS reminders (uid TEXT PRIMARY KEY, created REAL, updated REAL, text TEXT, at REAL,
  repeat_s REAL DEFAULT 0, sent INTEGER DEFAULT 0, source TEXT DEFAULT '', deleted INTEGER DEFAULT 0);
CREATE TABLE IF NOT EXISTS facts (uid TEXT PRIMARY KEY, created REAL, updated REAL, text TEXT, source TEXT DEFAULT '',
  deleted INTEGER DEFAULT 0);
CREATE TABLE IF NOT EXISTS chat (id INTEGER PRIMARY KEY AUTOINCREMENT, ts REAL, role TEXT, text TEXT, source TEXT DEFAULT '',
  who TEXT DEFAULT '', uid TEXT UNIQUE);
CREATE INDEX IF NOT EXISTS rem_due ON reminders(sent, deleted, at);
"""

KINDS = ("notes", "todos", "reminders", "facts")
FIELDS = {"notes": ("text",), "todos": ("text", "done", "due"), "reminders": ("text", "at", "repeat_s", "sent"),
          "facts": ("text",)}
CHAT_KEEP = 5000          # столько реплик храним; старше — сжимаются в одну строку итога (см. Brain)


def uid() -> str:
    return uuid.uuid4().hex[:16]


class Memory:
    def __init__(self, db: sqlite3.Connection, lock: threading.RLock, clock: Callable[[], float] = time.time):
        self.db, self.lock, self.clock = db, lock, clock
        self.db.executescript(SCHEMA)

    # --- общее ----------------------------------------------------------------
    def _rows(self, sql: str, args=()) -> list[dict]:
        with self.lock:
            return [dict(r) for r in self.db.execute(sql, args).fetchall()]

    def add(self, kind: str, text: str, source: str = "", **extra) -> dict:
        assert kind in KINDS
        text = (text or "").strip()
        if not text:
            raise ValueError("пустой текст")
        now = self.clock()
        row = {"uid": extra.pop("uid", None) or uid(), "created": now, "updated": now, "text": text[:2000], "source": source[:20]}
        row.update({k: v for k, v in extra.items() if k in FIELDS[kind]})
        with self.lock:
            if kind == "facts":            # один и тот же факт дважды не храним
                same = self.db.execute("SELECT uid FROM facts WHERE lower(text)=lower(?) AND deleted=0", (row["text"],)).fetchone()
                if same:
                    return self.get(kind, same[0])
            cols = ",".join(row)
            self.db.execute(f"INSERT INTO {kind}({cols}) VALUES ({','.join('?' * len(row))})", tuple(row.values()))
        return self.get(kind, row["uid"])

    def get(self, kind: str, u: str) -> Optional[dict]:
        r = self._rows(f"SELECT * FROM {kind} WHERE uid=?", (u,))
        return r[0] if r else None

    def update(self, kind: str, u: str, **changes) -> Optional[dict]:
        ch = {k: v for k, v in changes.items() if k in FIELDS[kind] + ("deleted",)}
        if not ch:
            return self.get(kind, u)
        ch["updated"] = self.clock()
        with self.lock:
            cur = self.db.execute(f"UPDATE {kind} SET {','.join(k + '=?' for k in ch)} WHERE uid=?", (*ch.values(), u))
        return self.get(kind, u) if cur.rowcount else None

    def delete(self, kind: str, u: str) -> bool:
        return self.update(kind, u, deleted=1) is not None

    def list(self, kind: str, limit: int = 200, include_done: bool = True) -> list[dict]:
        where = "deleted=0" + ("" if include_done or kind != "todos" else " AND done=0")
        order = "at" if kind == "reminders" else "created DESC"
        if kind == "reminders":
            where += " AND sent=0"
        return self._rows(f"SELECT * FROM {kind} WHERE {where} ORDER BY {order} LIMIT ?", (limit,))

    def find(self, kind: str, words: str) -> list[dict]:
        """Поиск по словам: «удали заметку про молоко» находит заметку с «молоко». Без учёта регистра и окончаний."""
        stems = [w[:max(3, len(w) - 2)] for w in words.lower().split() if len(w) >= 3]
        out = []
        for r in self.list(kind, 500):
            t = r["text"].lower()
            if stems and all(s in t for s in stems):
                out.append(r)
        return out

    # --- напоминания ----------------------------------------------------------
    def due_reminders(self) -> list[dict]:
        now = self.clock()
        due = self._rows("SELECT * FROM reminders WHERE sent=0 AND deleted=0 AND at<=? ORDER BY at", (now,))
        for r in due:
            if r["repeat_s"] and r["repeat_s"] >= 60:
                nxt = r["at"]
                while nxt <= now:
                    nxt += r["repeat_s"]
                self.update("reminders", r["uid"], at=nxt)
            else:
                self.update("reminders", r["uid"], sent=1)
        return due

    # --- разговор -------------------------------------------------------------
    def say(self, role: str, text: str, source: str = "", who: str = "", u: str = "", ts: float = 0.0) -> None:
        if not (text or "").strip():
            return
        with self.lock:
            self.db.execute("INSERT OR IGNORE INTO chat(ts, role, text, source, who, uid) VALUES (?,?,?,?,?,?)",
                            (ts or self.clock(), role, text[:4000], source[:20], who[:20], u or uid()))
            self.db.execute("DELETE FROM chat WHERE id < (SELECT MAX(id) - ? FROM chat)", (CHAT_KEEP,))

    def history(self, limit: int = 30, before_id: int = 0) -> list[dict]:
        sql = "SELECT * FROM chat" + (" WHERE id<?" if before_id else "") + " ORDER BY ts DESC, id DESC LIMIT ?"   # по времени: реплики с ноутбука приезжают позже
        rows = self._rows(sql, (before_id, limit) if before_id else (limit,))
        return list(reversed(rows))

    def search_chat(self, words: str, limit: int = 8) -> list[dict]:
        stems = [w[:max(3, len(w) - 2)] for w in words.lower().split() if len(w) >= 4][:4]
        if not stems:
            return []
        rows = self._rows("SELECT * FROM chat WHERE " + " AND ".join("lower(text) LIKE ?" for _ in stems) + " ORDER BY id DESC LIMIT ?",
                          (*[f"%{s}%" for s in stems], limit))
        return list(reversed(rows))

    # --- сводка для ИИ и окна -------------------------------------------------
    def snapshot(self) -> dict:
        return {"notes": self.list("notes", 50), "todos": self.list("todos", 80), "reminders": self.list("reminders", 50),
                "facts": self.list("facts", 100)}

    def stats(self) -> dict:
        with self.lock:
            q = lambda sql: self.db.execute(sql).fetchone()[0]  # noqa: E731
            day = self.clock() - 86400
            return {"notes": q("SELECT COUNT(*) FROM notes WHERE deleted=0"),
                    "todos_open": q("SELECT COUNT(*) FROM todos WHERE deleted=0 AND done=0"),
                    "todos_done": q("SELECT COUNT(*) FROM todos WHERE deleted=0 AND done=1"),
                    "reminders": q("SELECT COUNT(*) FROM reminders WHERE deleted=0 AND sent=0"),
                    "facts": q("SELECT COUNT(*) FROM facts WHERE deleted=0"),
                    "messages": q("SELECT COUNT(*) FROM chat"),
                    "today": q(f"SELECT COUNT(*) FROM chat WHERE role='user' AND ts>{day}")}

    # --- синхронизация с ноутбуком ---------------------------------------------
    def changes_since(self, cursor: float, limit: int = 500) -> dict:
        out: dict = {"cursor": cursor}
        top = cursor
        for k in KINDS:
            rows = self._rows(f"SELECT * FROM {k} WHERE updated>=? ORDER BY updated LIMIT ?", (cursor, limit))
            out[k] = rows
            top = max([top] + [r["updated"] for r in rows])
        chat = self._rows("SELECT * FROM chat WHERE ts>=? ORDER BY ts LIMIT ?", (cursor, limit))
        out["chat"] = chat
        out["cursor"] = max([top] + [r["ts"] for r in chat])
        return out

    def apply(self, kind: str, row: dict) -> str:
        """Запись с ноутбука: новая — добавить; есть — обновить, если она свежее облачной (кто правил последним, тот прав)."""
        if kind == "chat":
            self.say(str(row.get("role") or "user"), str(row.get("text") or ""), str(row.get("source") or "ноутбук"),
                     str(row.get("who") or ""), str(row.get("uid") or ""), float(row.get("ts") or 0))
            return "ok"
        if kind not in KINDS or not row.get("uid") or not str(row.get("text") or "").strip():
            return "skip"
        cur = self.get(kind, str(row["uid"]))
        vals = {k: row[k] for k in FIELDS[kind] if k in row}
        if row.get("deleted"):
            vals["deleted"] = 1
        if cur is None:
            if row.get("deleted"):
                return "skip"
            self.add(kind, str(row["text"]), str(row.get("source") or "ноутбук"), uid=str(row["uid"]),
                     **{k: v for k, v in vals.items() if k != "text"})
            return "added"
        if float(row.get("updated") or 0) <= cur["updated"]:
            return "older"
        self.update(kind, cur["uid"], **vals)
        return "updated"

    @staticmethod
    def dumps(d) -> str:
        return json.dumps(d, ensure_ascii=False)
