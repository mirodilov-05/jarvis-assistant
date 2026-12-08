"""Голосом: мост к Claude и режим Gemini-агента.

«Передай Клоду: почини громкость в игре» — задача в data/Для_Claude.md (с тем, что было вокруг: окно, команды, лог).
«Запиши эту ошибку для Клода» — последняя несделанная команда туда же.
«Покажи задачи для Клода» / «Что ответил Клод» / «Включи (выключи) автозапуск Клода».
«Агент, …» / «Сделай сам: …» — просьба через Gemini-агента. «Выключи (включи) режим агента».
"""
from __future__ import annotations

import os

import claude_bridge
import core
import gemini_agent
from core import Ctx, skill

CLAUDE = r"(?:кл[ао]у?д\w*|claude\w*|клод\w*)"
# после команды — свободный текст любой длины: длинная фраза не должна уходить мимо («передай …» — не сообщение маме)
core._LONG_OK.update({"claude.tell", "claude.report_error", "agent.do"})


@skill("claude.tell", title={"ru": "Передать задачу разработчику (Claude): что сломалось и что вы хотите"},
       patterns={"ru": [rf"^(?:джарвис )?(?:передай|скажи|напиши|сообщи|отправь|запиши)(?: это| задачу)?(?: для)? {CLAUDE}\b[\s:,.—-]*(.*)$",
                        rf"^(?:джарвис )?(?:задача|задачу|просьба) (?:для )?{CLAUDE}\b[\s:,.—-]*(.*)$"]},
       examples={"ru": ["Передай Клоду: почини громкость в игре"]}, priority=5)
def tell(ctx: Ctx) -> str:
    task = (ctx.match.group(1) or "").strip() if ctx.match and ctx.match.lastindex else ""
    if not task or task in ("что", "это"):
        return "Что передать Claude? Скажите: передай Клоду и саму задачу."
    if task.startswith(("эту ошибку", "ошибку", "об ошибке", "про ошибку")):
        return report_error(ctx)
    rec = claude_bridge.tell(task, source=ctx.source)
    tail = " Фоновый Claude уже разбирается." if claude_bridge.RUNNING.get(rec["id"]) else \
        " Откройте Claude — он прочитает файл «Для Claude»."
    return f"Записал для Claude: {task}.{tail}"


@skill("claude.report_error", title={"ru": "Записать последнюю ошибку для Claude"},
       patterns={"ru": [rf"^(?:джарвис )?(?:запиши|отправь|передай|сообщи)(?: эту| это| последнюю)? (?:ошибк\w*|баг\w*)(?: для)? {CLAUDE}",
                        rf"^(?:джарвис )?(?:это ошибка|ты ошибся|не сработало)[, ]+(?:передай|скажи|сообщи) {CLAUDE}"]},
       examples={"ru": ["Запиши эту ошибку для Клода"]}, priority=4)
def report_error(ctx: Ctx) -> str:
    hist = [h for h in core.read_history(12) if not claude_bridge_phrase(h.get("user", ""))]
    last = hist[-1] if hist else {}
    what = last.get("user") or "последняя команда"
    rec = claude_bridge.add("task", f"Не сработало: «{what}». Ответ Джарвиса: «{(last.get('reply') or '')[:200]}»",
                            {**claude_bridge.context(), "log": claude_bridge._log_errors(15)}, source=ctx.source)
    claude_bridge.maybe_run(rec)
    return f"Записал для Claude, что не сработало: «{what[:80]}»."


def claude_bridge_phrase(text: str) -> bool:
    import re
    return bool(re.search(CLAUDE, (text or "").lower()))


@skill("claude.show", title={"ru": "Задачи и ошибки, которые ждут Claude"},
       patterns={"ru": [rf"^(?:джарвис )?(?:покажи|открой|прочитай|какие)(?: мне)? (?:задачи|отч[её]т|ошибки|список)(?: для)? {CLAUDE}",
                        rf"^(?:джарвис )?что (?:ждёт|ждет|лежит|есть) (?:для|у) {CLAUDE}"]},
       examples={"ru": ["Покажи задачи для Клода"]}, priority=5)
def show(ctx: Ctx) -> str:
    path = claude_bridge.write_report()
    if "покажи" in ctx.norm or "открой" in ctx.norm:
        try:
            os.startfile(path)
        except OSError:
            pass
    rows = claude_bridge.items("new")
    if not rows:
        return "Для Claude ничего не ждёт."
    last = "; ".join(r.get("text", "")[:70] for r in rows[-2:][::-1])
    return f"Сейчас {claude_bridge.summary()}. Последние: {last}."


@skill("claude.answer", title={"ru": "Что ответил фоновый Claude"},
       patterns={"ru": [rf"^(?:джарвис )?что (?:ответил|сказал|написал|предложил) {CLAUDE}",
                        rf"^(?:джарвис )?(?:ответ|ответы) {CLAUDE}"]},
       examples={"ru": ["Что ответил Клод?"]}, priority=5)
def answer(ctx: Ctx) -> str:
    got = claude_bridge.last_answer()
    if not got:
        if not claude_bridge.cli():
            return ("Фоновых ответов нет: программа Claude Code на ноутбуке не установлена. Задачи ждут в файле "
                    "«Для Claude» — откройте Claude, и он их прочитает.")
        return "Claude пока ничего не ответил."
    rid, text = got
    body = " ".join(ln.strip() for ln in text.splitlines()[3:] if ln.strip() and not ln.startswith("#"))
    try:
        os.startfile(str(claude_bridge._files()[2] / f"{rid}.md"))
    except OSError:
        pass
    return f"Claude ответил: {body[:400]}" + ("… Весь ответ открыл в файле." if len(body) > 400 else "")


@skill("claude.auto", title={"ru": "Автозапуск Claude в фоне: включить или выключить"},
       patterns={"ru": [rf"^(?:джарвис )?(включи|выключи|отключи) (?:фоновый|автоматический) {CLAUDE}",
                        rf"^(?:джарвис )?(включи|выключи|отключи) автозапуск {CLAUDE}"]},
       examples={"ru": ["Включи автозапуск Клода"]}, priority=5)
def auto(ctx: Ctx) -> str:
    on = ctx.match.group(1) == "включи"
    if on and not claude_bridge.cli():
        return ("Не могу: программа Claude Code (claude) на ноутбуке не установлена. Задачи и так ждут в файле "
                "«Для Claude». Установить: npm install -g @anthropic-ai/claude-code, потом войти командой claude.")
    core.save_setting("claude_bridge", "auto", on)
    return ("Включил: новые задачи Claude будет разбирать сам в фоне, только предлагая исправления. Это тратит ваш лимит Claude."
            if on else "Выключил автозапуск Claude. Задачи будут ждать в файле.")


@skill("agent.do", title={"ru": "Gemini-агент: сделать просьбу самому, по шагам"},
       patterns={"ru": [r"^(?:джарвис )?(?:агент|сделай сам|разберись сам|сделай вс[её] сам)[\s:,.—-]+(.+)$"]},
       examples={"ru": ["Сделай сам: открой хром и найди погоду в Ташкенте"]}, priority=5)
def agent_do(ctx: Ctx) -> str:
    if gemini_agent.INSIDE["on"]:
        return None                                     # агент внутри агента — нет
    import cloud
    if not cloud.has("gemini") and not cloud.has("groq"):
        return "Агенту нужен ключ Gemini или Groq: добавьте его в настройках, раздел «Облако»."
    reply = gemini_agent.run(ctx.text, ctx.source)
    return reply if reply is not None else "Gemini сейчас недоступен, попробуйте чуть позже."


@skill("agent.toggle", title={"ru": "Режим Gemini-агента: включить или выключить"},
       patterns={"ru": [r"^(?:джарвис )?(включи|выключи|отключи) (?:режим )?(?:агента|gemini агента|джемини агента|агент)$"]},
       examples={"ru": ["Выключи режим агента"]}, priority=5)
def agent_toggle(ctx: Ctx) -> str:
    on = ctx.match.group(1) == "включи"
    core.save_setting("gemini_agent", "enabled", on)
    if on:
        import cloud
        if not cloud.has("gemini"):
            return "Режим агента включён, но ключа Gemini нет: пока буду думать прежним мозгом. Добавьте ключ в «Облако»."
        return "Режим агента включён: сложные просьбы обдумывает Gemini, делают навыки."
    return "Режим агента выключен: отвечает прежний мозг."
