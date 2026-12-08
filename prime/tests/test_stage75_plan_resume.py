"""Stage 75 (Jarvis 2.0, этап 3, сценарий приёмки 10): план агента переживает аварийный перезапуск.

Агент сохраняет план после каждого шага. Сбой посреди задачи → план «running» → «Продолжи задачу» доделывает её,
а уже выполненное действие второй раз не запускается. Файл плана и журнал — во временной папке, сеть подменена.
"""
import json
import sys
import tempfile
import time
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "prime" / "tests"))

import skill_sweep  # noqa: E402,F401 — песочница ставится при импорте
import core  # noqa: E402
import gemini_agent  # noqa: E402
from nova import journal  # noqa: E402

FAILS: list[str] = []
TMP = Path(tempfile.mkdtemp(prefix="jarvis75_"))
journal.use(journal.Journal(TMP / "events.db"))
gemini_agent.PLAN_FILE = TMP / "agent_plan.json"
CALLS: list[str] = []


class Crash(BaseException):
    """Как падение процесса: не Exception, агент его не ловит."""


def check(name, ok, detail=""):
    print(("OK   " if ok else "FAIL ") + name + (f" — {detail}" if detail and not ok else ""), flush=True)
    if not ok:
        FAILS.append(name)


@core.skill("test75.act", patterns={"ru": [r"^тест75 сделай (\w+)$"]}, priority=1)
def _act(ctx):
    CALLS.append(ctx.match.group(1))
    return f"Сделал {ctx.match.group(1)}."


def scripted(*answers):
    queue = list(answers)
    seen = []

    def think(messages):
        seen.append([dict(m) for m in messages])
        a = queue.pop(0) if queue else ("Готово.", [])
        if isinstance(a, BaseException):
            raise a
        return a
    return think, seen


def agent(think, fn):
    with mock.patch.object(gemini_agent, "_think", think), mock.patch.object(core, "speak", lambda *a, **k: None), \
            mock.patch.object(gemini_agent, "report", lambda *a, **k: {"id": "t"}), \
            mock.patch.object(gemini_agent, "enabled", lambda: True):
        return fn()


def tests():
    # 1) нормальная задача: план сохраняется и закрывается «done»
    think, _ = scripted(("", [("jarvis", {"command": "тест75 сделай ноль"})]), ("Сделал.", []))
    agent(think, lambda: gemini_agent.run("сделай ноль", "текст"))
    plan = json.loads(gemini_agent.PLAN_FILE.read_text(encoding="utf-8"))
    check("план записан на диск и закрыт как done", plan["status"] == "done" and plan["steps"][0]["command"] == "тест75 сделай ноль",
          plan.get("status"))
    check("закрытый план не предлагается продолжать", gemini_agent.interrupted() is None)

    # 2) сбой посреди задачи: первый шаг сделан, второй не начат
    CALLS.clear()
    think, _ = scripted(("", [("jarvis", {"command": "тест75 сделай раз"})]), Crash("питание пропало"))
    try:
        agent(think, lambda: gemini_agent.run("сделай раз и два", "текст"))
        check("сбой долетел наружу", False)
    except Crash:
        pass
    gemini_agent.LAST.clear()                          # новый процесс: в памяти ничего нет
    plan = gemini_agent.interrupted()
    check("после сбоя план «running» и виден как прерванный", plan and plan["task"] == "сделай раз и два", plan)
    check("в плане есть выполненный шаг", plan and plan["steps"][0]["command"] == "тест75 сделай раз", plan)
    r = core.route("Что с прерванной задачей", "ru", "текст", core.CONFIG) or ""
    check("«Что с прерванной задачей» → что успел", "сделай раз и два" in r and "тест75 сделай раз" in r, r)

    # 3) «Продолжи задачу»: модель снова просит шаг раз — он не повторяется; шаг два выполняется
    think, seen = scripted(("", [("jarvis", {"command": "тест75 сделай раз"}), ("jarvis", {"command": "тест75 сделай два"})]),
                           ("Доделал: два.", []))
    r = agent(think, lambda: core.route("Продолжи задачу", "ru", "текст", core.CONFIG))
    check("«Продолжи задачу» → навык agent.resume", core.LAST_ACTION.get("skill") in ("agent.resume", "gemini.agent"), core.LAST_ACTION)
    check("выполненное до сбоя действие не повторено", CALLS == ["раз", "два"], CALLS)
    first_user = seen[0][1]["content"] if seen else ""
    check("модель знает, что уже сделано", "НЕ повторяй" in first_user and "тест75 сделай раз" in first_user, first_user[:200])
    steps = gemini_agent.LAST.get("steps", [])
    check("повторный шаг помечен «уже сделано»", steps and steps[0]["status"] == "success" and steps[0]["evidence"].get("resumed"),
          steps[:1])
    check("ответ владельцу — от модели", r == "Доделал: два.", r)
    plan = json.loads(gemini_agent.PLAN_FILE.read_text(encoding="utf-8"))
    check("продолженный план закрыт и помнит, откуда продолжен", plan["status"] == "done" and plan["resumed_from"], plan.get("status"))
    r = core.route("Продолжи задачу", "ru", "текст", core.CONFIG) or ""
    check("второй раз продолжать нечего", r == "Прерванных задач нет.", r)

    # 4) старый план не предлагается; «не продолжай» закрывает
    gemini_agent._plan_save({"turn": "x", "task": "старое", "status": "running", "started": time.time() - 7 * 3600, "steps": []})
    check("план старше 6 часов не предлагается", gemini_agent.interrupted() is None)
    gemini_agent._plan_save({"turn": "y", "task": "свежее", "status": "running", "started": time.time(), "steps": []})
    r = core.route("Не продолжай задачу", "ru", "текст", core.CONFIG) or ""
    check("«Не продолжай задачу» закрывает план", r.startswith("Хорошо") and gemini_agent.interrupted() is None, r)

    # 5) испорченный файл плана не ломает Джарвиса
    gemini_agent.PLAN_FILE.write_text("{не json", encoding="utf-8")
    check("испорченный план → прерванных нет, без исключения", gemini_agent.interrupted() is None)

    # 6) «отмени задачу» по-прежнему у teach.stop (не перехвачено)
    core.route("отмени задачу", "ru", "текст", core.CONFIG)
    check("«отмени задачу» → teach.stop", core.LAST_ACTION.get("skill") == "teach.stop", core.LAST_ACTION)


tests()
journal.use(None)
print("stage 75:", "OK" if not FAILS else f"FAIL {FAILS}")
sys.exit(1 if FAILS else 0)
