"""Автономные процессы (Jarvis 2.0, фаза 13): долгая цель → план из шагов → выполнение с одобрением → отчёт и пересмотр.

Процесс — список шагов-команд Джарвиса («открой отчёт», «напомни завтра в 9 позвонить Ивану»…). Правила:
  - шаг выполняется обычным маршрутом core.route (те же навыки, те же проверки результата);
  - риск шага берётся из паспорта навыка (tool_registry.risk_for): R0–R1 (чтение, безвредное) — сам,
    R2–R3 (меняет файлы / уходит наружу) — только после «да» владельца, R4 — никогда;
  - шаг, который не берёт ни один навык, — «ваш шаг»: процесс ждёт, пока владелец скажет, что сделал;
  - провал шага останавливает процесс со статусом «нужен пересмотр» и причиной; дальше — по решению владельца;
  - за один запуск не больше MAX_STEPS шагов; бесконечных циклов нет;
  - всё записывается в data/workflows.json (переживает перезапуск) и в журнал процесса.
План может составить оркестратор (orchestrator, роль architect) — тогда он показывается и сохраняется только после «да».

Jarvis 3.0 (раздел 3 ТЗ) — тот же движок, расширенный:
  - шаг-инструмент {"tool": имя, "args": {...}}: вызов зарегистрированной функции (TOOLS), а не фразы. Так почта,
    домашка и проверки проектов идут одной цепочкой без ручного вызова модулей; инструмент сам ничего наружу не
    отправляет — внешнее действие оформляется через approvals.request;
  - повторы: у инструмента retries — сколько раз повторить при сбое, прежде чем остановиться на пересмотре;
  - зависимости: step["after"] — номера шагов (с 1), которые должны быть сделаны раньше;
  - пауза / продолжение / отмена; срок (due) и приоритет процесса;
  - восстановление после перезапуска: recover() переводит прерванный шаг «running» обратно в очередь;
  - проверка перед «готово»: VERIFYING — все шаги сделаны и ни одна проверка инструмента не провалилась,
    иначе «нужен пересмотр»; без проверки процесс не завершается;
  - фоновое выполнение: run_due() двигает процессы с auto=True (только безопасные шаги — остальное ждёт);
  - наблюдаемость: observe(wf) — id, цель, план, состояние по ТЗ, инструменты, журнал, ошибки, одобрения,
    проверка, результаты (файлы).
Состояния ТЗ: CREATED, PLANNING, READY, RUNNING, WAITING_FOR_APPROVAL, BLOCKED, VERIFYING, COMPLETED, FAILED, CANCELLED
(state()), внутри хранятся прежние короткие имена.
"""
from __future__ import annotations

import datetime as dt
import json
import re
import threading
import uuid
from pathlib import Path
from typing import Optional

import core

PATH: Optional[Path] = None
_LOCK = threading.Lock()
MAX_STEPS = 3
SOURCE = "процесс"


def _p() -> Path:
    return PATH or core.DATA / "workflows.json"


def load() -> list[dict]:
    try:
        d = json.loads(_p().read_text(encoding="utf-8"))
        return d if isinstance(d, list) else []
    except (OSError, ValueError):
        return []


def save(wfs: list[dict]) -> None:
    tmp = _p().with_suffix(".tmp")
    tmp.write_text(json.dumps(wfs, ensure_ascii=False, indent=1), encoding="utf-8")
    tmp.replace(_p())


def _now() -> str:
    return core.now().isoformat(timespec="minutes")


def _key(t: str) -> str:
    return " ".join(re.findall(r"[a-zа-яё0-9]+", (t or "").lower().replace("ё", "е")))


def split_steps(text: str) -> list[str]:
    parts = re.split(r"\s*(?:;|\n|\bпотом\b|\bзатем\b|\d+[.)]\s)\s*", text)
    return [p.strip(" ,.") for p in parts if p and p.strip(" ,.")]


def _step(s) -> dict:
    base = {"text": "", "status": "todo", "risk": "", "result": "", "at": "", "tries": 0}
    if isinstance(s, dict):
        base.update(s)
        base["text"] = base["text"] or s.get("tool", "")
    else:
        base["text"] = s
    return base


def create(title: str, steps: list, goal: str = "", due: str = "", priority: int = 2, auto: bool = False,
           kind: str = "", budget_usd: float | None = None, start_at: str = "", repeat_h: float = 0) -> dict:
    """steps — фразы-команды или шаги-инструменты {"tool", "args", "text", "after", "retries"}.

    budget_usd — сколько денег на ИИ можно потратить на весь процесс (None — без лимита);
    start_at — не начинать в фоне раньше этого времени (ISO); repeat_h — повторять каждые N часов."""
    wf = {"id": uuid.uuid4().hex[:6], "title": title.strip(), "goal": goal or title.strip(), "status": "ready",
          "created": _now(), "steps": [_step(s) for s in steps], "due": due, "priority": priority, "auto": auto,
          "kind": kind, "files": [], "approvals": [], "verify": "",
          "budget_usd": budget_usd, "spent_usd": 0.0, "start_at": start_at, "repeat_h": repeat_h,
          "log": [f"{_now()} создан, шагов: {len(steps)}"]}
    with _LOCK:
        wfs = load()
        wfs.append(wf)
        save(wfs)
    return wf


def find(name: str) -> Optional[dict]:
    """Процесс по названию: сначала среди незавершённых, потом среди всех."""
    k = _key(name)
    every = load()
    for wfs in ([w for w in every if w["status"] not in ("done", "stopped")], every):
        exact = [w for w in wfs if _key(w["title"]) == k]
        if exact:
            return exact[-1]
        part = [w for w in wfs if k and (k in _key(w["title"]) or _key(w["title"]) in k)]
        if len(part) == 1:
            return part[0]
    return None


def _put(wf: dict) -> None:
    with _LOCK:
        wfs = [w for w in load() if w["id"] != wf["id"]] + [wf]
        save(wfs)


TOOLS: dict[str, dict] = {}      # имя → {"fn": fn(args, wf) -> (ok, text, extra), "risk": "R0".."R1", "retries": n}


def tool(name: str, risk: str = "R1", retries: int = 1):
    """Регистрация инструмента для шагов. Риск выше R1 не разрешён: внешнее — только через approvals.request."""
    if risk not in ("R0", "R1"):
        raise ValueError("инструмент процесса не может сам менять мир наружу — оформите approvals.request")

    def deco(fn):
        TOOLS[name] = {"fn": fn, "risk": risk, "retries": retries}
        return fn
    return deco


def classify(step) -> tuple[str, str]:
    """(риск, навык). Навыка нет → ('manual', ''). Шаг-инструмент — риск инструмента."""
    if isinstance(step, dict):
        if step.get("manual"):                 # план сказал «это делает человек» — навык не подставляем
            return "manual", ""
        if step.get("tool"):
            t = TOOLS.get(step["tool"])
            return (t["risk"], step["tool"]) if t else ("manual", "")
        step = step.get("text", "")
    import tool_registry
    real = [m for m in tool_registry.candidates(step) if m.name not in core.PASS_ON_SKILLS
            and not m.name.startswith(("llm.", "brain.", "nova."))]
    if not real:
        return "manual", ""
    worst = max(real, key=lambda m: tool_registry.RISKS.index(m.risk))
    return worst.risk, worst.name


def _run_tool(step: dict, wf: dict) -> bool:
    t = TOOLS[step["tool"]]
    tries = int(step.get("retries", t["retries"])) + 1
    ok, text, extra = False, "", {}
    for _ in range(max(1, tries)):
        step["tries"] = step.get("tries", 0) + 1
        try:
            ok, text, extra = t["fn"](step.get("args", {}) or {}, wf)
        except Exception as e:  # noqa: BLE001
            core.log.exception("workflow tool %s", step["tool"])
            ok, text, extra = False, f"сбой инструмента: {e}", {}
        if ok:
            break
    extra = extra or {}
    for f in extra.get("files", []):
        if f not in wf.setdefault("files", []):
            wf["files"].append(f)
    for a in extra.get("approvals", []):
        wf.setdefault("approvals", []).append(a)
    if extra.get("verify_failed"):
        step["verify_failed"] = extra["verify_failed"]
    step.update(result=(text or "нет ответа")[:300], at=_now(), status="done" if ok else "failed")
    return ok


def _cost_now() -> float:
    """Сколько долларов ушло на ИИ за последние 2 суток (журнал оркестратора). Разница до/после шага — цена шага."""
    try:
        import orchestrator
        return float(sum(v["dollars"] for v in orchestrator.spend(2).values()))
    except Exception:  # noqa: BLE001
        return 0.0


def over_budget(wf: dict) -> bool:
    b = wf.get("budget_usd")
    return b is not None and float(wf.get("spent_usd") or 0) >= float(b)


def _run(step: dict, wf: dict | None = None) -> bool:
    if step.get("tool"):
        return _run_tool(step, wf if wf is not None else {})
    core.LAST_ACTION.update(skill="", failed=False, verdict=None)
    reply = core.route(step["text"], "ru", SOURCE, core.CONFIG)
    failed = bool(core.LAST_ACTION.get("failed")) or not reply
    v = core.LAST_ACTION.get("verdict")
    status = getattr(v, "status", None) or (v.get("status") if isinstance(v, dict) else None)
    if status in ("failed", "needs_user"):
        failed = True
    step.update(result=(reply or "нет ответа")[:200], at=_now(), status="failed" if failed else "done")
    return not failed


def tick(wf: dict, approved: bool = False, budget: int = MAX_STEPS) -> str:
    """Выполнить следующие шаги. Возвращает отчёт; если нужен ответ владельца — вопрос (и PENDING через caller)."""
    if wf["status"] in ("done", "stopped"):
        return f"Процесс «{wf['title']}» уже {'завершён' if wf['status'] == 'done' else 'остановлен'}."
    if wf["status"] == "paused":
        return f"Процесс «{wf['title']}» на паузе. Продолжить — «продолжи процесс {wf['title']}»."
    done_now = []
    for i, step in enumerate(wf["steps"], 1):
        if step["status"] in ("done", "skipped"):
            continue
        need = [n for n in step.get("after", []) or [] if 1 <= n <= len(wf["steps"])
                and wf["steps"][n - 1]["status"] not in ("done", "skipped")]
        if need:                               # зависимость не сделана — шаг ждёт (порядок по списку её и так соблюдает)
            wf["status"] = "blocked"
            step["status"] = "todo"
            step["result"] = f"ждёт шаг {need[0]}"
            break
        if step["status"] == "failed":
            wf["status"] = "review"
            break
        if budget <= 0:
            break
        risk, skill_name = classify(step if step.get("tool") else step["text"])
        step["risk"] = risk
        if risk == "manual":
            wf["status"] = "waiting_user"
            step["status"] = "waiting"
            break
        if risk == "R4":
            step.update(status="failed", result="запрещённое действие — не выполняю")
            wf["status"] = "review"
            break
        if risk in ("R2", "R3") and not approved and (risk == "R3" or core.ask_needed(step["text"] if isinstance(step, dict) else str(step), skill_name)):
            wf["status"] = "waiting_approval"
            step["status"] = "waiting"
            break
        if over_budget(wf):
            wf["status"] = "waiting_user"
            step["status"] = "waiting"
            step["result"] = (f"лимит денег на процесс исчерпан: ${float(wf.get('spent_usd') or 0):.2f} из "
                              f"${float(wf['budget_usd']):.2f} — поднимите лимит или продолжите сами")
            break
        approved = False                       # «да» относится только к одному шагу
        step["status"] = "running"             # контрольная точка: перезапуск посреди шага не потеряет его
        _put(wf)
        c0 = _cost_now()
        ok = _run(step, wf)
        wf["spent_usd"] = round(float(wf.get("spent_usd") or 0) + max(0.0, _cost_now() - c0), 4)
        budget -= 1
        done_now.append(step["text"])
        wf["log"].append(f"{_now()} {'✓' if ok else '✗'} {step['text']} → {step['result'][:80]}")
        if not ok:
            wf["status"] = "review"
            break
    else:
        wf["status"] = "done" if verify(wf) else "review"
    if wf["status"] not in ("done", "review", "waiting_user", "waiting_approval", "blocked"):
        wf["status"] = "running"
    _put(wf)
    return report(wf, done_now)


def verify(wf: dict) -> bool:
    """VERIFYING: процесс «готов», только если все шаги сделаны/пропущены и ни одна проверка инструмента не провалилась."""
    bad = [s for s in wf["steps"] if s["status"] not in ("done", "skipped") or s.get("verify_failed")]
    wf["verify"] = "ok" if not bad else "не прошла: " + "; ".join(
        f"{s['text']} ({s.get('verify_failed') or s['status']})" for s in bad)[:300]
    wf["log"].append(f"{_now()} проверка: {wf['verify']}")
    if bad:
        for s in bad:
            if s["status"] == "done":
                s["status"] = "failed"
                s["result"] = f"проверка не прошла: {s.get('verify_failed')}"
    return not bad


def waiting_step(wf: dict) -> Optional[dict]:
    return next((s for s in wf["steps"] if s["status"] in ("waiting", "failed")), None)


def report(wf: dict, done_now: list[str] | None = None) -> str:
    total = len(wf["steps"])
    done = sum(1 for s in wf["steps"] if s["status"] in ("done", "skipped"))
    head = f"Процесс «{wf['title']}»: {done} из {total}."
    if done_now:
        head += " Сейчас сделал: " + "; ".join(done_now) + "."
    st = waiting_step(wf)
    if wf["status"] == "done":
        return head + " Всё выполнено."
    if wf["status"] == "waiting_approval" and st:
        return head + f" Следующий шаг «{st['text']}» меняет что-то ({st['risk']}) — выполнить? Да или нет."
    if wf["status"] == "waiting_user" and st:
        return head + f" Шаг «{st['text']}» я сам сделать не могу — скажите «в процессе {wf['title']} шаг сделан», когда сделаете."
    if wf["status"] == "review" and st:
        return head + f" Шаг «{st['text']}» не получился: {st['result']}. Нужен пересмотр: «пропусти шаг в процессе {wf['title']}» или «останови процесс {wf['title']}»."
    if wf["status"] == "blocked":
        st = next((s for s in wf["steps"] if s["status"] == "todo" and s.get("result", "").startswith("ждёт")), None)
        return head + (f" Шаг «{st['text']}» {st['result']}." if st else " Процесс заблокирован.")
    if wf.get("due") and wf["due"] < core.now().date().isoformat() and wf["status"] != "done":
        head += f" Срок {wf['due']} прошёл."
    return head + " Продолжу по команде «продолжи процесс»."


def mark_waiting(wf: dict, status: str) -> Optional[str]:
    st = waiting_step(wf)
    if not st:
        return None
    st.update(status=status, at=_now(), result=st["result"] or ("сделал владелец" if status == "done" else "пропущен"))
    wf["log"].append(f"{_now()} {status}: {st['text']}")
    wf["status"] = "running"
    _put(wf)
    return st["text"]


def stop(wf: dict) -> None:
    wf["status"] = "stopped"
    wf["log"].append(f"{_now()} остановлен владельцем")
    _put(wf)


META = ("autonomy.", "executive.goal", "jarvis3.goal", "goals.", "orchestrator.", "capability.")   # планирование не вызывает само себя


def _known_commands(goal: str, k: int = 30) -> list[str]:
    """Примеры реальных команд Джарвиса, подходящих к цели: план строится из того, что навыки действительно умеют."""
    import tool_registry
    out = []
    for m in tool_registry.search(goal, k=k):
        ex = (m.examples or [""])[0]
        if ex and ex not in out and m.risk != "R4" and not m.name.startswith(META):
            out.append(ex)
    return out


def plan(goal: str) -> list[str]:
    """Шаги от оркестратора (роль architect). Нет провайдеров — пустой список, без выдумки."""
    import orchestrator
    b = orchestrator.Budget(seconds=60, tokens=12000, dollars=0.05, rounds=0)
    known = _known_commands(goal)
    hint = ("\nКоманды, которые Джарвис точно понимает (бери их дословно, меняя только имена, время и текст):\n- "
            + "\n- ".join(known)) if known else ""
    r = orchestrator.ask("architect", f"Цель владельца: {goal}\nСоставь 3–7 шагов. Каждый шаг — короткая команда голосовому "
                         "помощнику Джарвису на русском (открыть, найти, напомнить, записать дело, создать заметку, проект, "
                         "задачу проекта). Шаг, который может сделать только сам человек, начинай словами «Сам:». Только шаги, "
                         "нужные для этой цели: примеры ниже — образец формулировок, не список дел; лишнего не добавляй. "
                         "Джарвис ещё умеет: «Зайди на сайт <адрес> и узнай …» (читает страницу) и «Напиши навык, который …» "
                         "(черновик проверяется в песочнице)."
                         f"{hint}\nОтвет — только нумерованный список, шаг — одна строка до 15 слов.", b, f"p{uuid.uuid4().hex[:6]}", max_tokens=2000)
    if not r:
        return []
    steps = [re.sub(r"^\s*\d+[.)]\s*", "", ln).strip(" -•*") for ln in r.text.splitlines() if re.match(r"^\s*\d+[.)]", ln)]
    return [s for s in steps if 3 < len(s) < 160][:7]


# ---------- Jarvis 3.0: состояние, пауза, восстановление, фон, наблюдаемость ----------

STATES = {"ready": "READY", "running": "RUNNING", "waiting_approval": "WAITING_FOR_APPROVAL", "waiting_user": "BLOCKED",
          "blocked": "BLOCKED", "paused": "BLOCKED", "review": "FAILED", "done": "COMPLETED", "stopped": "CANCELLED",
          "created": "CREATED", "planning": "PLANNING", "verifying": "VERIFYING"}


def state(wf: dict) -> str:
    return STATES.get(wf.get("status", ""), "CREATED")


def pause(wf: dict) -> None:
    if wf["status"] not in ("done", "stopped"):
        wf["status"] = "paused"
        wf["log"].append(f"{_now()} пауза")
        _put(wf)


def resume(wf: dict) -> None:
    if wf["status"] == "paused":
        wf["status"] = "running"
        wf["log"].append(f"{_now()} продолжен")
        _put(wf)


def recover() -> int:
    """После перезапуска: шаг, прерванный посреди выполнения, снова в очереди (не считается сделанным)."""
    n = 0
    with _LOCK:
        wfs = load()
        for wf in wfs:
            for st in wf["steps"]:
                if st["status"] == "running":
                    st["status"] = "todo"
                    st["result"] = "прерван перезапуском — выполню снова"
                    wf["log"].append(f"{_now()} восстановлен после перезапуска: {st['text']}")
                    if wf["status"] == "running":
                        wf["status"] = "ready"
                    n += 1
        if n:
            save(wfs)
    return n


def run_due(budget: int = MAX_STEPS) -> list[str]:
    """Фон: процессы с auto=True, не на паузе — следующий безопасный шаг. Рискованное ждёт владельца."""
    out = []
    now = _now()
    for wf in sorted(load(), key=lambda w: (w.get("priority", 2), w.get("due") or "9999")):
        if wf.get("auto") and wf["status"] == "done" and wf.get("repeat_h"):
            _repeat(wf)
        if not wf.get("auto") or wf["status"] not in ("ready", "running"):
            continue
        if wf.get("start_at") and wf["start_at"][:16] > now:      # расписание: ещё рано
            continue
        out.append(tick(wf, budget=budget))
    return out


def _repeat(wf: dict) -> None:
    """Повторяющийся процесс: после «готово» — те же шаги заново через repeat_h часов."""
    nxt = core.now() + dt.timedelta(hours=float(wf["repeat_h"]))
    for st in wf["steps"]:
        st.update(status="todo", result="", tries=0)
        st.pop("verify_failed", None)
    wf.update(status="ready", verify="", start_at=nxt.isoformat(timespec="minutes"))
    wf["log"].append(f"{_now()} повтор: следующий запуск {nxt:%d.%m %H:%M}")
    _put(wf)


def observe(wf: dict) -> dict:
    return {"id": wf["id"], "objective": wf.get("goal", ""), "plan": [s["text"] for s in wf["steps"]],
            "state": state(wf), "tools": sorted({s.get("tool") for s in wf["steps"] if s.get("tool")}),
            "log": wf.get("log", [])[-20:], "errors": [f"{s['text']}: {s['result']}" for s in wf["steps"] if s["status"] == "failed"],
            "approvals": wf.get("approvals", []), "verification": wf.get("verify", ""), "deliverables": wf.get("files", []),
            "due": wf.get("due", ""), "priority": wf.get("priority", 2)}


def full_report(wf: dict) -> str:
    o = observe(wf)
    parts = [f"Процесс «{wf['title']}» [{wf['id']}] — {o['state']}.", f"Цель: {o['objective']}.",
             "План: " + "; ".join(f"{i}. {t} — {s['status']}" for i, (t, s) in enumerate(zip(o["plan"], wf["steps"]), 1)) + "."]
    if o["errors"]:
        parts.append("Ошибки: " + "; ".join(o["errors"]) + ".")
    if o["approvals"]:
        parts.append("Ждут одобрения: " + ", ".join(f"№{n}" for n in o["approvals"]) + ".")
    if o["verification"]:
        parts.append(f"Проверка: {o['verification']}.")
    if o["deliverables"]:
        parts.append("Результаты: " + "; ".join(o["deliverables"]) + ".")
    return " ".join(parts)


# ---------- «У меня задача — сам разберись»: цель → план → проверка плана → выполнение → отчёт ----------

WHO_TOOL = {"web": "я, на сайте", "code": "я, черновик навыка"}


def feasibility(steps: list[str]) -> list[tuple[str, str, object]]:
    """[(шаг, кто делает, шаг для процесса)]: 'я' — берёт навык, безвредно; 'я, после «да»' — рискованный;
    'я, на сайте' / 'я, черновик навыка' — нет навыка, но берут исполнители goal_tools; 'вы' — никто не берёт."""
    import goal_tools
    out = []
    for s in steps:
        if re.match(r"^\s*сам\s*:", s, re.I):
            t = re.sub(r"^\s*сам\s*:\s*", "", s, flags=re.I)
            out.append((t, "вы", {"text": t, "manual": True}))
            continue
        explicit = goal_tools.as_step(s)
        if explicit and (explicit["tool"] == "code" or goal_tools._url(s)):
            out.append((s, WHO_TOOL[explicit["tool"]], explicit))   # назван сайт / «напиши навык» — свой исполнитель
            continue
        risk, name = classify(s)
        if name.startswith(META):              # «спланируй процесс…» внутри плана — рекурсия, шаг выбрасывается
            continue
        if risk == "R4":
            continue
        if risk == "manual":
            tool_step = goal_tools.as_step(s)
            out.append((s, WHO_TOOL[tool_step["tool"]], tool_step) if tool_step else (s, "вы", {"text": s, "manual": True}))
            continue
        needs_yes = risk == "R3" or (risk == "R2" and core.ask_needed(s, name))
        out.append((s, "я, после «да»" if needs_yes else "я", s))
    return out


def goal_title(goal: str) -> str:
    words = re.findall(r"[\wё-]+", goal.lower())
    return " ".join(words[:5]) or "задача"


def start_goal(goal: str, steps: list[str]) -> tuple[dict, str]:
    """Создать процесс из проверенного плана и выполнить подряд всё безопасное (до первого «да» или вашего шага)."""
    wf = create(goal_title(goal), steps, goal=goal, kind="goal")
    text = tick(wf, budget=len(steps))
    return next((w for w in load() if w["id"] == wf["id"]), wf), text


# ---------- цели пересматривают себя сами ----------

STALL_H = 24


def _hours_since(ts: str) -> float:
    try:
        return (core.now() - dt.datetime.fromisoformat(ts[:16])).total_seconds() / 3600
    except (TypeError, ValueError):
        return 0.0


def stalled(wf: dict) -> str:
    """Почему цель застряла ('' — не застряла): провал шага или ожидание дольше STALL_H часов."""
    if wf.get("kind") != "goal" or wf.get("status") in ("done", "stopped", "paused") or wf.get("proposal"):
        return ""
    if wf.get("stall_ack") and _hours_since(wf["stall_ack"]) < STALL_H * 3:     # владелец сказал «оставить» — не надоедать
        return ""
    if wf["status"] == "review":
        bad = next((s for s in wf["steps"] if s["status"] == "failed"), None)
        return f"шаг «{bad['text']}» не получился: {bad['result'][:120]}" if bad else "нужен пересмотр"
    last = (wf.get("log") or [""])[-1][:16]
    if wf["status"] in ("waiting_user", "waiting_approval", "blocked") and _hours_since(last) >= STALL_H:
        st = next((s for s in wf["steps"] if s["status"] == "waiting"), None)
        return f"больше суток ждёт: «{st['text']}»" if st else "больше суток без движения"
    return ""


def replan(wf: dict, why: str) -> list:
    """Новый план оставшейся части цели с учётом сделанного и причины застоя. Пусто — ИИ не ответил."""
    done = [s["text"] for s in wf["steps"] if s["status"] in ("done", "skipped")]
    ctx = (f"{wf['goal']}. Уже сделано: {'; '.join(done) or 'ничего'}. Застряло: {why}. "
           "Составь план ТОЛЬКО оставшейся части, обойди то, что не получилось")
    return plan(ctx)


def review_goals(tell=None) -> list[dict]:
    """Фон: застрявшие цели получают предложенный новый план (сохраняется в wf['proposal'], ждёт «Принять»)."""
    out = []
    for wf in load():
        why = stalled(wf)
        if not why:
            continue
        steps = replan(wf, why)
        if not steps:
            continue
        import goal_tools  # noqa: F401 — исполнители «сайт»/«код» для разметки плана
        fz = feasibility(steps)
        if not fz:
            continue
        wf["proposal"] = {"why": why, "steps": [x[2] for x in fz], "labels": [f"{x[0]} ({x[1]})" for x in fz], "at": _now()}
        wf["log"].append(f"{_now()} предложен новый план: {why}")
        _put(wf)
        out.append(wf)
        if tell:
            listed = "; ".join(f"{i}. {t}" for i, t in enumerate(wf["proposal"]["labels"], 1))
            tell(f"🎯 Цель «{wf['title']}» застряла ({why}). Предлагаю новый план: {listed}",
                 [[("Принять", f"goal:accept:{wf['id']}"), ("Оставить как есть", f"goal:keep:{wf['id']}")]])
    return out


def accept_proposal(wf_id: str) -> str:
    wf = next((w for w in load() if w["id"] == wf_id), None)
    if not wf or not wf.get("proposal"):
        return "Нового плана для этой цели уже нет."
    keep = [s for s in wf["steps"] if s["status"] in ("done", "skipped")]
    wf["steps"] = keep + [_step(s) for s in wf["proposal"]["steps"]]
    wf["status"] = "ready"
    wf.pop("proposal")
    wf["log"].append(f"{_now()} принят новый план")
    _put(wf)
    text = tick(wf, budget=len(wf["steps"]))
    return f"Принял новый план. {text}"


def keep_plan(wf_id: str) -> str:
    wf = next((w for w in load() if w["id"] == wf_id), None)
    if not wf:
        return "Цели нет."
    wf.pop("proposal", None)
    wf["log"].append(f"{_now()} владелец оставил прежний план")
    wf["stall_ack"] = _now()
    _put(wf)
    return "Оставил прежний план."
