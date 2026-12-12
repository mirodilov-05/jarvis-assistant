"""Проактивный движок (Jarvis 3.0, раздел 10 ТЗ, модуль 01): сам замечает важное и сообщает без лишнего шума.

Источники (только разрешённые и уже подключённые; каждый проверяется раз в цикл, не в непрерывном опросе):
- сроки — задачи проектов и домашки: просрочено, сегодня, завтра;
- проекты — блокеры, нет следующего шага, без движения;
- git-репозитории из [proactive] repos — давно нет коммитов, незакоммиченные правки;
- почта — письма ждут ответа, черновики давно ждут одобрения;
- одобрения — срок скоро истечёт;
- процессы — провал, ждут владельца;
- компьютер — мало места на диске, перегрузка памяти;
- ошибки Джарвиса — записи для Claude.

Правила:
- у события есть важность 0–100 и ключ;
- одно и то же не повторяется раньше чем через cooldown часов, если важность не выросла;
- события одного вида объединяются в одно сообщение;
- 70+ — сказать вслух и написать в Telegram (во время игры — только Telegram); 40–69 — только в сводку;
- меньше 40 — только в отчёт дня.
Сам движок ничего не меняет и наружу не отправляет: он наблюдает (L1), анализирует (L2) и предлагает (L3).
Выполнение (L4) — через процессы autonomy и их правила одобрения.
"""
from __future__ import annotations

import datetime as dt
import json
import shutil
import subprocess
import threading
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Callable, Optional

import core

STATE_PATH: Optional[Path] = None
_LOCK = threading.Lock()
LOUD, DIGEST = 70, 40
COOLDOWN_H = 20


@dataclass
class Event:
    key: str
    kind: str
    title: str
    importance: int
    detail: str = ""
    suggest: str = ""


def _st() -> Path:
    return STATE_PATH or core.DATA / "proactive.json"


def _load() -> dict:
    try:
        return json.loads(_st().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {"seen": {}, "log": []}


def _save(s: dict) -> None:
    s["log"] = s.get("log", [])[-300:]
    tmp = _st().with_suffix(".tmp")
    tmp.write_text(json.dumps(s, ensure_ascii=False, indent=1), encoding="utf-8")
    tmp.replace(_st())


def _today() -> dt.date:
    return core.now().date()


# ---------- источники ----------

def src_deadlines() -> list[Event]:
    import executive
    out = []
    for p in executive.load():
        for t in p["tasks"]:
            if t["done"] or not t.get("due"):
                continue
            d = dt.date.fromisoformat(t["due"])
            left = (d - _today()).days
            if left < 0:
                out.append(Event(f"due:{p['title']}:{t['text']}", "срок", f"просрочено: «{t['text']}» ({p['title']})", 90,
                                 f"срок был {t['due']}", "закрыть задачу или перенести срок"))
            elif left <= 1:
                out.append(Event(f"due:{p['title']}:{t['text']}", "срок",
                                 f"{'сегодня' if left == 0 else 'завтра'}: «{t['text']}» ({p['title']})", 80 if left == 0 else 65))
    return out


def src_projects() -> list[Event]:
    import executive
    return [Event(f"risk:{r[:60]}", "проект", r, 55, suggest="«Отчёт руководителя» — что делать дальше") for r in executive.risks()]


def src_repos() -> list[Event]:
    out = []
    for path in core.setting("proactive", "repos", []) or []:
        p = Path(path)
        if not (p / ".git").exists():
            continue
        try:
            last = subprocess.run(["git", "-C", str(p), "log", "-1", "--format=%ct"], capture_output=True, text=True,
                                  timeout=10, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)).stdout.strip()
            dirty = subprocess.run(["git", "-C", str(p), "status", "--porcelain"], capture_output=True, text=True,
                                   timeout=10, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)).stdout.strip()
        except (OSError, subprocess.SubprocessError):
            continue
        if last.isdigit():
            days = (core.now() - dt.datetime.fromtimestamp(int(last))).days
            if days >= 7:
                out.append(Event(f"repo:{p.name}:stale", "репозиторий", f"в «{p.name}» нет коммитов {days} дн.", 45 + min(days, 30)))
        if dirty and len(dirty.splitlines()) >= 1:
            out.append(Event(f"repo:{p.name}:dirty", "репозиторий",
                             f"в «{p.name}» незакоммиченных файлов: {len(dirty.splitlines())}", 35,
                             suggest="закоммитить или убрать лишнее"))
    return out


def src_mail() -> list[Event]:
    out = []
    try:
        import comms_sync
        wait = comms_sync.awaiting_reply(3)
        if wait:
            out.append(Event("mail:awaiting", "почта", f"ждут ответа писем: {len(wait)}", 50 + min(len(wait) * 5, 25),
                             "; ".join(f"{w['from'][:40]} — {w['subject'][:60]}" for w in wait[:3]), "«Разберись с моей почтой»"))
    except Exception:  # noqa: BLE001
        core.log.exception("proactive mail")
    try:
        import mail_assistant
        stale = mail_assistant.stale_drafts(12)
        if stale:
            out.append(Event("mail:drafts", "почта", f"черновики ждут вашего одобрения больше 12 ч: {len(stale)}", 60,
                             suggest="«Что ждёт одобрения»"))
    except Exception:  # noqa: BLE001
        core.log.exception("proactive drafts")
    return out


def src_approvals() -> list[Event]:
    import approvals
    out = []
    soon = core.now() + dt.timedelta(hours=3)
    for a in approvals.pending():
        if dt.datetime.fromisoformat(a["expires"]) < soon:
            out.append(Event(f"appr:{a['id']}", "одобрение", f"скоро истечёт одобрение №{a['n']}: {a['title']}", 60,
                             suggest=f"«Покажи одобрение {a['n']}»"))
    return out


def src_workflows() -> list[Event]:
    import autonomy
    out = []
    for wf in autonomy.load():
        if wf["status"] == "review":
            out.append(Event(f"wf:{wf['id']}:review", "процесс", f"процесс «{wf['title']}» остановился на ошибке", 70,
                             suggest=f"«Отчёт по процессу {wf['title']}»"))
        elif wf["status"] in ("waiting_approval", "waiting_user"):
            out.append(Event(f"wf:{wf['id']}:wait", "процесс", f"процесс «{wf['title']}» ждёт вас", 45,
                             suggest=f"«Продолжи процесс {wf['title']}»"))
    return out


def src_computer() -> list[Event]:
    out = []
    try:
        du = shutil.disk_usage(core.BASE.anchor or "/")
        free = du.free / du.total
        if free < 0.08:
            out.append(Event("pc:disk", "компьютер", f"на диске осталось {free:.0%} места", 75 if free < 0.04 else 55,
                             suggest="«Почисти компьютер»"))
    except OSError:
        pass
    try:
        import psutil
        mem = psutil.virtual_memory().percent
        if mem >= 92:
            out.append(Event("pc:ram", "компьютер", f"память занята на {mem:.0f}%", 50, suggest="«Что тормозит компьютер»"))
    except Exception:  # noqa: BLE001
        pass
    return out


def src_errors() -> list[Event]:
    try:
        import claude_bridge
        new = claude_bridge.items("new")
    except Exception:  # noqa: BLE001
        return []
    return [Event("bridge:new", "ошибки Джарвиса", f"записей для Claude: {len(new)}", 40,
                  suggest="откройте Claude Code — он прочитает data/Для_Claude.md")] if new else []


MODEL_CHECK_H = 24
LIST_MODELS = None        # тесты подменяют: (provider) -> list[str]


def _list_models(name: str) -> list[str]:
    """Список моделей провайдера по его официальному адресу /models. Только где ключ уже есть; без ключа — []."""
    if LIST_MODELS is not None:
        return LIST_MODELS(name)
    from orchestrator import providers as pv
    if name == "anthropic":
        if not pv.CLASSES["anthropic"]().has_key():
            return []
        import anthropic
        key = pv._key("anthropic")
        client = anthropic.Anthropic(api_key=key, timeout=15) if key else anthropic.Anthropic(timeout=15)
        return [m.id for m in client.models.list(limit=100)]
    key = pv._key(name)
    if not key:
        return []
    import requests
    r = requests.get(f"{pv.SPEC[name][1]}/models", headers={"Authorization": f"Bearer {key}"}, timeout=15)
    r.raise_for_status()
    data = r.json()
    items = data.get("data") or data.get("models") or []
    return sorted({str(m.get("id") or m.get("name", "")).replace("models/", "") for m in items} - {""})


def check_models(state: dict) -> list[str]:
    """Раз в сутки: какие модели появились у подключённых провайдеров. Первый раз только запоминает список."""
    last = state.get("models_at", "")
    if last and (core.now() - dt.datetime.fromisoformat(last)).total_seconds() < MODEL_CHECK_H * 3600:
        return []
    from orchestrator import providers as pv
    known = state.setdefault("models", {})
    found = []
    for name in pv.CLASSES:
        if name == "local":
            continue
        try:
            ids = _list_models(name)
        except Exception:  # noqa: BLE001
            core.log.info("proactive: список моделей %s недоступен", name)
            continue
        if not ids:
            continue
        if name in known:
            new = [m for m in ids if m not in set(known[name])]
            found += [f"{name}: {m}" for m in new[:5]]
        known[name] = ids
    state["models_at"] = core.now().isoformat(timespec="seconds")
    if found:
        state["models_new"] = {"at": state["models_at"], "items": found}
    return found


def src_ai_models() -> list[Event]:
    """Сеть здесь не трогается: только то, что нашёл последний суточный check_models (в фоне, из scan)."""
    new = _load().get("models_new") or {}
    if not new.get("items"):
        return []
    if (core.now() - dt.datetime.fromisoformat(new["at"])).days >= 3:
        return []
    items = new["items"]
    return [Event("models:" + ",".join(items)[:120], "новые ИИ-модели", f"появились модели: {', '.join(items[:4])}"
                  + (f" и ещё {len(items) - 4}" if len(items) > 4 else ""), 45,
                  suggest="спросите «что нового в модели …» — решите, стоит ли переключать роль консилиума")]


SOURCES: dict[str, Callable[[], list[Event]]] = {
    "deadlines": src_deadlines, "projects": src_projects, "repos": src_repos, "mail": src_mail,
    "approvals": src_approvals, "workflows": src_workflows, "computer": src_computer, "errors": src_errors,
    "ai_models": src_ai_models}


# ---------- анализ и уведомления ----------

def collect() -> list[Event]:
    off = set(core.setting("proactive", "off_sources", []) or [])
    out = []
    for name, fn in SOURCES.items():
        if name in off:
            continue
        try:
            out.extend(fn())
        except Exception:  # noqa: BLE001
            core.log.exception("proactive source %s", name)
    return sorted(out, key=lambda e: -e.importance)


def fresh(events: list[Event], state: dict) -> list[Event]:
    """Новые или ставшие важнее; повтор — не раньше COOLDOWN_H часов."""
    now = core.now()
    out = []
    for e in events:
        prev = state["seen"].get(e.key)
        if prev:
            age = (now - dt.datetime.fromisoformat(prev["at"])).total_seconds() / 3600
            if age < COOLDOWN_H and e.importance <= prev["importance"]:
                continue
        out.append(e)
    return out


def group(events: list[Event]) -> list[str]:
    by: dict[str, list[Event]] = {}
    for e in events:
        by.setdefault(e.kind, []).append(e)
    msgs = []
    for kind, es in by.items():
        top = es[0]
        tail = f" и ещё {len(es) - 1}" if len(es) > 1 else ""
        msgs.append(f"{kind.capitalize()}: {top.title}{tail}." + (f" Предлагаю: {top.suggest}." if top.suggest else ""))
    return msgs


def _gaming() -> bool:
    return bool(getattr(core, "_overrides", {}).get("game"))


def _telegram(text: str) -> bool:
    try:
        import remote_bot
        if remote_bot.token() and remote_bot.owner_id():
            remote_bot.send(remote_bot.owner_id(), "🔔 " + text)
            return True
    except Exception:  # noqa: BLE001
        core.log.exception("proactive telegram")
    return False


def _hidden_by_owner(e: Event) -> bool:
    """Владелец скрыл или отложил этот пункт в окне (attention.py) — не беспокоим."""
    try:
        import attention
        st = attention.load_state()
    except Exception:  # noqa: BLE001
        return False
    key = f"pro:{e.key}"
    until = st["snoozed"].get(key)
    if until and until > core.now().strftime("%Y-%m-%dT%H:%M"):
        return True
    dis = st["dismissed"].get(key)
    return bool(dis) and attention.RANK[attention.level_of(e.importance)] >= attention.RANK.get(dis, 3)


def _channels(importance: int) -> list[str]:
    """Каналы по правилам владельца: тихие часы и игра — только «срочно» и только Telegram."""
    try:
        import attention
        item = {"level": attention.level_of(importance)}
        return attention.should_notify(item, attention.load_state()["notify"], _gaming())
    except Exception:  # noqa: BLE001
        return ["telegram"] + ([] if _gaming() else ["voice"])


def scan(notify: bool = True) -> dict:
    """Один проход. {loud: [...], digest: [...], quiet: n}. Состояние повторов — в data/proactive.json."""
    if "ai_models" not in set(core.setting("proactive", "off_sources", []) or []):
        try:
            st = _load()
            if check_models(st):
                with _LOCK:
                    cur = _load()
                    cur.update({k: st[k] for k in ("models", "models_at", "models_new") if k in st})
                    _save(cur)
            elif st.get("models_at") != _load().get("models_at"):
                with _LOCK:
                    cur = _load()
                    cur.update({k: st[k] for k in ("models", "models_at") if k in st})
                    _save(cur)
        except Exception:  # noqa: BLE001
            core.log.exception("proactive models")
    with _LOCK:
        state = _load()
        events = [e for e in collect() if not _hidden_by_owner(e)]
        new = fresh(events, state)
        loud = [e for e in new if e.importance >= LOUD]
        digest = [e for e in new if DIGEST <= e.importance < LOUD]
        now = core.now().isoformat(timespec="seconds")
        for e in loud + digest:
            state["seen"][e.key] = {"at": now, "importance": e.importance}
        state["log"].extend({"at": now, **asdict(e)} for e in loud + digest)
        state["last_scan"] = now
        _save(state)
    msgs = group(loud)
    if notify and msgs and not core.setting("proactive", "muted", False):
        text = " ".join(msgs)
        ch = _channels(max(e.importance for e in loud))
        if "telegram" in ch:
            _telegram(text)
        if "voice" in ch:
            try:
                core.speak(text, "ru")
            except Exception:  # noqa: BLE001
                pass
        if "windows" in ch:
            try:
                import notify_win
                notify_win.toast("важное", text)
            except Exception:  # noqa: BLE001
                pass
        core.emit({"type": "proactive", "text": text})
    return {"loud": msgs, "digest": group(digest), "quiet": len(events) - len(loud) - len(digest), "all": events}


def say_now() -> str:
    events = collect()
    if not events:
        return "Ничего важного: сроков на сегодня нет, процессы в порядке, ошибок нет."
    return "Что важно: " + " ".join(group(events[:12]))


def daily() -> str:
    import executive
    parts = [executive.say_report()]
    ev = collect()
    if ev:
        parts.append("Внимание: " + " ".join(group(ev[:8])))
    import approvals
    parts.append(approvals.summary())
    return " ".join(parts)


def weekly() -> str:
    import autonomy
    import executive
    edge = (core.now() - dt.timedelta(days=7)).isoformat(timespec="minutes")
    done_tasks = [t["text"] for p in executive.load() for t in p["tasks"] if t["done"] and (t.get("done_at") or "") >= edge]
    wfs = [w for w in autonomy.load() if w.get("created", "") >= edge[:16]]
    finished = [w["title"] for w in wfs if w["status"] == "done"]
    failed = [w["title"] for w in wfs if w["status"] == "review"]
    spend = ""
    try:
        import orchestrator
        s = orchestrator.spend(7)
        if s:
            total = sum(v["dollars"] for v in s.values())
            spend = f" Модели за неделю: вызовов {sum(v['calls'] for v in s.values())}, около ${total:.2f}."
    except Exception:  # noqa: BLE001
        pass
    st = _load()
    seen = [x for x in st.get("log", []) if x.get("at", "") >= edge]
    return (f"Неделя: задач закрыто {len(done_tasks)}" + (f" ({'; '.join(done_tasks[:5])})" if done_tasks else "")
            + f"; процессов завершено {len(finished)}, с ошибкой {len(failed)}"
            + (f" ({', '.join(failed)})" if failed else "") + f"; важных событий {len(seen)}." + spend
            + " Риски сейчас: " + ("; ".join(executive.risks()[:4]) or "нет") + ".")


def _loop() -> None:
    import time
    while True:
        time.sleep(max(5, int(core.setting("proactive", "interval_min", 30))) * 60)
        try:
            import psutil
            if psutil.cpu_percent(interval=1) > 85:          # бережём ресурсы: под нагрузкой проход пропускается
                continue
        except Exception:  # noqa: BLE001
            pass
        try:
            scan()
        except Exception:  # noqa: BLE001
            core.log.exception("proactive scan")


def start() -> bool:
    if not core.setting("proactive", "enabled", True):
        return False
    threading.Thread(target=_loop, daemon=True, name="proactive").start()
    try:
        import attention
        attention.start()          # напоминания о занятиях и домашке — каждые 5 минут
    except Exception:  # noqa: BLE001
        core.log.exception("attention start")
    return True
