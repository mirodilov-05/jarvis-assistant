"""Append-only event log: the single source of truth for history, the command center and the thesis metrics.

Rows are only inserted, never updated. A background check that finishes later writes its own `verdict` row
for the same turn id. Reading never changes anything.
"""
from __future__ import annotations

import json
import sqlite3
import threading
import time
import uuid
from pathlib import Path
from typing import Optional

_LOCK = threading.Lock()


class Journal:
    def __init__(self, path: Path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self._db() as c:
            c.execute("CREATE TABLE IF NOT EXISTS events(id INTEGER PRIMARY KEY AUTOINCREMENT, ts REAL NOT NULL, "
                      "turn TEXT NOT NULL, kind TEXT NOT NULL, data TEXT NOT NULL)")
            c.execute("CREATE INDEX IF NOT EXISTS ev_turn ON events(turn)")
            c.execute("CREATE INDEX IF NOT EXISTS ev_kind ON events(kind, ts)")

    def _db(self) -> sqlite3.Connection:
        c = sqlite3.connect(self.path, timeout=5)
        c.execute("PRAGMA journal_mode=WAL")
        return c

    @staticmethod
    def new_turn() -> str:
        return uuid.uuid4().hex[:12]

    def add(self, turn: str, kind: str, **data) -> None:
        row = (time.time(), turn, kind, json.dumps(data, ensure_ascii=False, default=str))
        with _LOCK, self._db() as c:
            c.execute("INSERT INTO events(ts, turn, kind, data) VALUES(?,?,?,?)", row)

    def recent(self, limit: int = 100, kind: str = "") -> list[dict]:
        q = "SELECT ts, turn, kind, data FROM events" + (" WHERE kind = ?" if kind else "") + " ORDER BY id DESC LIMIT ?"
        with self._db() as c:
            rows = c.execute(q, ((kind, limit) if kind else (limit,))).fetchall()
        return [{"ts": ts, "turn": t, "kind": k, **json.loads(d)} for ts, t, k, d in rows]

    def turn(self, turn: str) -> list[dict]:
        with self._db() as c:
            rows = c.execute("SELECT ts, kind, data FROM events WHERE turn = ? ORDER BY id", (turn,)).fetchall()
        return [{"ts": ts, "kind": k, **json.loads(d)} for ts, k, d in rows]

    def metrics(self, since: float = 0.0) -> dict:
        """Numbers for the thesis: how many commands, who answered, how many results were seen by a check, latency."""
        with self._db() as c:
            turns = [json.loads(d) for (d,) in c.execute(
                "SELECT data FROM events WHERE kind = 'turn' AND ts >= ? ORDER BY id", (since,))]
            verdicts = {}
            for t, d in c.execute("SELECT turn, data FROM events WHERE kind = 'verdict' AND ts >= ? ORDER BY id", (since,)):
                verdicts[t] = json.loads(d).get("verdict")          # the last verdict of a turn wins (background checks)
            turn_ids = [t for (t,) in c.execute("SELECT turn FROM events WHERE kind = 'turn' AND ts >= ? ORDER BY id", (since,))]
        n = len(turns)
        lat = sorted(t.get("secs", 0.0) for t in turns)

        def pct(p: float) -> Optional[float]:
            return round(lat[min(len(lat) - 1, int(p * len(lat)))], 2) if lat else None
        by = {}
        for t in turns:
            by[t.get("by", "?")] = by.get(t.get("by", "?"), 0) + 1
        nova_turns = [tid for tid, t in zip(turn_ids, turns) if t.get("by") == "nova"]
        vs = [verdicts.get(tid) for tid in nova_turns]
        return {
            "turns": n,
            "by": by,
            "failed": sum(1 for t in turns if t.get("failed")),
            "nova": {"turns": len(nova_turns), "verified": vs.count("verified"), "failed": vs.count("failed"),
                     "pending": vs.count("pending"), "unchecked": vs.count("unchecked")},
            "latency": {"p50": pct(0.5), "p95": pct(0.95), "max": lat[-1] if lat else None},
        }


_journal: Optional[Journal] = None


def get() -> Journal:
    global _journal
    if _journal is None:
        import core
        _journal = Journal(core.DATA / "nova_events.db")
    return _journal


def use(j: Optional[Journal]) -> None:
    """Tests point the journal at a temporary file."""
    global _journal
    _journal = j
