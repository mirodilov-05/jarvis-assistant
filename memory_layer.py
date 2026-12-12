"""Единый слой памяти (Jarvis 2.0, этап 7): одна модель записи поверх существующих хранилищ, без миграции.

Тип записи → откуда берётся (хранилище остаётся прежним, этот модуль его только читает):
  profile    — как зовут, язык, характер: config.toml / data/settings.json
  fact       — «запомни факт …»: таблица facts в data/jarvis_cognitive.db (cognition/memory.py)
  episode    — что было: таблица episodes там же (последние)
  procedure  — проверенные правила «фраза → команда» (learning/rules.py, статус active) и привычки (procedures)
  lesson     — поправки владельца: таблица lessons в learning DB (learning/store.py)
  task       — дела и сроки: task_layer.py (пять файлов дел)

У каждой записи: id «тип:ключ», текст, источник, когда создана, область (scope), достоверность (confidence),
срок актуальности (expires, если есть), можно ли исправить. Секреты (пароли, токены, ключи, номера карт, коды из СМС)
в выдачу не попадают и не записываются (remember() откажет). conflicts() показывает факты, которые противоречат друг
другу (две работы, два города) — с датами, чтобы владелец выбрал, а не Джарвис наугад.
"""
from __future__ import annotations

import datetime as dt
import re
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Optional

import core

TYPES = ("profile", "fact", "episode", "procedure", "lesson", "task")

SECRET_RX = re.compile(
    r"(?:парол\w*|password|passwd|токен\w*|token|api[-_ ]?key|ключ api|секретн\w* ключ|cvv|cvc|пин-?код|"
    r"код из смс|одноразов\w* код|AIza[0-9A-Za-z_-]{10,}|sk-[A-Za-z0-9]{12,}|ghp_[A-Za-z0-9]{10,}|"
    r"\b\d{4}[ -]?\d{4}[ -]?\d{4}[ -]?\d{4}\b)", re.I)

# факты, у которых одно значение: две разные «работы» — это противоречие, а два «люблю» — нет
SINGLE_VALUED = (r"я работаю", r"я живу", r"я учусь", r"меня зовут", r"мне \d+ (?:год|лет)", r"мой день рождения",
                 r"я родил\w*", r"мой город", r"моя работа", r"моя профессия")


@dataclass
class MemoryRecord:
    id: str
    type: str
    text: str
    source: str
    created: str = ""
    updated: str = ""
    scope: str = "общее"
    confidence: float = 1.0
    expires: Optional[str] = None
    editable: bool = False

    def to_dict(self) -> dict:
        return asdict(self)


PATHS: dict[str, Path] = {}          # тесты подменяют: {"cognitive": …, "learning": …}


def is_secret(text: str) -> bool:
    return bool(SECRET_RX.search(text or ""))


def _profile() -> list[MemoryRecord]:
    out = []
    name = (core.CONFIG.get("assistant", {}) or {}).get("user_name", "")
    if name:
        out.append(MemoryRecord("profile:name", "profile", f"Владельца зовут {name}", "настройки (config.toml)", editable=True))
    try:
        lang = core.setting("langs", "reply", "") or core.setting("lang", "fixed", "")
    except Exception:  # noqa: BLE001
        lang = ""
    if lang:
        out.append(MemoryRecord("profile:lang", "profile", f"Язык ответов: {lang}", "настройки (settings.json)", editable=True))
    return out


def _facts() -> list[MemoryRecord]:
    from cognition import memory as cm
    return [MemoryRecord(f"fact:{f['id']}", "fact", f["text"], "сказал владелец («запомни факт»)", f.get("created", ""),
                         f.get("created", ""), "о владельце", 1.0, None, True) for f in cm.facts(PATHS.get("cognitive"))]


def _episodes(limit: int = 30) -> list[MemoryRecord]:
    from cognition import db
    with db.conn(PATHS.get("cognitive")) as c:
        rows = [dict(r) for r in c.execute("SELECT id, created, user_text, reply, skill, mistake FROM episodes "
                                           "ORDER BY id DESC LIMIT ?", (limit,)).fetchall()]
    out = []
    for r in rows:
        created = r.get("created", "")
        exp = None
        try:
            exp = (dt.datetime.fromisoformat(created[:19]) + dt.timedelta(days=180)).isoformat(timespec="minutes")
        except ValueError:
            pass
        out.append(MemoryRecord(f"episode:{r['id']}", "episode", f"«{r['user_text'][:80]}» → «{r['reply'][:80]}»",
                                "разговор" + (" (ошибка)" if r.get("mistake") else ""), created, created,
                                r.get("skill") or "разговор", 0.5, exp, False))
    return out


def _procedures() -> list[MemoryRecord]:
    from learning import rules
    out = [MemoryRecord(f"rule:{r['id']}", "procedure", f"«{r['phrase']}» → «{r['means']}»",
                        "проверенное правило (поправка владельца)" if r.get("source") == "correction"
                        else "проверенное правило (переформулировка)", r.get("created_at", ""), r.get("changed_at", ""),
                        r.get("target_skill") or "команды", 0.9, None, True)
           for r in rules.rules("active", 200, PATHS.get("learning"))]
    from cognition import memory as cm
    for h in cm.habits(8, PATHS.get("cognitive")):
        out.append(MemoryRecord(f"habit:{h['phrase']}", "procedure", f"привычка: «{h['phrase']}» ({h['hits']} раз) → {h['skill']}",
                                "замечено по истории", "", "", h["skill"], min(0.9, 0.3 + 0.05 * h["hits"]), None, False))
    return out


def _lessons() -> list[MemoryRecord]:
    from learning import store
    return [MemoryRecord(f"lesson:{x['id']}", "lesson", f"«{x['trigger_text'][:80]}» → {x['right_action'][:80]}",
                         x.get("context") or "урок", x.get("created_at", ""), x.get("last_triggered_at") or x.get("created_at", ""),
                         "поведение Джарвиса", float(x.get("severity") or 0.5), None, True)
            for x in store.lessons(100, PATHS.get("learning")) if not x.get("resolved")]


def _tasks() -> list[MemoryRecord]:
    import task_layer
    return [MemoryRecord(f"task:{x.id}", "task", x.text + (f" (срок {x.due})" if x.due else ""), x.source,
                         scope=x.kind, confidence=1.0, expires=x.due, editable=False)
            for x in task_layer.items()]


_READERS = {"profile": _profile, "fact": _facts, "episode": _episodes, "procedure": _procedures, "lesson": _lessons,
            "task": _tasks}


def records(types: tuple[str, ...] = TYPES) -> list[MemoryRecord]:
    """Все записи нужных типов. Сломанное хранилище не роняет остальные; секреты не выдаются."""
    import logging
    out: list[MemoryRecord] = []
    for t in types:
        try:
            out += _READERS[t]()
        except Exception:  # noqa: BLE001
            logging.getLogger("jarvis.memory_layer").exception("memory source %s", t)
    return [r for r in out if not is_secret(r.text)]


def search(query: str, types: tuple[str, ...] = TYPES, k: int = 8) -> list[MemoryRecord]:
    """Записи по словам запроса; при равенстве — свежее и достовернее выше."""
    import tool_registry
    want = tool_registry.stems(query)
    scored = []
    for r in records(types):
        n = len(want & tool_registry.stems(r.text))
        if n:
            scored.append((-n, -r.confidence, r.updated or r.created or "", r))
    scored.sort(key=lambda x: (x[0], x[1]))
    return [x[3] for x in scored[:k]]


def conflicts() -> list[tuple[MemoryRecord, MemoryRecord]]:
    """Пары фактов об одном и том же с разным значением («я работаю программистом» / «я работаю дизайнером»)."""
    facts = records(("fact",))
    out = []
    for rx in SINGLE_VALUED:
        hits = [f for f in facts if re.match(rx, f.text.strip().lower())]
        for a, b in zip(hits, hits[1:]):
            if a.text.strip().lower() != b.text.strip().lower():
                out.append((a, b))
    return out


def remember(text: str) -> MemoryRecord:
    """Новый факт о владельце через прежнее хранилище. Секреты не записываются."""
    if is_secret(text):
        raise ValueError("секрет")
    from cognition import memory as cm
    fid = cm.add_fact(text, PATHS.get("cognitive"))
    return MemoryRecord(f"fact:{fid}", "fact", text.strip()[:300], "сказал владелец", core.now().isoformat(timespec="minutes"),
                        editable=True)


def forget(record_id: str) -> bool:
    """Удалить или закрыть запись в её собственном хранилище (факт — удалить, урок — закрыть, правило — откатить)."""
    kind, _, key = (record_id or "").partition(":")
    if kind == "fact" and key.isdigit():
        from cognition import memory as cm
        cm.delete_fact(int(key), PATHS.get("cognitive"))
        return True
    if kind == "lesson" and key.isdigit():
        from learning import store
        with store._conn(PATHS.get("learning")) as con:
            return con.execute("UPDATE lessons SET resolved = 1 WHERE id = ?", (int(key),)).rowcount > 0
    if kind == "rule" and key.isdigit():
        from learning import rules
        with rules._conn(PATHS.get("learning")) as con:
            row = con.execute("SELECT phrase FROM rules WHERE id = ? AND status = 'active'", (int(key),)).fetchone()
            if not row:
                return False
            con.execute("UPDATE rules SET status = 'rolled_back' WHERE id = ?", (int(key),))
            con.execute("DELETE FROM aliases WHERE phrase = ?", (row["phrase"],))
        return True
    return False


def correct(record_id: str, new_text: str) -> Optional[MemoryRecord]:
    """Исправить факт: новый текст вместо старого (старый удаляется только если новый записан)."""
    kind, _, key = (record_id or "").partition(":")
    if kind != "fact" or not key.isdigit() or not new_text.strip():
        return None
    rec = remember(new_text)
    forget(record_id)
    return rec


HYPOTHESIS_BELOW = 0.7


def is_hypothesis(r: MemoryRecord) -> bool:
    """Вывод Джарвиса, а не слова владельца: привычки «замечено по истории», пока повторов мало (раздел 9 ТЗ)."""
    return r.source == "замечено по истории" and r.confidence < HYPOTHESIS_BELOW


def describe(r: MemoryRecord) -> str:
    when = f", {r.created[:10]}" if r.created else ""
    hyp = "предположение, не подтверждено: " if is_hypothesis(r) else ""
    return f"[{r.id}] {hyp}{r.text} — {r.source}{when}"


def summary() -> dict:
    out = {t: 0 for t in TYPES}
    for r in records():
        out[r.type] += 1
    return out


# ---- Jarvis 2.0, фазы 4–5: без дублей, хранение по сроку, удаление по просьбе --------------------------------------
def _norm(text: str) -> str:
    return " ".join(re.findall(r"[a-zа-яё0-9]+", (text or "").lower().replace("ё", "е")))


def duplicate_of(text: str) -> Optional[MemoryRecord]:
    """Уже записанный факт с тем же смыслом: совпадает после нормализации или почти совпадает (≥ 0.92)."""
    import difflib
    want = _norm(text)
    for f in records(("fact",)):
        have = _norm(f.text)
        if have == want or (min(len(have), len(want)) > 12 and difflib.SequenceMatcher(None, have, want).ratio() >= 0.92):
            return f
    return None


def remember_once(text: str) -> tuple[MemoryRecord, bool]:
    """Записать факт, если такого ещё нет. (запись, новая ли). Секреты — ValueError, как remember()."""
    if is_secret(text):
        raise ValueError("секрет")
    old = duplicate_of(text)
    return (old, False) if old else (remember(text), True)


def duplicates() -> list[tuple[MemoryRecord, MemoryRecord]]:
    """Пары (оставить, лишний) среди фактов: лишний — более поздний повтор."""
    seen: dict[str, MemoryRecord] = {}
    out = []
    for f in records(("fact",)):
        key = _norm(f.text)
        if key in seen:
            out.append((seen[key], f))
        else:
            seen[key] = f
    return out


def find(query: str, types: tuple[str, ...] = ("fact", "lesson", "procedure")) -> list[MemoryRecord]:
    """Записи, где встречаются все значимые слова запроса (основы слов) — для «забудь всё про …»."""
    import tool_registry
    want = tool_registry.stems(query)
    if not want:
        return []
    return [r for r in records(types) if want <= tool_registry.stems(r.text)]


def old_episodes(days: int | None = None) -> list[int]:
    """id эпизодов старше срока хранения ([memory] episode_days, по умолчанию 180). Ничего не удаляет."""
    days = int(days if days is not None else core.setting("memory", "episode_days", 180))
    edge = (core.now() - dt.timedelta(days=days)).isoformat(timespec="seconds")
    from cognition import db
    with db.conn(PATHS.get("cognitive")) as c:
        return [r[0] for r in c.execute("SELECT id FROM episodes WHERE created < ?", (edge,)).fetchall()]


def drop_episodes(ids: list[int]) -> int:
    from cognition import db
    if not ids:
        return 0
    with db._LOCK, db.conn(PATHS.get("cognitive")) as c:
        return c.executemany("DELETE FROM episodes WHERE id = ?", [(i,) for i in ids]).rowcount


def export(path: Optional[Path] = None) -> Path:
    """Выгрузка всей памяти в JSON для просмотра владельцем (раздел 9 ТЗ). Секреты не выгружаются."""
    out = path or core.DATA / "exports" / f"memory-{core.now():%Y%m%d-%H%M}.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    recs = [{**r.to_dict(), "hypothesis": is_hypothesis(r)} for r in records() if not is_secret(r.text)]
    import json
    out.write_text(json.dumps({"exported": core.now().isoformat(timespec="seconds"), "count": len(recs), "records": recs},
                              ensure_ascii=False, indent=1), encoding="utf-8")
    return out
