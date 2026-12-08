"""The conveyor: understand -> policy -> run -> verify -> journal -> reply.

handle() returns None when Nova has no confident plan: the old skills and the brain answer then, so moving a command
to Nova can only make it stricter, never make Jarvis go silent.
"""
from __future__ import annotations

import logging
import threading
from dataclasses import dataclass, field
from typing import Callable, Optional

from nova import journal, ports as ports_mod, session as session_mod, understand
from nova import toolset as _toolset
from nova.tools import TOOLS, Outcome, Risk, Verdict

log = logging.getLogger("jarvis.nova")
REGISTERED_BY = _toolset          # importing the toolset registers the tools
_ORDER = [Verdict.FAILED, Verdict.UNCHECKED, Verdict.PENDING, Verdict.VERIFIED]     # worst first


@dataclass
class Reply:
    text: str
    ok: bool
    turn: str
    tools: list[str] = field(default_factory=list)
    verdict: str = ""
    rule: str = ""


class Exec:
    """What a tool sees while it runs."""

    def __init__(self, ports, session, turn: str, on_late: Callable[[str, Outcome], None], background):
        self.ports, self.session, self.turn = ports, session, turn
        self._on_late, self.background = on_late, background

    def late(self, outcome: Outcome) -> None:
        self._on_late(self.turn, outcome)


def _thread(fn) -> None:
    threading.Thread(target=fn, daemon=True, name="nova-verify").start()


def _late_default(turn: str, out: Outcome) -> None:
    """A background check finished: journal it; a failure is said aloud and goes to the defect journal."""
    journal.get().add(turn, "verdict", verdict=out.verdict.value, reason=out.reason, reply=out.reply, late=True)
    try:
        import core
        core.emit({"type": "nova_verdict", "turn": turn, "verdict": out.verdict.value})
    except Exception:  # noqa: BLE001 — окна может не быть
        log.exception("verdict not sent to the window")
    if out.verdict is Verdict.FAILED:
        try:
            import core
            from cognition import action_verifier as av
            from cognition.schemas import DiagnosticFailure
            av.get_journal().add(DiagnosticFailure(action="nova", module="nova", step_id="late_verify",
                                                   root_cause_code=out.reason or "unknown", human_reason=out.reply))
            core.speak(out.reply, "ru")
        except Exception:  # noqa: BLE001 — the verdict is already in the journal
            log.exception("late failure not announced")


ON_LATE: Callable[[str, Outcome], None] = _late_default
BACKGROUND: Callable[[Callable[[], None]], None] = _thread


def plan_for(text: str, lang: str, source: str = "текст"):
    return understand.parse(text, lang, ports_mod.get(), session_mod.get(source))


def handle(text: str, lang: str, source: str = "текст", dry: bool = False,
           claim: Optional[Callable[[understand.Plan], bool]] = None) -> Optional[Reply]:
    sess = session_mod.get(source)
    p = ports_mod.get()
    plan = understand.parse(text, lang, p, sess)
    if plan is None or (claim is not None and not claim(plan)):
        return None
    j = journal.get()
    turn = j.new_turn()
    j.add(turn, "plan", text=text, source=source, rule=plan.rule, dry=dry,
          steps=[{"tool": s.tool, "args": s.args} for s in plan.steps])
    names = [s.tool for s in plan.steps]
    if dry:
        lines = [f"{i}) {TOOLS[s.tool].describe(**s.args)}" for i, s in enumerate(plan.steps, 1)]
        return Reply("Ничего не выполняю. План: " + "; ".join(lines) + ".", True, turn, names, "dry", plan.rule)
    if any(TOOLS[s.tool].risk is Risk.DANGER for s in plan.steps):
        return _confirm(plan, text, lang, source, turn)
    return _execute(plan, p, sess, turn)


def _confirm(plan, text, lang, source, turn) -> Reply:
    """Опасный шаг: карточка «да/нет» через общий механизм core.PENDING (тот же, что у старых навыков)."""
    import core
    what = "; ".join(TOOLS[s.tool].describe(**s.args) for s in plan.steps)

    def go():
        return _execute(plan, ports_mod.get(), session_mod.get(source), turn).text
    q = core.ask_confirm(core.Ctx(text=text, lang=lang, source=source), f"Подтвердите: {what}. Скажите «да» или «нет».", go)
    journal.get().add(turn, "verdict", verdict="asked", reason="needs_yes")
    return Reply(q, True, turn, [s.tool for s in plan.steps], "asked", plan.rule)


def _execute(plan, p, sess, turn) -> Reply:
    j = journal.get()
    x = Exec(p, sess, turn, ON_LATE, BACKGROUND)
    outs: list[Outcome] = []
    n = len(plan.steps)
    for i, step in enumerate(plan.steps, 1):
        t = TOOLS[step.tool]
        errs = t.check_args(step.args)
        if errs:
            out = Outcome(Verdict.FAILED, "Не выполнил: неверные параметры (" + ", ".join(errs) + ").", "bad_args")
        else:
            try:
                state = t.run(x, **step.args)
                out = t.verify(x, state, **step.args)
            except LookupError as e:
                out = Outcome(Verdict.FAILED, f"Не выполнил: {e}.", "not_found")
            except Exception as e:  # noqa: BLE001 — a crash is a failed step with its reason, never «готово»
                log.exception("nova step %s crashed", step.tool)
                out = Outcome(Verdict.FAILED, f"Не выполнил «{t.title.lower()}»: {e}", "crash")
        outs.append(out)
        j.add(turn, "step", n=i, tool=step.tool, args=step.args, verdict=out.verdict.value, reason=out.reason,
              reply=out.reply, evidence=out.evidence)
        if out.verdict is Verdict.FAILED:
            break
    worst = min((o.verdict for o in outs), key=_ORDER.index)
    text = " ".join(o.reply for o in outs)
    if worst is Verdict.FAILED and n > 1:
        done = len(outs) - 1
        rest = n - len(outs)
        text = (f"Шаг {len(outs)} из {n} не выполнен: {outs[-1].reply}"
                + (f" Выполнено до этого: {' '.join(o.reply for o in outs[:-1])}" if done else "")
                + (f" Не запускал: {rest}." if rest else ""))
    j.add(turn, "verdict", verdict=worst.value, reason=outs[-1].reason)
    sess.last_turn = turn
    return Reply(text.strip(), worst is not Verdict.FAILED, turn, [s.tool for s in plan.steps], worst.value, plan.rule)
