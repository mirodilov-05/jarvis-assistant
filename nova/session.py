"""Dialog state of one channel (voice, window, Telegram): what «его», «ещё» and «обратно» refer to.

Kept per source and expires: after 10 minutes «закрой его» no longer means the program opened long ago.
"""
from __future__ import annotations

import threading
import time
from dataclasses import dataclass, field
from typing import Optional

TTL = 600.0


@dataclass
class Session:
    source: str
    last_app: dict = field(default_factory=dict)          # {"label", "words", "exe", "at"}
    last_step: dict = field(default_factory=dict)         # {"tool", "args", "at"} — for «ещё»
    last_turn: str = ""

    def fresh(self, item: dict) -> bool:
        return bool(item) and time.time() - item.get("at", 0) < TTL

    def app(self) -> Optional[dict]:
        return self.last_app if self.fresh(self.last_app) else None

    def step(self) -> Optional[dict]:
        return self.last_step if self.fresh(self.last_step) else None

    def remember_app(self, label: str, words: list[str], exe: str = "") -> None:
        self.last_app = {"label": label, "words": list(words), "exe": exe, "at": time.time()}

    def remember_step(self, tool: str, args: dict) -> None:
        self.last_step = {"tool": tool, "args": dict(args), "at": time.time()}


_SESSIONS: dict[str, Session] = {}
_LOCK = threading.Lock()


def get(source: str) -> Session:
    with _LOCK:
        s = _SESSIONS.get(source)
        if s is None:
            s = _SESSIONS[source] = Session(source)
        return s


def reset() -> None:
    with _LOCK:
        _SESSIONS.clear()
