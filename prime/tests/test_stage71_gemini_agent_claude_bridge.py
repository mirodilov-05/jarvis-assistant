"""Stage 71: Gemini-агент (думает Gemini, делают навыки) и мост «Джарвис → Claude».

Сеть подменена: ответы Gemini задаются в тесте по шагам. Файлы — во временной папке, не в data/.
"""
import json
import sys
import tempfile
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "prime" / "tests"))

import skill_sweep  # noqa: E402,F401 — песочница ставится при импорте, до загрузки плагинов
import claude_bridge  # noqa: E402
import cloud  # noqa: E402
import core  # noqa: E402
import gemini_agent  # noqa: E402

FAILS: list[str] = []
TMP = Path(tempfile.mkdtemp(prefix="jarvis71_"))
SAID: list[str] = []


def check(name, ok, detail=""):
    print(("OK   " if ok else "FAIL ") + name + (f" — {detail}" if detail and not ok else ""), flush=True)
    if not ok:
        FAILS.append(name)


# --- тестовые навыки: безопасные «руки» ------------------------------------------------------------------------
@core.skill("test71.echo", patterns={"ru": [r"^тестовая команда (\w+)$"]}, priority=1)
def _echo(ctx):
    return f"Сделал {ctx.match.group(1)}."


@core.skill("test71.danger", patterns={"ru": [r"^тестовое опасное$"]}, priority=1)
def _danger(ctx):
    return core.ask_confirm(ctx, "Точно сделать опасное? Скажите да или нет.", lambda: "Опасное сделано.")


@core.skill("test71.boom", patterns={"ru": [r"^тестовый сбой$"]}, priority=1)
def _boom(ctx):
    raise ValueError("сломалось внутри навыка")


def script(*answers):
    """Gemini по шагам: каждый ответ — (текст, [(инструмент, аргументы)]) или исключение."""
    queue = list(answers)
    seen = []

    def think(messages):
        seen.append(messages)
        a = queue.pop(0) if queue else ("Готово.", [])
        if isinstance(a, BaseException):
            raise a
        return a
    return think, seen


def run_agent(text, *answers, source="текст"):
    think, seen = script(*answers)
    core.PENDING.clear()
    core.LAST_ACTION.clear()
    with mock.patch.object(gemini_agent, "_think", think):
        reply = gemini_agent.run(text, source)
    return reply, seen


def bridge_tests():
    # 1) задача голосом → запись + читаемый отчёт, без секретов
    r = core.route("Передай Клоду: почини громкость в игре", "ru", "текст", core.CONFIG) or ""
    rows = claude_bridge.items("new")
    check("«Передай Клоду: …» → навык claude.tell", core.LAST_ACTION.get("skill") == "claude.tell", core.LAST_ACTION)
    check("задача записана в почтовый ящик", rows and rows[-1]["kind"] == "task" and "громкость" in rows[-1]["text"], rows)
    check("ответ подтверждает запись", "Записал для Claude" in r, r)
    md = claude_bridge._files()[1].read_text(encoding="utf-8")
    check("Для_Claude.md содержит задачу и инструкцию для Claude", "почини громкость" in md and "claude_bridge.py done" in md, md[:300])
    rec = claude_bridge.add("task", "мой token=abcdef123456 и пароль: qwerty7890")
    check("токены и пароли в отчёт не попадают", "abcdef123456" not in rec["text"] and "qwerty7890" not in rec["text"], rec["text"])
    # 2) пустая задача → переспрос
    r = core.route("Передай Клоду", "ru", "текст", core.CONFIG) or ""
    check("«Передай Клоду» без задачи → переспрос", r.startswith("Что передать Claude"), r)
    # 3) навык упал → отчёт с трассировкой; повтор той же ошибки → счётчик, а не новая запись
    n0 = len(claude_bridge.items())
    core.route("тестовый сбой", "ru", "текст", core.CONFIG)
    core.route("тестовый сбой", "ru", "текст", core.CONFIG)
    errs = [x for x in claude_bridge.items("new") if x["kind"] == "error"]
    check("падение навыка → запись об ошибке", len(claude_bridge.items()) == n0 + 1 and errs, claude_bridge.items()[-2:])
    check("повтор той же ошибки → счётчик 2", errs and errs[-1].get("count") == 2, errs[-1:] if errs else None)
    check("в записи есть трассировка", errs and "ValueError" in errs[-1]["details"].get("traceback", ""), "")
    # 4) нет программы claude → автозапуск не включается, ответов нет
    with mock.patch.object(claude_bridge, "cli", lambda: None):
        r = core.route("Включи автозапуск Клода", "ru", "текст", core.CONFIG) or ""
        check("без Claude CLI автозапуск не включается", "не установлена" in r and not core.setting("claude_bridge", "auto"), r)
        r = core.route("Что ответил Клод?", "ru", "текст", core.CONFIG) or ""
        check("«Что ответил Клод» без CLI → объяснение", "не установлена" in r, r)
    # 5) фоновый Claude: запуск в режиме «только план», ответ в файл, запись «answered»
    calls = []

    def fake_run(args, **kw):
        calls.append((args, kw))
        return SimpleNamespace(stdout="Причина в plugins/desktop.py: громкость игры не выставляется.", stderr="", returncode=0)
    with mock.patch.object(claude_bridge, "cli", lambda: "C:/fake/claude.exe"), \
            mock.patch.object(claude_bridge.subprocess, "run", fake_run), mock.patch.object(core, "speak", SAID.append):
        core.save_setting("claude_bridge", "auto", True)
        rec = claude_bridge.add("task", "почини громкость")
        started = claude_bridge.maybe_run(rec)
        check("автозапуск: фоновый поток создан", started and skill_sweep.STARTED_THREADS[-1].startswith("claude-"),
              skill_sweep.STARTED_THREADS[-1:])
        claude_bridge._run_cli("C:/fake/claude.exe", rec)          # поток в песочнице не стартует — выполняем сами
        args = calls[-1][0] if calls else []
        check("Claude запущен только на план (файлы не меняет)", "--permission-mode" in args and "plan" in args, args)
        check("ответ сохранён, запись помечена answered",
              (claude_bridge._files()[2] / f"{rec['id']}.md").exists()
              and next(x for x in claude_bridge.items() if x["id"] == rec["id"])["status"] == "answered", "")
        check("Джарвис сказал, что Claude ответил", any("Claude разобрал" in s for s in SAID), SAID)
        r = core.route("Что ответил Клод?", "ru", "текст", core.CONFIG) or ""
        check("«Что ответил Клод» → читает ответ", "desktop.py" in r, r)
        core.save_setting("claude_bridge", "auto", False)
    # 6) Claude закрывает запись
    first = claude_bridge.items("new")[0]["id"]
    check("mark done закрывает запись", claude_bridge.mark([first], "done", "починил") == 1
          and next(x for x in claude_bridge.items() if x["id"] == first)["status"] == "done", "")
    r = core.route("Покажи задачи для Клода", "ru", "текст", core.CONFIG) or ""
    check("«Покажи задачи для Клода» → сводка", core.LAST_ACTION.get("skill") == "claude.show" and "ждут Claude" in r, r)


def agent_tests():
    with mock.patch.object(cloud, "has", lambda p: True):
        # 1) один шаг → навык → короткий ответ
        reply, seen = run_agent("сделай альфу", ("", [("jarvis", {"command": "тестовая команда альфа"})]),
                                ("Сделал альфу.", []))
        st = gemini_agent.LAST.get("steps", [])
        check("агент вызвал навык и ответил", reply == "Сделал альфу." and st and st[0]["ok"] and st[0]["reply"] == "Сделал альфа.",
              (reply, st))
        check("Gemini увидел результат шага", "Сделал альфа" in seen[1][-1]["content"], seen[1][-1]["content"][:200])
        check("в промпте — список умений Джарвиса", "умеет Джарвис" in seen[0][0]["content"], "")
        check("LAST_ACTION = gemini.agent", core.LAST_ACTION.get("skill") == "gemini.agent", core.LAST_ACTION)
        # 2) несколько шагов в одном ответе
        reply, _ = run_agent("сделай обе", ("", [("jarvis", {"command": "тестовая команда раз"}),
                                                 ("jarvis", {"command": "тестовая команда два"})]), ("Оба готовы.", []))
        check("два действия за шаг", [s["reply"] for s in gemini_agent.LAST["steps"]] == ["Сделал раз.", "Сделал два."],
              gemini_agent.LAST["steps"])
        # 3) нет навыка → честное «нет» агенту, не новый круг ИИ; ни один шаг не удался → запись для Claude
        n0 = len(claude_bridge.items())
        with mock.patch("agent.run", side_effect=AssertionError("прежний мозг не должен вызываться внутри шага")):
            reply, seen = run_agent("сделай непонятное", ("", [("jarvis", {"command": "абракадабра штуковина"})]),
                                    ("Не получилось: такого Джарвис не умеет.", []))
        st = gemini_agent.LAST["steps"]
        check("неизвестная команда → NO_SKILL, шаг не удался", st and not st[0]["ok"] and st[0]["reply"] == gemini_agent.NO_SKILL, st)
        new = claude_bridge.items()[n0:]
        check("неудача агента → запись kind=agent с шагами", new and new[-1]["kind"] == "agent" and new[-1]["details"].get("steps"),
              new)
        # 4) опасное: навык спросил «да/нет» → агент остановился и ждёт
        reply, seen = run_agent("сделай опасное", ("", [("jarvis", {"command": "тестовое опасное"}),
                                                        ("jarvis", {"command": "тестовая команда после"})]))
        check("подтверждение → агент остановился с вопросом", reply.startswith("Точно сделать опасное") and len(seen) == 1
              and len(gemini_agent.LAST["steps"]) == 1, (reply, gemini_agent.LAST["steps"]))
        r = core.route("да", "ru", "текст", core.CONFIG)
        check("«да» → опасное выполнено после ответа владельца", r == "Опасное сделано.", r)
        # 5) report_to_claude
        n0 = len(claude_bridge.items())
        run_agent("включи что-то новое", ("", [("report_to_claude", {"problem": "нет навыка включать гирлянду"})]),
                  ("Такого навыка пока нет, передал разработчику.", []))
        new = claude_bridge.items()[n0:]
        check("report_to_claude → запись для Claude", new and "гирлянд" in new[-1]["text"], new)
        # 6) лимит шагов
        reply, _ = run_agent("бесконечно", *[("", [("jarvis", {"command": "тестовая команда ещё"})])] * 10)
        check("не больше MAX_STEPS шагов", len(gemini_agent.LAST["steps"]) == gemini_agent.MAX_STEPS
              and "Не успел" in reply, (len(gemini_agent.LAST["steps"]), reply))
        # 7) Gemini недоступен с первого шага → None (ответит прежний мозг)
        reply, _ = run_agent("что угодно", cloud.CloudError("429"))
        check("Gemini недоступен → None", reply is None, reply)
        with mock.patch.object(gemini_agent, "_think", script(cloud.CloudError("429"))[0]), \
                mock.patch("agent.run", lambda t, s: "ответ прежнего мозга"):
            check("…и _ask_brain отдаёт фразу прежнему мозгу", core._ask_brain("что угодно", "текст") == "ответ прежнего мозга", "")
        # 8) обычный разговор: Gemini отвечает сам, без инструментов
        reply, _ = run_agent("как дела", ("Отлично, сэр.", []))
        check("разговор без инструментов", reply == "Отлично, сэр." and not gemini_agent.LAST["steps"], reply)
        # 9) «Сделай сам: …» голосом → агент
        think, _ = script(("", [("jarvis", {"command": "тестовая команда бета"})]), ("Бета готова.", []))
        with mock.patch.object(gemini_agent, "_think", think):
            r = core.route("Сделай сам: тестовая команда бета", "ru", "текст", core.CONFIG)
        check("«Сделай сам: …» → Gemini-агент", r == "Бета готова." and gemini_agent.LAST["text"] == "тестовая команда бета",
              (r, gemini_agent.LAST.get("text")))
        # 10) брейн-путь: фраза без навыка → агент, если режим включён
        think, _ = script(("Сделано через агента.", []))
        with mock.patch.object(gemini_agent, "_think", think), mock.patch("agent.run", lambda t, s: "прежний"):
            check("_ask_brain → агент (режим включён)", core._ask_brain("какая-то свободная просьба", "текст") == "Сделано через агента.", "")
        # 10б) настоящий маршрут: агент — раньше ядра понимания ([engine] enabled), ядро — запасное
        import cognition.intent_engine as ie
        phrase = "какая-то совсем свободная просьба без навыка"
        think, _ = script(("Агент ответил первым.", []))
        with mock.patch.object(gemini_agent, "_think", think), mock.patch.dict(core.CONFIG, {"engine": {"enabled": True}}), \
                mock.patch.object(ie, "handle_for_core", side_effect=AssertionError("ядро не должно идти раньше агента")), \
                mock.patch.object(core, "feature", lambda n: True):
            r = core.route(phrase, "ru", "текст", core.CONFIG)
        check("route: Gemini-агент раньше ядра понимания", r == "Агент ответил первым.", r)
        with mock.patch.object(gemini_agent, "_think", script(cloud.CloudError("429"))[0]), \
                mock.patch.dict(core.CONFIG, {"engine": {"enabled": True}}), \
                mock.patch.object(ie, "handle_for_core", lambda t, l, s: "ответило ядро"), \
                mock.patch.object(core, "feature", lambda n: True):
            r = core.route(phrase, "ru", "текст", core.CONFIG)
        check("route: Gemini недоступен → отвечает ядро понимания", r == "ответило ядро", r)
        r = core.route("Выключи режим агента", "ru", "текст", core.CONFIG)
        check("«Выключи режим агента» → выключен", not gemini_agent.wanted("x") and "выключен" in r, r)
        with mock.patch("agent.run", lambda t, s: "прежний"):
            check("режим выключен → прежний мозг", core._ask_brain("какая-то свободная просьба", "текст") == "прежний", "")
        core.route("Включи режим агента", "ru", "текст", core.CONFIG)
        check("«Включи режим агента» → включён", gemini_agent.wanted("x"), "")
        with mock.patch.dict(core.CONFIG, {"_game_mode": True}):
            check("во время игры агент не зовётся", not gemini_agent.wanted("x"), "")
    # 11) Gemini первым в списке моделей только для агента
    with mock.patch.object(cloud, "has", lambda p: p in ("groq", "gemini")):
        check("prefer=gemini → Gemini первый", cloud._providers(False, "gemini")[0][0] == "gemini", cloud._providers(False, "gemini")[:2])
        check("без prefer порядок прежний (Groq первый)", cloud._providers(False)[0][0] == "groq", cloud._providers(False)[:2])


def main():
    files = (TMP / "inbox.jsonl", TMP / "Для_Claude.md", TMP / "answers")
    with mock.patch.object(claude_bridge, "_files", lambda: files), \
            mock.patch.object(core, "HISTORY_FILE", TMP / "history.jsonl"), \
            mock.patch.object(core, "SETTINGS_FILE", TMP / "settings.json"), \
            mock.patch.object(core, "DATA", TMP), \
            mock.patch.object(core, "emit", lambda e: None), mock.patch("os.startfile", lambda *a, **k: None):
        bridge_tests()
        agent_tests()
    print(f"\nstage 71: {'OK' if not FAILS else 'FAIL ' + str(len(FAILS))}")
    sys.exit(1 if FAILS else 0)


if __name__ == "__main__":
    main()
