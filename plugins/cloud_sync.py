"""Синхронизация памяти ноутбука с облачным Джарвисом (cloud_core, Telegram-бот 24/7).

Раз в минуту, пока ноутбук включён и облако настроено ([cloud_node] в config.toml + токен ноды):
  * отправляет в облако свои заметки (notes.md), дела (tasks.json), напоминания (reminders.json), факты о хозяине
    (cognition: «запомни, что я …») и новые строки истории команд — облако помнит всё, что вы говорили ноутбуку;
  * забирает из облака то, что вы сказали боту, пока ноутбук был выключен: новые заметки, дела, напоминания и факты
    появляются здесь, сделанные и удалённые — отмечаются и здесь.

Кто правил запись последним, тот и прав — это решает облако (Memory.apply). Удаление тоже доезжает до другой стороны.
В игре синхронизация ждёт. Состояние (курсор и что уже отправлено) — в data/cloud_sync.json.
"""

from __future__ import annotations

import datetime as dt
import hashlib
import json
import re
import threading
import time
import urllib.error
import urllib.request

import core
from core import Ctx, skill

STATE_FILE = core.DATA / "cloud_sync.json"
NOTES = core.DATA / "notes.md"
TASKS = core.DATA / "tasks.json"
REMS = core.DATA / "reminders.json"
PERIOD_S = 60
BATCH = 400
_LOCK = threading.Lock()
ST: dict = {"last": 0.0, "error": "", "pushed": 0, "pulled": 0, "running": False}


def _h(*parts) -> str:
    return hashlib.sha1("|".join(str(p) for p in parts).encode("utf-8")).hexdigest()[:15]


def _ts(iso: str | None) -> float:
    """Локальное время ноутбука (naive ISO) -> метка времени."""
    if not iso:
        return 0.0
    try:
        return dt.datetime.fromisoformat(str(iso).replace(" ", "T")).timestamp()
    except ValueError:
        return 0.0


def _iso(ts: float, spec: str = "minutes") -> str | None:
    return dt.datetime.fromtimestamp(ts).isoformat(timespec=spec) if ts else None


def _load_state() -> dict:
    s = core.load_json(STATE_FILE, {})
    for k in ("notes", "todos", "rems", "facts", "alias"):     # alias: свой ключ строки -> uid записи, пришедшей из облака
        s.setdefault(k, {})
    s.setdefault("cursor", 0.0)
    s.setdefault("hist_lines", 0)
    return s


# --------------------------------------------------------------------- локальные данные -> строки облака
def _local_notes(alias: dict | None = None) -> dict[str, dict]:
    out, alias = {}, alias or {}
    if NOTES.exists():
        for ln in NOTES.read_text(encoding="utf-8").splitlines():
            m = re.match(r"^- (\d{4}-\d{2}-\d{2} \d{2}:\d{2}) — (.*)$", ln)
            if m and m.group(2).strip():
                k = "n" + _h(m.group(1), m.group(2))
                out[alias.get(k, k)] = {"time": m.group(1), "text": m.group(2)}
    return out


def _task_uid(t: dict) -> str:
    tid = str(t.get("id", ""))
    return tid if len(tid) == 16 else "t" + tid


def _rem_uid(r: dict) -> str:
    return str(r.get("uid") or "r" + _h(r.get("at"), r.get("text")))


def _facts(alias: dict | None = None) -> dict[str, str]:
    alias = alias or {}
    try:
        from cognition import memory as cm
        keys = (("f" + _h(f["text"].strip().lower()), f["text"]) for f in cm.facts())
        return {alias.get(k, k): t for k, t in keys}
    except Exception:  # noqa: BLE001 — нет когнитивной памяти: факты просто не синхронизируем
        return {}


def collect(state: dict, now: float) -> dict:
    """Что изменилось на ноутбуке с прошлого раза (state хранит отпечатки уже отправленного)."""
    push: dict = {"notes": [], "todos": [], "reminders": [], "facts": [], "chat": []}
    notes = _local_notes(state["alias"])
    for u, n in notes.items():
        if u not in state["notes"]:
            push["notes"].append({"uid": u, "text": n["text"], "updated": now, "source": "ноутбук"})
    for u in set(state["notes"]) - set(notes):
        push["notes"].append({"uid": u, "text": state["notes"][u] or "-", "deleted": 1, "updated": now})
    tasks = {_task_uid(t): t for t in core.load_json(TASKS, [])}
    for u, t in tasks.items():
        sig = _h(t.get("text"), bool(t.get("done")), t.get("due"))
        if state["todos"].get(u) != sig:
            push["todos"].append({"uid": u, "text": t.get("text", ""), "done": 1 if t.get("done") else 0,
                                  "due": _ts(t.get("due")), "updated": now, "source": "ноутбук"})
    for u in set(state["todos"]) - set(tasks):
        push["todos"].append({"uid": u, "text": "-", "deleted": 1, "updated": now})
    rems = {_rem_uid(r): r for r in core.load_json(REMS, [])}
    for u, r in rems.items():
        if u not in state["rems"]:
            push["reminders"].append({"uid": u, "text": r.get("text", ""), "at": _ts(r.get("at")), "updated": now, "source": "ноутбук"})
    for u, at in state["rems"].items():
        if u not in rems and at > now + 60:          # отменили заранее; сработавшее облако отметит само
            push["reminders"].append({"uid": u, "text": "-", "deleted": 1, "updated": now})
    facts = _facts(state["alias"])
    for u, text in facts.items():
        if u not in state["facts"]:
            push["facts"].append({"uid": u, "text": text, "updated": now, "source": "ноутбук"})
    for u in set(state["facts"]) - set(facts):
        push["facts"].append({"uid": u, "text": state["facts"][u] or "-", "deleted": 1, "updated": now})
    # история команд: только новые строки
    if core.HISTORY_FILE.exists():
        lines = core.HISTORY_FILE.read_text(encoding="utf-8").splitlines()
        start = state["hist_lines"] if state["hist_lines"] <= len(lines) else 0      # файл обрезали — начать сначала
        for ln in lines[start:start + BATCH]:
            try:
                rec = json.loads(ln)
            except ValueError:
                continue
            ts, key = _ts(rec.get("time")), _h(rec.get("time"), rec.get("user"))
            if rec.get("user"):
                push["chat"].append({"uid": "hu" + key, "role": "user", "text": rec["user"], "source": rec.get("source") or "ноутбук", "ts": ts})
            if rec.get("reply"):
                push["chat"].append({"uid": "hj" + key, "role": "jarvis", "text": rec["reply"], "source": rec.get("source") or "ноутбук",
                                     "who": "ai" if rec.get("ai") or rec.get("engine") in ("brain", "llm", "chat") else "jarvis", "ts": ts + 0.5})
        push["_hist_to"] = min(len(lines), start + BATCH)
    return push


def remember_pushed(state: dict, push: dict) -> None:
    for r in push["notes"]:
        if r.get("deleted"):
            state["notes"].pop(r["uid"], None)
        else:
            state["notes"][r["uid"]] = r["text"]
    for r in push["todos"]:
        if r.get("deleted"):
            state["todos"].pop(r["uid"], None)
    for t in core.load_json(TASKS, []):
        state["todos"][_task_uid(t)] = _h(t.get("text"), bool(t.get("done")), t.get("due"))
    for r in push["reminders"]:
        if r.get("deleted"):
            state["rems"].pop(r["uid"], None)
        else:
            state["rems"][r["uid"]] = r["at"]
    for r in push["facts"]:
        if r.get("deleted"):
            state["facts"].pop(r["uid"], None)
        else:
            state["facts"][r["uid"]] = r["text"]
    if "_hist_to" in push:
        state["hist_lines"] = push["_hist_to"]


# --------------------------------------------------------------------- облако -> ноутбук
def apply_changes(state: dict, ch: dict) -> int:
    n = 0
    with core.file_lock:
        # заметки
        notes = _local_notes(state["alias"])
        lines = NOTES.read_text(encoding="utf-8").splitlines() if NOTES.exists() else []
        changed = False
        for r in ch.get("notes", []):
            u = r["uid"]
            if r.get("deleted"):
                text = state["notes"].pop(u, None)
                if u in notes or text:
                    want = notes.get(u, {}).get("text") or text
                    lines = [ln for ln in lines if not ln.endswith("— " + want)] if want else lines
                    changed = True
                    n += 1
            elif u not in notes and u not in state["notes"]:
                when = f"{dt.datetime.fromtimestamp(r['created']):%Y-%m-%d %H:%M}"
                lines.append(f"- {when} — {r['text']}")
                state["notes"][u] = r["text"]
                state["alias"]["n" + _h(when, r["text"])] = u
                changed = True
                n += 1
        if changed:
            NOTES.write_text("".join(ln + "\n" for ln in lines), encoding="utf-8")
        # дела
        tasks = core.load_json(TASKS, [])
        by = {_task_uid(t): t for t in tasks}
        tchanged = False
        for r in ch.get("todos", []):
            u, t = r["uid"], by.get(r["uid"])
            if r.get("deleted"):
                if t:
                    tasks.remove(t)
                    tchanged = True
                    n += 1
                state["todos"].pop(u, None)
                continue
            due = _iso(r.get("due") or 0)
            if t is None:
                t = {"id": u[1:] if u.startswith("t") and len(u) == 9 else u, "text": r["text"], "done": bool(r.get("done")),
                     "lang": "ru", "created": _iso(r.get("created") or time.time()), "due": due}
                tasks.append(t)
            else:
                if (t.get("text"), bool(t.get("done")), t.get("due")) == (r["text"], bool(r.get("done")), due):
                    state["todos"][u] = _h(t.get("text"), bool(t.get("done")), t.get("due"))
                    continue
                t.update(text=r["text"], done=bool(r.get("done")), due=due)
                if t["done"]:
                    t.setdefault("done_at", _iso(time.time()))
            state["todos"][u] = _h(t.get("text"), bool(t.get("done")), t.get("due"))
            tchanged = True
            n += 1
        if tchanged:
            core.save_json(TASKS, tasks)
        # напоминания
        rems = core.load_json(REMS, [])
        by = {_rem_uid(x): x for x in rems}
        rchanged = False
        now = time.time()
        for r in ch.get("reminders", []):
            u, x = r["uid"], by.get(r["uid"])
            gone = r.get("deleted") or (r.get("sent") and (r.get("at") or 0) <= now)
            if gone:
                if x:
                    rems.remove(x)
                    rchanged = True
                    n += 1
                state["rems"].pop(u, None)
                continue
            at = _iso(r.get("at") or 0, "seconds")
            if x is None and (r.get("at") or 0) > now:
                rems.append({"at": at, "text": r["text"], "lang": "ru", "kind": "reminder", "uid": u})
                rchanged = True
                n += 1
            elif x is not None and x.get("at") != at and (r.get("at") or 0) > now:
                x["at"] = at                       # повтор «каждый день»: облако сдвинуло время на следующий раз
                rchanged = True
            state["rems"][u] = r.get("at") or 0
        if rchanged:
            core.save_json(REMS, rems)
    # факты (в когнитивной памяти: там же считается их смысловой вектор)
    for r in ch.get("facts", []):
        u = r["uid"]
        try:
            from cognition import memory as cm
            if r.get("deleted"):
                for f in cm.facts():
                    if f["text"].strip().lower() == str(state["facts"].get(u) or r["text"]).strip().lower():
                        cm.delete_fact(f["id"])
                        n += 1
                state["facts"].pop(u, None)
            elif u not in state["facts"]:
                if r["text"].strip().lower() not in {t.lower() for t in _facts(state["alias"]).values()}:
                    cm.add_fact(r["text"])
                    n += 1
                state["facts"][u] = r["text"]
                state["alias"]["f" + _h(r["text"].strip().lower())] = u
        except Exception:  # noqa: BLE001
            core.log.exception("cloud_sync: факт")
    if n:
        core.emit({"type": "data", "file": "cloud_sync"})
    return n


# --------------------------------------------------------------------- связь
def _target() -> tuple[str, str]:
    import connections
    cfg = core.CONFIG.get("cloud_node", {}) or {}
    url = str(cfg.get("url", "")).strip().rstrip("/")
    if not cfg.get("enabled") or not url:
        return "", ""
    if not url.startswith("https://") and "127.0.0.1" not in url and "localhost" not in url and ".ts.net" not in url:
        return "", ""
    return url, connections.get_secret("cloud:node_token") or ""


def _http_post(url: str, token: str, body: dict) -> dict:
    req = urllib.request.Request(url + "/api/node/sync", data=json.dumps(body, ensure_ascii=False).encode("utf-8"),
                                 headers={"Authorization": "Bearer " + token, "Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.loads(r.read())


def sync_once(post=None, url: str = "", token: str = "") -> dict:
    """Один обмен: отправить изменения ноутбука, забрать облачные. Возвращает {pushed, pulled} или {error}."""
    if not url:
        url, token = _target()
    if not url or not token:
        return {"error": "облако не настроено"}
    post = post or _http_post
    with _LOCK:
        state = _load_state()
        push = collect(state, time.time())
        body = {"cursor": state["cursor"], "push": {k: v for k, v in push.items() if not k.startswith("_")}}
        try:
            res = post(url, token, body)
        except (urllib.error.URLError, OSError, ValueError) as e:
            ST.update(error=str(e)[:200])
            return {"error": str(e)[:200]}
        remember_pushed(state, push)
        ch = res.get("changes") or {}
        pulled = apply_changes(state, ch)
        state["cursor"] = float(ch.get("cursor") or state["cursor"])
        core.save_json(STATE_FILE, state)
    pushed = sum(len(v) for k, v in push.items() if not k.startswith("_"))
    ST.update(last=time.time(), error="", pushed=ST["pushed"] + pushed, pulled=ST["pulled"] + pulled)
    return {"pushed": pushed, "pulled": pulled}


def _loop() -> None:
    time.sleep(20)
    while True:
        try:
            if not core.CONFIG.get("_game_mode") and _target()[0]:
                sync_once()
        except Exception:  # noqa: BLE001 — сбой одного обмена не останавливает синхронизацию
            core.log.exception("cloud_sync")
        time.sleep(PERIOD_S)


@core.on_start
def _start() -> None:
    if not ST["running"]:
        ST["running"] = True
        threading.Thread(target=_loop, name="cloud-sync", daemon=True).start()


@skill("cloud.sync", title={"ru": "Синхронизировать память с облаком"},
       patterns={"ru": [r"синхронизируй(?:ся)? (?:с облаком|память|облако)", r"синхронизация (?:с )?облак"]},
       examples={"ru": ["Синхронизируй с облаком"]}, priority=6)
def sync_now(ctx: Ctx) -> str:
    r = sync_once()
    if r.get("error"):
        return f"Синхронизация не вышла: {r['error']}."
    return f"Синхронизировал с облаком: отправил {r['pushed']}, получил {r['pulled']}."
