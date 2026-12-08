"""Gemini-агент: вы говорите «Джарвис, …», думает Gemini, руками остаются навыки Джарвиса.

Обычный путь не меняется: чёткую команду («открой телеграм», «громче») сразу берёт навык, без ИИ и без задержки.
Агент получает то, что навыки сами не узнали: многошаговые просьбы, свободные формулировки, «разберись сам».

    просьба ──► Gemini: какой шаг сделать? ──► jarvis("открой хром")  ──► ответ навыка (получилось / нет)
                   ▲                         ├► look_screen("что на экране?") — скриншот, если не ясно или надо проверить
                   └──── результат шага ─────┤► report_to_claude("…") — нет навыка / что-то сломано → data/Для_Claude.md
                                             └► обычный текст — готово, это и есть ответ голосом
Безопасность: опасное (выключить, удалить, отправить) навык сам спрашивает «да / нет» — агент на этом останавливается
и ждёт вашего ответа. Деньги, пароли, коды, покупки — никогда. Не больше MAX_STEPS шагов на просьбу.
Gemini недоступен (лимит, нет сети) — отвечает прежний мозг (agent.py), как раньше.

Голосом: «Джарвис, сделай сам: …» / «Агент, …» — всегда через агента; «выключи (включи) режим агента».
"""
from __future__ import annotations

import logging
import re
import time
from typing import Optional

import core

log = logging.getLogger("jarvis.gemini_agent")

MAX_STEPS = 6
INSIDE: dict = {"on": False}            # агент сейчас выполняет шаг: мозг не должен снова звать агента
NO_SKILL = "Нет навыка для этой команды."
LAST: dict = {}                         # последний прогон: шаги, модель, время (для окна и тестов)

TOOLS = [
    {"type": "function", "function": {
        "name": "jarvis", "description": "Выполнить одну команду Джарвиса на ноутбуке (по-русски, коротко, как в примерах "
                                         "из списка умений). Возвращает ответ Джарвиса и получилось ли.",
        "parameters": {"type": "object", "properties": {"command": {"type": "string"}}, "required": ["command"]}}},
    {"type": "function", "function": {
        "name": "look_screen", "description": "Сделать скриншот и ответить на вопрос о том, что сейчас на экране. Для "
                                              "проверки результата или когда непонятно, что открыто.",
        "parameters": {"type": "object", "properties": {"question": {"type": "string"}}, "required": ["question"]}}},
    {"type": "function", "function": {
        "name": "report_to_claude", "description": "Передать разработчику (Claude), что у Джарвиса нет нужного навыка или "
                                                   "что-то сломано: что просили, что пробовал, что не так.",
        "parameters": {"type": "object", "properties": {"problem": {"type": "string"}}, "required": ["problem"]}}},
]

SYSTEM = """Ты — мозг голосового ассистента Джарвис на Windows-ноутбуке владельца. Владелец обращается к тебе «Джарвис».
Ты управляешь ноутбуком ТОЛЬКО через инструменты:
- jarvis(command) — одна команда Джарвиса, как в списке умений ниже (одно действие за вызов);
- look_screen(question) — посмотреть на экран;
- report_to_claude(problem) — сообщить разработчику, если нужного умения нет или что-то сломано.
Как работать:
- Пойми, какой результат нужен владельцу, и делай по шагам. После каждого шага смотри на результат.
- Команда не удалась — попробуй один раз другую формулировку или другой путь (look_screen, чтобы понять, что на экране).
  Опять нет — честно скажи, что не получилось, и вызови report_to_claude с описанием.
- Джарвис спросил «да / нет» (подтверждение) — сразу остановись: ответь владельцу этим вопросом.
- Готово — ответь обычным текстом без инструментов: коротко, по-русски, без списков и эмодзи (ответ звучит голосом).
- Просто вопрос или разговор — ответь сам, без инструментов.
- Никогда: деньги, покупки, переводы, пароли, коды, токены, сдача экзаменов, отправка сообщений, о которых не просили.
- Не выдумывай результаты: говори только то, что вернули инструменты.
Сейчас {now}. Активное окно: «{window}».{recent}
Что умеет Джарвис (название — пример команды):
{catalog}"""


def enabled() -> bool:
    import cloud
    return bool(core.setting("gemini_agent", "enabled", True)) and cloud.has("gemini")


_EXPLICIT = re.compile(r"^(?:джарвис[,\s]+)?(?:агент|сделай сам|разберись сам|сделай всё сам|сделай все сам)[,:\s]+(.+)$",
                       re.I | re.S)


def wanted(text: str) -> bool:
    """Звать ли агента вместо прежнего мозга: режим включён, есть ключ Gemini, не идёт игра."""
    return enabled() and not core.CONFIG.get("_game_mode")


def _system(text: str) -> str:
    import interpreter
    recent = interpreter._recent()
    return SYSTEM.format(now=core.now().strftime("%A %d.%m.%Y %H:%M"), window=interpreter._window() or "неизвестно",
                         recent=("\n" + recent) if recent else "", catalog=interpreter.catalog())


def _think(messages: list[dict]) -> tuple[str, list[tuple[str, dict]]]:
    import cloud
    return cloud.chat(messages, tools=TOOLS, max_tokens=500, temperature=0.2, timeout=15, prefer="gemini")


def _failed(reply: str) -> bool:
    import interpreter
    return bool(core.LAST_ACTION.get("failed")) or reply == NO_SKILL or bool(interpreter.FAIL_RX.search(reply or ""))


def run_command(command: str, source: str) -> tuple[str, bool, bool]:
    """Одна команда через обычный маршрут Джарвиса. -> (ответ, не получилось, Джарвис ждёт «да/нет»)."""
    had_pending = bool(core.PENDING)
    core.LAST_ACTION.update(skill="", tools="", failed=False)
    INSIDE["on"] = True
    was = core._rerouting.get("interp")
    core._rerouting["interp"] = True               # шаг уже точная команда: второй раз Gemini её не толкует
    try:
        reply = core.route(command, "ru", source, core.CONFIG) or ""
    except Exception as e:  # noqa: BLE001
        log.exception("agent step failed: %s", command)
        reply = f"Ошибка: {e}"
        core.LAST_ACTION["failed"] = True
    finally:
        INSIDE["on"] = False
        core._rerouting["interp"] = was
    asked = bool(core.PENDING) and not had_pending
    return reply, _failed(reply), asked


def look(question: str) -> str:
    if core.CONFIG.get("_game_mode"):
        return "Идёт игра: на экран не смотрю."
    try:
        import vision
        return vision.look(question) or "Не удалось рассмотреть экран."
    except Exception as e:  # noqa: BLE001
        log.exception("look_screen")
        return f"Не удалось посмотреть на экран: {e.__class__.__name__}"


def run(text: str, source: str = "голос") -> Optional[str]:
    """Просьба целиком. None — Gemini и запасные модели недоступны: пусть отвечает прежний мозг."""
    t0 = time.time()
    m = _EXPLICIT.match(text.strip())
    task = m.group(1).strip() if m else text
    messages = [{"role": "system", "content": _system(task)}, {"role": "user", "content": task}]
    steps: list[dict] = []
    final = ""
    LAST.clear()
    LAST.update(text=task, steps=steps, at=time.time())
    for n in range(MAX_STEPS):
        try:
            content, calls = _think(messages)
        except Exception as e:  # noqa: BLE001 — сеть, лимиты: прежний мозг
            log.info("gemini agent unavailable: %s", e)
            if not steps:
                return None
            final = ""
            break
        calls = [(nm, a) for nm, a in calls if nm in ("jarvis", "look_screen", "report_to_claude")][:3]
        if not calls:
            final = (content or "").strip()
            break
        if n == 1 and source == "голос":
            try:
                core.speak("Секунду, делаю.")
            except Exception:  # noqa: BLE001
                pass
        results, stop = [], False
        for name, args in calls:
            if name == "jarvis":
                cmd = str(args.get("command") or "").strip()
                if not cmd:
                    continue
                reply, failed, asked = run_command(cmd, source)
                steps.append({"tool": "jarvis", "command": cmd, "reply": reply[:300], "ok": not failed, "asked": asked})
                results.append(f"jarvis(«{cmd}») → {'НЕ получилось' if failed else 'ок'}: «{reply[:300]}»")
                if asked:
                    final, stop = reply, True          # «Точно выключить?» — ждём ответа владельца, дальше ни шага
                    break
            elif name == "look_screen":
                q = str(args.get("question") or "Что на экране?")
                seen = look(q)
                steps.append({"tool": "look_screen", "command": q, "reply": seen[:300], "ok": True})
                results.append(f"look_screen(«{q}») → «{seen[:600]}»")
            else:
                problem = str(args.get("problem") or task)
                rec = report(task, steps, problem)
                steps.append({"tool": "report_to_claude", "command": problem[:200], "reply": rec.get("id", ""), "ok": True})
                results.append(f"report_to_claude → записано [{rec.get('id', '')}]")
        if stop:
            break
        messages.append({"role": "assistant", "content": content or "Выполняю шаги."})
        messages.append({"role": "user", "content": "Результаты шагов:\n" + "\n".join(results) +
                         "\nЧто дальше? Если всё сделано — ответь владельцу коротко, без инструментов."})
    else:
        final = final or "Не успел за отведённые шаги."
    tried = [s for s in steps if s["tool"] == "jarvis"]
    if tried and not any(s["ok"] for s in tried) and not any(s["tool"] == "report_to_claude" for s in steps):
        report(task, steps, "Gemini-агент не смог выполнить просьбу: ни один шаг не удался")
    if not final:
        final = " ".join(s["reply"] for s in tried if s["reply"]) or "Готово."
    core.LAST_ACTION.update(skill="gemini.agent", tools=", ".join(s["command"][:40] for s in tried),
                            failed=bool(tried) and not any(s["ok"] for s in tried))
    import cloud
    LAST.update(ms=int((time.time() - t0) * 1000), model=f"{cloud.STATS.get('provider', '')}/{cloud.STATS.get('model', '')}",
                reply=final)
    log.info("Gemini-агент %r: %d шагов, %d мс -> %r", task, len(steps), LAST["ms"], final[:120])
    return final


def report(task: str, steps: list[dict], problem: str) -> dict:
    try:
        import claude_bridge
        return claude_bridge.add("agent", problem, {
            "request": task, "steps": [f"{s['tool']}(«{s['command']}») → {'ок' if s['ok'] else 'НЕ получилось'}: "
                                       f"«{s['reply'][:160]}»" for s in steps], **claude_bridge.context()})
    except Exception:  # noqa: BLE001
        log.exception("report to claude")
        return {}
