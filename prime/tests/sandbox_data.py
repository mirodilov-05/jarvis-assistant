"""Песочница данных для тестов: всё, что Джарвис пишет после команды, уходит во временную папку.

Без неё тесты, гоняющие фразы через core.process / core.route, писали в настоящие файлы владельца:
историю (data/history.jsonl — отсюда «switch to english» ×15 в топе истории), дневной лог, память эпизодов и
уроки самообучения (data/jarvis_cognitive.db) и журнал ядра Nova (data/nova_events.db).
"""
from __future__ import annotations

import tempfile
from pathlib import Path


def isolate(tmp: Path | None = None) -> Path:
    import core
    tmp = Path(tmp or tempfile.mkdtemp(prefix="jv-data-"))
    (tmp / "log").mkdir(parents=True, exist_ok=True)
    core.DATA = tmp
    core.HISTORY_FILE = tmp / "history.jsonl"
    from cognition import db
    db.DB = tmp / "jarvis_cognitive.db"
    from learning import store
    store.DB = tmp / "jarvis_cognitive.db"
    from nova import journal
    journal.use(journal.Journal(tmp / "nova_events.db"))
    return tmp


def real_files() -> dict[str, float]:
    """Отпечаток живых файлов владельца: тест сверяет его до и после (ничего не должно измениться)."""
    root = Path(__file__).resolve().parents[2] / "data"
    out = {}
    for name in ("history.jsonl", "jarvis_cognitive.db", "nova_events.db", "reminders.json", "tasks.json"):
        p = root / name
        out[name] = p.stat().st_mtime if p.exists() else 0.0
    return out
