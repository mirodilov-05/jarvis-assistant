"""Teach a Task: научить Джарвиса задаче из нескольких шагов и выполнять её с проверкой каждого шага.

«Научись задаче утро: открой телеграм, потом включи музыку, потом какая погода» — сохраняется как цепочка
(видна в окне: Команды → Цепочки). «Утро» — выполняет шаги по очереди.
«Проверь задачу утро» — сухой прогон: какой навык поймает каждый шаг, что спросит «Да?», что запрещено; ничего не делает.

Каждый шаг проверяется: навык упал, в журнал косяков пришёл провал (чат не найден, музыка не заиграла…), ответ
«Не открыл…», пустой ответ, нужен «Да» — цепочка останавливается и говорит, какой шаг, почему, что уже сделано
и что не запускалось. Ложного «готово» нет. Деньги, пароли и экзамены в задачу не записываются.
"""
from __future__ import annotations

import re
import sys
import threading

import core
from core import Ctx, skill

CHAIN = re.compile(r"\s*(?:,\s*)?(?:\s(?:и потом|а потом|потом|затем|и затем|после этого)\s|;\s*|\s*→\s*)\s*", re.I)
FAIL_REPLY = re.compile(r"^(?:не (?:открыл|включил|нашёл|нашел|получилось|удалось|смог|могу|вижу|понял|выполнено)|ошибка|"
                        r"нет связи|этого я не делаю)", re.I)
STOP = threading.Event()
MAX_STEPS = 12
core._LONG_OK.update({"teach.learn", "teach.check"})    # длинная фраза со списком шагов — это команда, а не болтовня


def split_steps(text: str) -> list[str]:
    parts = [p.strip(" ,.") for p in CHAIN.split(" " + (text or "") + " ") if p and p.strip(" ,.")]
    if len(parts) == 1 and text.count(",") >= 1:                 # «открой телеграм, включи музыку, какая погода»
        parts = [p.strip(" .") for p in text.split(",") if p.strip(" .")]
    return parts[:MAX_STEPS]


def _forbidden(text: str) -> bool:
    try:
        from cognition.intent_engine import FORBIDDEN
        return bool(FORBIDDEN.search(text or ""))
    except Exception:  # noqa: BLE001
        return False


def _engine():
    try:
        from cognition import intent_engine as ie
        return ie.get_engine() if ie.engine_enabled() else None
    except Exception:  # noqa: BLE001
        return None


def _pending_ids(eng) -> set:
    try:
        return {a.id for a in eng.queue.pending_approvals()} if eng else set()
    except Exception:  # noqa: BLE001
        return set()


def run_chain(steps: list[str], lang: str = "ru", source: str = "текст", name: str = "") -> str:
    """Шаги по очереди через обычный маршрут. Останов на первом непройденном шаге с причиной."""
    from cognition import action_verifier as av
    from cognition.schemas import DiagnosticFailure, StepStatus, StepTrace
    steps = [s for s in steps if s.strip()][:MAX_STEPS]
    title = f"задача «{name}»" if name else "цепочка"
    title_acc = f"задачу «{name}»" if name else "цепочку"     # «остановил задачу», «не выполняю задачу»
    bad = [s for s in steps if _forbidden(s)]
    if bad:
        return f"Не выполняю {title_acc}: шаг «{bad[0]}» — деньги, пароли или экзамены. Это остаётся за вами."
    STOP.clear()
    journal, eng = av.get_journal(), _engine()
    traces: list = []
    replies: list[str] = []
    for i, step in enumerate(steps, 1):
        if STOP.is_set():
            traces.append(StepTrace(step_id=f"step{i}", module="teach", action_or_tool=step, status=StepStatus.cancelled))
            return f"Остановил {title_acc} перед шагом {i} из {len(steps)}." + _done_part(i, steps)
        seen: list = []
        off = journal.subscribe(seen.append)
        before = _pending_ids(eng)
        try:
            reply = core.route(step, lang, source, core.CONFIG) or ""
        except Exception as e:  # noqa: BLE001
            reply, seen = "", seen + [{"defect": {"human_reason": f"{type(e).__name__}: {e}"[:160]}}]
        finally:
            off()
        why = ""
        defects = [d.get("defect") or {} for d in seen if isinstance(d, dict)]
        if defects and not defects[-1].get("fixed"):
            why = defects[-1].get("human_reason") or "проверка шага не прошла"
        elif core.LAST_ACTION.get("failed"):
            why = reply or "навык упал с ошибкой"
        elif not reply.strip():
            why = "ни навык, ни ИИ не ответили на этот шаг"
        elif FAIL_REPLY.search(reply.strip()):
            why = reply.strip()
        waiting = _pending_ids(eng) - before or bool(core.PENDING.get("action"))
        tr = StepTrace(step_id=f"step{i}", module="teach", action_or_tool=step, actual_result=reply[:160],
                       status=StepStatus.needs_approval if waiting and not why else (StepStatus.failed if why else StepStatus.passed))
        traces.append(tr)
        if waiting and not why:
            rest = len(steps) - i
            return (f"Шаг {i} из {len(steps)} («{step}») ждёт вашего ответа: {reply.strip()}"
                    + (f" Остальные {rest} шаг(а) не запускал — скажите «{name}» ещё раз после ответа." if rest and name else ""))
        if why:
            tr.root_cause_code, tr.human_reason = "step_failed", why
            journal.add(DiagnosticFailure(action=title, module="teach.chain", step_id=f"step{i}", root_cause_code="step_failed",
                                          human_reason=f"шаг {i} «{step}»: {why}"[:300],
                                          fix_hint="Проверьте этот шаг отдельно; поправьте задачу: «научись задаче … заново»",
                                          steps=traces))
            return f"Шаг {i} из {len(steps)} («{step}») не выполнен: {why.rstrip('.')}." + _done_part(i, steps)
        replies.append(reply.strip())
    tail = " ".join(r for r in replies if r)[:600]
    return f"{title[0].upper() + title[1:]} выполнена: {len(steps)} из {len(steps)} шагов. {tail}".strip()


def _done_part(i: int, steps: list[str]) -> str:
    done = f" Выполнено: шаги 1–{i - 1}." if i > 2 else (" Выполнен шаг 1." if i == 2 else "")
    rest = len(steps) - i
    return done + (f" Не запускал: {rest} шаг(а) после него." if rest > 0 else "")


def _aliases():
    return sys.modules.get("jarvis_plugin_aliases")


@skill("teach.learn", title={"ru": "Научить задаче из нескольких шагов (с проверкой каждого)"},
       patterns={"ru": [r"^(?:джарвис )?(?:научись|выучи|запомни) (?:задач[уе]|как делать|делать) (?P<n>.+?)\s*[:—–-]\s*(?P<s>.+)$",
                        r"^(?:джарвис )?(?:научись|выучи) (?:задач[уе] )?(?P<n2>[\w ]{2,30}?),? (?:это|значит) (?P<s2>.+)$"]},
       examples={"ru": ["Научись задаче утро: открой телеграм, потом включи музыку, потом какая погода"]}, priority=4)
def learn(ctx: Ctx) -> str:
    g = ctx.match.groupdict()
    name, body = (g.get("n") or g.get("n2") or "").strip(" «»\""), (g.get("s") or g.get("s2") or "").strip()
    steps = split_steps(body)
    if not name or not steps:
        return "Скажите так: «научись задаче утро: открой телеграм, потом включи музыку»."
    if any(_forbidden(s) for s in steps):
        return "Такую задачу не запишу: в ней деньги, пароли или экзамены — это остаётся за вами."
    al = _aliases()
    if not al:
        return "Не могу сохранить задачу: модуль команд не загружен."
    al.upsert(name, " потом ".join(steps), folder="задачи")
    listed = "; ".join(f"{i}) {s}" for i, s in enumerate(steps, 1))
    return (f"Запомнил задачу «{name}» из {len(steps)} шаг(ов): {listed}. Скажите «{name}» — выполню по шагам и проверю каждый. "
            f"Проверить без выполнения: «проверь задачу {name}».")


@skill("teach.check", title={"ru": "Проверить задачу без выполнения (сухой прогон)"},
       patterns={"ru": [r"^(?:проверь|сухой прогон) (?:задач[иу]|цепочк[иу]) (?P<n>.+)$", r"^покажи шаги (?:задачи )?(?P<n>.+)$"]},
       examples={"ru": ["Проверь задачу утро"]}, priority=5)
def check(ctx: Ctx) -> str:
    al = _aliases()
    a = al.find(ctx.group("n")) if al else None
    if not a or a.get("url"):
        return f"Задачи «{ctx.group('n')}» у меня нет. Научить: «научись задаче {ctx.group('n')}: шаг, потом шаг»."
    steps = split_steps(a["command"])
    eng = _engine()
    out = []
    for i, s in enumerate(steps, 1):
        if _forbidden(s):
            out.append(f"{i}) «{s}» — запрещено")
            continue
        if not eng:
            out.append(f"{i}) «{s}»")
            continue
        try:
            r = eng.dry_run(s)
        except Exception as e:  # noqa: BLE001 — сухой прогон не должен ронять ответ
            r = {"ok": False, "error": type(e).__name__}
        if not r.get("ok"):
            out.append(f"{i}) «{s}» — проверить не удалось ({r.get('error', 'ИИ недоступен')})")
            continue
        tool = (r.get("plan") or {}).get("tool") or "без инструмента"
        verdict = {"run": "выполню сразу", "confirm": "спрошу «Да?»", "deny_forbidden": "запрещено",
                   "deny_readonly": "запрещено в режиме чтения"}.get(r.get("verdict"), r.get("verdict") or "")
        miss = f", не хватает: {', '.join(r['missing'])}" if r.get("missing") else ""
        out.append(f"{i}) «{s}» → {tool}: {verdict}{miss}")
    note = "" if eng else " (движок намерений выключен — показываю шаги без разбора)"
    return f"Задача «{a['phrase']}», ничего не выполняю{note}: " + "; ".join(out) + "."


@skill("teach.stop", title={"ru": "Остановить выполнение задачи"},
       patterns={"ru": [r"^(?:останови|прерви|отмени) (?:задачу|цепочку)$"]}, examples={"ru": ["Останови задачу"]}, priority=6)
def stop(ctx: Ctx) -> str:
    STOP.set()
    return "Остановлю задачу перед следующим шагом."
