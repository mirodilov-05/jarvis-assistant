"""Прерванная задача агента (Jarvis 2.0, этап 3): после сбоя или перезапуска — продолжить без повтора сделанного.

Gemini-агент сохраняет план в data/agent_plan.json после каждого шага (gemini_agent._plan_save). Если Джарвис упал
посреди задачи, план остаётся со статусом «running»:
  «Продолжи задачу»        — агент получает ту же задачу и список уже сделанных действий; их он не повторяет;
  «Что с прерванной задачей» — что просили и что успели;
  «Не продолжай задачу»    — закрыть план без выполнения.
"""
from __future__ import annotations

import core
from core import Ctx, skill


def _describe(plan: dict) -> str:
    done = [s["command"] for s in plan.get("steps") or []
            if s.get("tool") == "jarvis" and s.get("status") in ("success", "partial", "unknown")]
    done += [c for c in plan.get("done_before") or [] if c not in done]
    return (f"Прервалась задача «{plan.get('task', '')[:120]}». "
            + (f"Успел: {', '.join(done[:6])}." if done else "Сделать ничего не успел."))


@skill("agent.resume", title={"ru": "Продолжить задачу, прерванную перезапуском (без повтора сделанного)"},
       patterns={"ru": [r"^(?:джарвис )?(?:продолжи|продолжай|доделай|возобнови) (?:прерванн\w+ |прошл\w+ |мою |ту |свою )?задач\w*$"]},
       examples={"ru": ["Продолжи задачу"]}, priority=6)
def resume(ctx: Ctx) -> str:
    import gemini_agent
    plan = gemini_agent.interrupted()
    if not plan:
        return "Прерванных задач нет."
    if not gemini_agent.enabled():
        return _describe(plan) + " Продолжить не могу: Gemini-агент выключен или нет ключа."
    reply = gemini_agent.run(plan["task"], ctx.source, resume=plan)
    return reply if reply is not None else "Не получилось продолжить: Gemini сейчас недоступен. Скажите позже «продолжи задачу»."


@skill("agent.interrupted", title={"ru": "Что с прерванной задачей"},
       patterns={"ru": [r"^(?:джарвис )?(?:что с|какая) (?:прерванн\w+|прошл\w+) задач\w*\??$",
                        r"^(?:джарвис )?какая задача прервалась\??$"]},
       examples={"ru": ["Что с прерванной задачей"]}, priority=6)
def show(ctx: Ctx) -> str:
    import gemini_agent
    plan = gemini_agent.interrupted()
    return _describe(plan) + " Скажите «продолжи задачу» или «не продолжай задачу»." if plan else "Прерванных задач нет."


@skill("agent.abandon", title={"ru": "Не продолжать прерванную задачу"},
       patterns={"ru": [r"^(?:джарвис )?(?:не продолжай|брось) (?:прерванн\w+ |прошл\w+ |эту )?задач\w*$"]},
       examples={"ru": ["Не продолжай задачу"]}, priority=6)
def abandon(ctx: Ctx) -> str:
    import gemini_agent
    return "Хорошо, прерванную задачу не продолжаю." if gemini_agent.abandon() else "Прерванных задач нет."
