"""Мост «Джарвис → Claude»: Джарвис сам рассказывает разработчику (Claude Code), что сломалось и чего вы хотите.

Как это работает:
    «Джарвис, передай Клоду: почини громкость в игре»  ──►  data/claude_inbox.jsonl  (+ data/Для_Claude.md)
    навык упал с ошибкой (исключение)                    ──►  туда же, автоматически, с хвостом лога
    Gemini-агент не справился с просьбой                 ──►  туда же: что просили, какие шаги пробовал
Claude Code при открытии проекта читает data/Для_Claude.md (см. CLAUDE.md) — и сразу знает, что, где и почему.

Фоновый Claude (по желанию, «включи автозапуск Клода»): если установлена программа `claude` (Claude Code CLI),
Джарвис сам запускает её в фоне в режиме «только план» — Claude разбирает задачу, ничего не меняя в файлах,
и кладёт ответ в data/claude_answers/<id>.md. Это тратит ваш лимит Claude, поэтому по умолчанию выключено.

Для Claude (из терминала):  python claude_bridge.py list   |   python claude_bridge.py done <id> [что сделано]
"""
from __future__ import annotations

import datetime as dt
import json
import logging
import re
import shutil
import subprocess
import sys
import threading
from pathlib import Path
from typing import Optional

import core

log = logging.getLogger("jarvis.claude_bridge")
_lock = threading.Lock()
RUNNING: dict = {}                     # id → поток фонового Claude

SECRET_RX = re.compile(r"(?i)(token|key|secret|password|пароль|bearer)([\"'=:\s]+)[^\s\"',;]{6,}")


def _files() -> tuple[Path, Path, Path]:
    return core.DATA / "claude_inbox.jsonl", core.DATA / "Для_Claude.md", core.DATA / "claude_answers"


def _clean(text: str, limit: int = 1500) -> str:
    """Без токенов и паролей: отчёт читает человек и ИИ, секретам там не место."""
    return SECRET_RX.sub(r"\1\2***", str(text or ""))[:limit]


def _now() -> str:
    return core.now().strftime("%Y-%m-%d %H:%M:%S")


# ---------------------------------------------------------------------------
# хранилище
# ---------------------------------------------------------------------------

def items(status: Optional[str] = None, limit: int = 500) -> list[dict]:
    inbox, _, _ = _files()
    if not inbox.exists():
        return []
    out = []
    for line in inbox.read_text(encoding="utf-8").splitlines()[-limit:]:
        try:
            rec = json.loads(line)
        except ValueError:
            continue
        if status is None or rec.get("status") == status:
            out.append(rec)
    return out


def _save_all(rows: list[dict]) -> None:
    inbox, _, _ = _files()
    inbox.parent.mkdir(parents=True, exist_ok=True)
    inbox.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows), encoding="utf-8")


def _new_id(rows: list[dict]) -> str:
    base = core.now().strftime("%m%d-%H%M")
    taken = {r.get("id") for r in rows}
    n = 1
    while f"{base}-{n}" in taken:
        n += 1
    return f"{base}-{n}"


def add(kind: str, text: str, details: Optional[dict] = None, source: str = "") -> dict:
    """kind: task (вы попросили), error (навык упал), agent (агент не справился). Возвращает запись."""
    with _lock:
        rows = items(limit=100000)
        rec = {"id": _new_id(rows), "time": _now(), "kind": kind, "text": _clean(text, 600), "source": source,
               "details": {k: _clean(v) if isinstance(v, str) else v for k, v in (details or {}).items()},
               "status": "new", "count": 1}
        rows.append(rec)
        _save_all(rows)
    write_report()
    core.emit({"type": "claude_inbox", "id": rec["id"], "kind": kind})
    return rec


def crash(skill_name: str, phrase: str, exc: BaseException) -> Optional[dict]:
    """Навык упал. Одна и та же ошибка не плодит записи: растёт счётчик (за 24 ч)."""
    sig = f"{skill_name}|{type(exc).__name__}|{str(exc)[:120]}"
    with _lock:
        rows = items(limit=100000)
        day_ago = (core.now() - dt.timedelta(hours=24)).strftime("%Y-%m-%d %H:%M:%S")
        for r in reversed(rows):
            if r.get("kind") == "error" and r.get("details", {}).get("sig") == sig and r.get("status") == "new" \
                    and r.get("time", "") >= day_ago:
                r["count"] = int(r.get("count", 1)) + 1
                r["last"] = _now()
                r.setdefault("details", {}).setdefault("phrases", [])
                if phrase and phrase not in r["details"]["phrases"]:
                    r["details"]["phrases"] = (r["details"]["phrases"] + [_clean(phrase, 120)])[-5:]
                _save_all(rows)
                break
        else:
            r = None
    if r is not None:
        write_report()
        return r
    import traceback
    tb = "".join(traceback.format_exception(type(exc), exc, exc.__traceback__))[-1800:]
    return add("error", f"Навык {skill_name} упал: {type(exc).__name__}: {exc}",
               {"sig": sig, "skill": skill_name, "phrases": [_clean(phrase, 120)] if phrase else [], "traceback": tb})


def mark(ids: list[str], status: str = "done", note: str = "") -> int:
    """Claude отмечает сделанное: python claude_bridge.py done <id> [что сделано]."""
    n = 0
    with _lock:
        rows = items(limit=100000)
        for r in rows:
            if r.get("id") in ids or "all" in ids and r.get("status") == "new":
                r["status"], r["closed"] = status, _now()
                if note:
                    r["note"] = note[:400]
                n += 1
        _save_all(rows)
    write_report()
    return n


# ---------------------------------------------------------------------------
# контекст: что было вокруг, когда вы попросили
# ---------------------------------------------------------------------------

def _window() -> str:
    try:
        import interpreter
        return interpreter._window()
    except Exception:  # noqa: BLE001
        return ""


def _log_errors(n: int = 25) -> list[str]:
    """Последние строки лога с ошибками (без секретов)."""
    path = core.DATA / "assistant.log"
    try:
        with path.open("rb") as f:
            f.seek(0, 2)
            f.seek(max(0, f.tell() - 200_000))
            tail = f.read().decode("utf-8", "replace").splitlines()
    except OSError:
        return []
    bad = [ln for ln in tail if re.search(r"ERROR|Traceback|Exception|WARNING", ln)]
    return [_clean(ln, 300) for ln in bad[-n:]]


def context() -> dict:
    hist = []
    try:
        for h in core.read_history(8)[-6:]:
            hist.append(f"{h.get('time', '')[-8:-3]} {h.get('source', '')}: «{h.get('user', '')[:120]}» → "
                        f"«{(h.get('reply') or '')[:160]}»")
    except Exception:  # noqa: BLE001
        pass
    fails = []
    try:
        import interpreter
        fails = [f"«{r.get('heard', '')[:80]}» — {r.get('reason', '')[:100]}" for r in interpreter.read(5)]
    except Exception:  # noqa: BLE001
        pass
    return {"window": _window(), "last_skill": core.LAST_ACTION.get("skill", ""), "history": hist,
            "failed_commands": fails}


def tell(text: str, source: str = "голос") -> dict:
    """«Передай Клоду: …» — задача от владельца с тем, что было вокруг."""
    rec = add("task", text, {**context(), "log": _log_errors(15)}, source=source)
    maybe_run(rec)
    return rec


# ---------------------------------------------------------------------------
# читаемый отчёт для Claude
# ---------------------------------------------------------------------------

KIND_TITLE = {"task": "Задача от владельца", "error": "Ошибка в навыке", "agent": "Gemini-агент не справился"}


def write_report() -> str:
    _, md, answers = _files()
    rows = items(limit=100000)
    open_rows = [r for r in rows if r.get("status") in ("new", "answered")][::-1]
    closed = [r for r in rows if r.get("status") not in ("new", "answered")][-8:][::-1]
    out = ["# Для Claude: что сломалось в Джарвисе и что хочет владелец", "",
           "Этот файл пишет сам Джарвис (claude_bridge.py). Сначала прочитай открытые записи, разберись в причине по коду, "
           "предложи владельцу исправление. Сделал — отметь: `python claude_bridge.py done <id> \"что сделано\"`. "
           "Ограничения проекта (тесты в песочнице, assistant.py не трогать и т. д.) — в памяти проекта.", "",
           f"Обновлено {_now()}. Открыто: {len(open_rows)}.", ""]
    if not open_rows:
        out += ["Открытых записей нет.", ""]
    for r in open_rows:
        d = r.get("details") or {}
        head = f"## [{r['id']}] {KIND_TITLE.get(r.get('kind'), r.get('kind'))} — {r.get('time', '')[:16]}"
        if int(r.get("count", 1)) > 1:
            head += f" (повторилось {r['count']} раз, последний — {r.get('last', '')[:16]})"
        out += [head, "", r.get("text", ""), ""]
        if r.get("status") == "answered":
            out += [f"Фоновый Claude уже ответил: data/claude_answers/{r['id']}.md", ""]
        for key, title in (("request", "Просьба"), ("window", "Активное окно"), ("last_skill", "Последний навык"),
                           ("skill", "Навык")):
            if d.get(key):
                out.append(f"- {title}: {d[key]}")
        for key, title in (("phrases", "Фразы"), ("steps", "Шаги агента"), ("history", "Последние команды"),
                           ("failed_commands", "Несделанные голосовые команды"), ("log", "Лог (ошибки)")):
            if d.get(key):
                out.append(f"- {title}:")
                out += [f"    - {x}" for x in d[key]]
        if d.get("traceback"):
            out += ["", "```", d["traceback"].rstrip(), "```"]
        out.append("")
    if closed:
        out += ["## Закрытые недавно", ""]
        out += [f"- [{r['id']}] {r.get('status')}: {r.get('text', '')[:100]}" + (f" — {r['note']}" if r.get("note") else "")
                for r in closed]
        out.append("")
    md.parent.mkdir(parents=True, exist_ok=True)
    md.write_text("\n".join(out), encoding="utf-8")
    return str(md)


# ---------------------------------------------------------------------------
# фоновый Claude Code (по желанию)
# ---------------------------------------------------------------------------

def cli() -> Optional[str]:
    path = core.setting("claude_bridge", "cli_path", "") or ""
    if path and Path(path).exists():
        return path
    return shutil.which("claude") or shutil.which("claude.cmd")


def auto() -> bool:
    return bool(core.setting("claude_bridge", "auto", False))


PROMPT = """Ты Claude Code в проекте голосового ассистента «Джарвис» (папка {base}). Владелец попросил через Джарвиса:
«{text}»
Контекст, который собрал Джарвис:
{ctx}
Полный список открытых задач — data/Для_Claude.md.
Найди по коду причину и предложи исправление: какие файлы, что именно поменять, как проверить. Файлы НЕ меняй —
это решит владелец. Отвечай по-русски, коротко и по делу."""


def maybe_run(rec: dict) -> bool:
    """Запустить фоновый Claude, если включено и программа есть. False — запись просто ждёт в файле."""
    exe = cli()
    if not auto() or not exe or core.CONFIG.get("_game_mode"):
        return False
    t = threading.Thread(target=_run_cli, args=(exe, rec), daemon=True, name=f"claude-{rec['id']}")
    RUNNING[rec["id"]] = t
    t.start()
    return True


def _run_cli(exe: str, rec: dict) -> None:
    _, _, answers = _files()
    ctx = json.dumps(rec.get("details") or {}, ensure_ascii=False, indent=1)[:4000]
    prompt = PROMPT.format(base=core.BASE, text=rec.get("text", ""), ctx=ctx)
    try:
        p = subprocess.run([exe, "-p", prompt, "--permission-mode", "plan", "--output-format", "text"],
                           cwd=str(core.BASE), capture_output=True, text=True, encoding="utf-8", errors="replace",
                           timeout=int(core.setting("claude_bridge", "timeout_s", 600)),
                           creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        answer = (p.stdout or "").strip() or f"(Claude ничего не ответил, код {p.returncode}: {(p.stderr or '')[:300]})"
    except (OSError, subprocess.TimeoutExpired) as e:
        answer = f"(Фоновый Claude не запустился: {e.__class__.__name__})"
    answers.mkdir(parents=True, exist_ok=True)
    (answers / f"{rec['id']}.md").write_text(f"# Ответ Claude на [{rec['id']}]\n\nЗадача: {rec.get('text', '')}\n\n{answer}\n",
                                             encoding="utf-8")
    mark([rec["id"]], "answered")
    RUNNING.pop(rec["id"], None)
    try:
        core.speak("Claude разобрал вашу задачу. Скажите: что ответил Клод.")
    except Exception:  # noqa: BLE001
        pass


def last_answer() -> Optional[tuple[str, str]]:
    _, _, answers = _files()
    if not answers.exists():
        return None
    files = sorted(answers.glob("*.md"), key=lambda p: p.stat().st_mtime)
    if not files:
        return None
    return files[-1].stem, files[-1].read_text(encoding="utf-8")


def summary() -> str:
    rows = items("new")
    tasks = sum(1 for r in rows if r.get("kind") == "task")
    errs = len(rows) - tasks
    return f"{tasks} задач и {errs} ошибок ждут Claude" if rows else "для Claude ничего не ждёт"


if __name__ == "__main__":      # для Claude: python claude_bridge.py list | done <id> [заметка]
    sys.stdout.reconfigure(encoding="utf-8")
    core.load_config()
    cmd = sys.argv[1] if len(sys.argv) > 1 else "list"
    if cmd == "done" and len(sys.argv) > 2:
        print(f"Закрыто: {mark([sys.argv[2]], 'done', ' '.join(sys.argv[3:]))}")
    elif cmd == "skip" and len(sys.argv) > 2:
        print(f"Отложено: {mark([sys.argv[2]], 'skipped', ' '.join(sys.argv[3:]))}")
    else:
        for r in items():
            if r.get("status") in ("new", "answered"):
                print(f"[{r['id']}] {r['kind']} x{r.get('count', 1)}: {r['text'][:120]}")
        print("Отчёт:", write_report())
