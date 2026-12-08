"""Обучение через проверку (Jarvis 2.0, этап 8): поправка → тип ошибки → правило-кандидат → проверка → включение.

Правило — это «фраза → что она значит» (выученная формулировка, таблица aliases в learning/autolearn). Раньше оно
включалось сразу. Теперь каждое правило сначала проверяется на навыках Джарвиса и только потом работает:

  1. фраза и смысл не пустые и разные; нет запрещённого (деньги, пароли, экзамены);
  2. смысл ведёт в конкретный навык (tool_registry.match) — иначе проверять нечего, остаётся только урок;
  3. контрпримеры: фраза не совпадает с примером другого навыка (правило не должно перехватить чужую команду);
  4. риск: смысл с удалением, питанием ПК (R2) или отправкой наружу (R3) сам не включается — ждёт «да» владельца;
  5. прошло — правило включено, у него номер версии и список проверенных примеров; «отмени последнее обучение»
     откатывает именно его.

Тип ошибки (для журнала и «мои уроки»): INTENT_ERROR (Джарвис не нашёл навык), TOOL_SELECTION_ERROR (взял другой
навык), PARAMETER_ERROR (тот же навык, другие параметры), ASR_ERROR (фраза почти та же — ослышался),
PERMISSION_ERROR (нужно подтверждение). verify_all() перепроверяет включённые правила после обновления навыков.
"""
from __future__ import annotations

import datetime as dt
import difflib
import json
from pathlib import Path

from learning import autolearn, store

SCHEMA = """CREATE TABLE IF NOT EXISTS rules(
  id INTEGER PRIMARY KEY, phrase TEXT NOT NULL, means TEXT NOT NULL, error_type TEXT NOT NULL DEFAULT '',
  target_skill TEXT NOT NULL DEFAULT '', wrong_skill TEXT NOT NULL DEFAULT '', risk TEXT NOT NULL DEFAULT '',
  status TEXT NOT NULL, reason TEXT NOT NULL DEFAULT '', checks TEXT NOT NULL DEFAULT '[]', source TEXT NOT NULL DEFAULT '',
  created_at TEXT NOT NULL, changed_at TEXT NOT NULL)"""

ACTIVE, CANDIDATE, REJECTED, ROLLED_BACK, BROKEN = "active", "candidate", "rejected", "rolled_back", "broken"


def _conn(path: Path | None = None):
    con = store._conn(path)
    con.execute(SCHEMA)
    con.execute(autolearn.SCHEMA)          # откат правила удаляет фразу из aliases — таблица должна быть
    return con


def _now() -> str:
    return dt.datetime.now().isoformat(timespec="seconds")


def classify(phrase: str, wrong_skill: str, means: str, target_skill: str) -> str:
    a, b = autolearn.norm(phrase), autolearn.norm(means)
    if a and b and difflib.SequenceMatcher(None, a, b).ratio() >= 0.8 and len(a.split()) == len(b.split()):
        return "ASR_ERROR"
    if not wrong_skill or wrong_skill.startswith(("llm.", "gemini.", "engine.")):
        return "INTENT_ERROR"
    if wrong_skill == target_skill:
        return "PARAMETER_ERROR"
    return "TOOL_SELECTION_ERROR"


def check(phrase: str, means: str, ran_skill: str = "") -> dict:
    """Проверка правила без включения. -> {"ok", "status", "reason", "target", "risk", "checks": [...]}

    ran_skill — навык, который на самом деле выполнил смысл (переформулировка сработала): это доказательство,
    даже если шаблоны навыка фразу не узнают (её поймал ИИ или условный навык)."""
    import tool_registry
    from gemini_agent import forbidden
    out = {"ok": False, "status": REJECTED, "reason": "", "target": "", "risk": "", "checks": []}
    key, mkey = autolearn.norm(phrase), autolearn.norm(means)
    if len(key.split()) < 2 or not mkey or key == mkey:
        out["reason"] = "фраза слишком короткая или совпадает со смыслом"
        return out
    if forbidden(phrase) or forbidden(means):
        out["reason"] = "запрещённое действие (деньги, пароли, экзамены)"
        return out
    target = tool_registry.match(means)
    target_name = target.name if target else ""
    if not target_name and ran_skill and not ran_skill.startswith(("llm.", "gemini.", "engine.")):
        target_name = ran_skill                    # навык реально выполнил смысл — это и есть проверка
    if not target_name:
        out["reason"] = "смысл не ведёт ни в один навык — проверить нечем, оставил только урок"
        return out
    out["target"] = target_name
    out["checks"].append(f"«{means}» → {target_name}" + ("" if target else " (навык выполнил её)"))
    # контрпримеры: фраза не должна совпасть с примером другого навыка
    for m in tool_registry.manifests().values():
        if m.name == target_name:
            continue
        for ex in m.examples:
            if autolearn.norm(ex) == key:
                out["reason"] = f"перехватило бы команду навыка {m.name} («{ex}»)"
                return out
    out["checks"].append("не совпадает с примерами других навыков")
    taken = tool_registry.match(phrase)
    if taken is not None and taken.name != target_name and taken.risk in ("R2", "R3"):
        out["reason"] = f"фраза уже ведёт в важный навык {taken.name}"
        return out
    risk, who = tool_registry.risk_for(means)
    if who is None:
        risk = tool_registry.risk_of(target_name)
    out["risk"] = risk
    if risk in ("R2", "R3"):
        out.update(ok=False, status=CANDIDATE, reason=f"действие уровня {risk} ({who.name if who else target_name}): "
                   "включу только после «да»")
        return out
    out["checks"].append(f"риск {risk}")
    out.update(ok=True, status=ACTIVE)
    return out


def propose(phrase: str, means: str, wrong_skill: str = "", source: str = "correction",
            path: Path | None = None, ran_skill: str = "") -> dict:
    """Правило из поправки или переформулировки: проверить, записать с версией и (если можно) включить."""
    res = check(phrase, means, ran_skill)
    res["error_type"] = classify(phrase, wrong_skill, means, res.get("target", ""))
    with _conn(path) as con:
        cur = con.execute(
            "INSERT INTO rules(phrase, means, error_type, target_skill, wrong_skill, risk, status, reason, checks, source, "
            "created_at, changed_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
            (autolearn.norm(phrase), means.strip(), res["error_type"], res.get("target", ""), wrong_skill or "",
             res.get("risk", ""), res["status"], res["reason"], json.dumps(res["checks"], ensure_ascii=False), source,
             _now(), _now()))
        res["id"] = cur.lastrowid
    if res["ok"]:
        autolearn.learn(phrase, means, path=path)
    return res


def approve(rule_id: int, path: Path | None = None) -> bool:
    """«Да» владельца на правило-кандидат (R2/R3)."""
    with _conn(path) as con:
        row = con.execute("SELECT * FROM rules WHERE id = ? AND status = ?", (rule_id, CANDIDATE)).fetchone()
        if not row:
            return False
        con.execute("UPDATE rules SET status = ?, changed_at = ? WHERE id = ?", (ACTIVE, _now(), rule_id))
    autolearn.learn(row["phrase"], row["means"], path=path)
    return True


def rollback_last(path: Path | None = None) -> dict | None:
    """Откатить последнее включённое правило (и выученную фразу)."""
    with _conn(path) as con:
        row = con.execute("SELECT * FROM rules WHERE status = ? ORDER BY id DESC LIMIT 1", (ACTIVE,)).fetchone()
        if not row:
            return None
        con.execute("UPDATE rules SET status = ?, changed_at = ? WHERE id = ?", (ROLLED_BACK, _now(), row["id"]))
        con.execute("DELETE FROM aliases WHERE phrase = ?", (row["phrase"],))
    return dict(row)


def rules(status: str = "", limit: int = 50, path: Path | None = None) -> list[dict]:
    with _conn(path) as con:
        q = "SELECT * FROM rules" + (" WHERE status = ?" if status else "") + " ORDER BY id DESC LIMIT ?"
        return [dict(r) for r in con.execute(q, ((status, limit) if status else (limit,))).fetchall()]


def verify_all(path: Path | None = None) -> list[dict]:
    """Перепроверить включённые правила на текущих навыках. Сломанное (навык исчез, фраза теперь чужая) выключается."""
    broken = []
    for r in rules(ACTIVE, 500, path):
        res = check(r["phrase"], r["means"])
        if not res["ok"] and res["status"] != CANDIDATE:   # R2/R3, который владелец уже одобрил, — не поломка
            with _conn(path) as con:
                con.execute("UPDATE rules SET status = ?, reason = ?, changed_at = ? WHERE id = ?",
                            (BROKEN, res["reason"], _now(), r["id"]))
                con.execute("DELETE FROM aliases WHERE phrase = ?", (r["phrase"],))
            broken.append({**r, "reason": res["reason"]})
    return broken


def say(res: dict) -> str:
    """Что сказать владельцу о правиле."""
    if res.get("ok"):
        n = len(res.get("checks", []))
        return f" Правило проверено ({n} проверки) и включено: теперь эта фраза сразу делает «{res.get('target', '')}»."
    if res.get("status") == CANDIDATE:
        return f" Правило не включил сам: {res['reason']} — скажите «включи правило {res['id']}»."
    return f" Правило не включено: {res.get('reason', '')}."
