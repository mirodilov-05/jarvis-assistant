"""Stage 74 (Jarvis 2.0, этапы 2 и 5): реестр инструментов и честные статусы по паспорту навыка.

Паспорт каждого навыка: риск R0–R4, способ проверки, параметры, спрашивает ли сам «да». Агент: действие наружу (R3)
без собственного подтверждения не выполняется до «да» владельца; справочный ответ (R0) — success; модели уходит
короткий список подходящих умений. Сеть подменена, журнал временный.
"""
import sys
import tempfile
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "prime" / "tests"))

import skill_sweep  # noqa: E402,F401 — песочница ставится при импорте
import core  # noqa: E402
import execution  # noqa: E402
import gemini_agent  # noqa: E402
import tool_registry as tr  # noqa: E402
from nova import journal  # noqa: E402

FAILS: list[str] = []
journal.use(journal.Journal(Path(tempfile.mkdtemp(prefix="jarvis74_")) / "events.db"))
SENT: list[str] = []


def check(name, ok, detail=""):
    print(("OK   " if ok else "FAIL ") + name + (f" — {detail}" if detail and not ok else ""), flush=True)
    if not ok:
        FAILS.append(name)


@core.skill("test74.send", patterns={"ru": [r"^тест74 отправь (?P<who>\w+)$"]}, priority=1)
def _send(ctx):
    SENT.append(ctx.group("who"))
    return f"Отправил {ctx.group('who')}."


@core.skill("test74.send_safe", patterns={"ru": [r"^тест74 перешли (\w+)$"]}, priority=1)
def _send_safe(ctx):
    return core.ask_confirm(ctx, "Точно переслать? Да или нет.", lambda: "Переслал.")


def registry_tests():
    names = {s.name for s in core.SKILLS}
    lists = {"READ": tr.READ, "LOCAL_CHANGE": tr.LOCAL_CHANGE, "EXTERNAL": tr.EXTERNAL, "NOVA": tr.NOVA}
    for label, group in lists.items():
        missing = sorted(group - names)
        check(f"{label}: все имена — настоящие навыки", not missing, missing)
    check("NOVA совпадает с core.NOVA_REPLACES (кроме llm.chat)", tr.NOVA == core.NOVA_REPLACES - {"llm.chat"},
          tr.NOVA ^ (core.NOVA_REPLACES - {"llm.chat"}))
    check("списки не пересекаются", not (tr.READ & tr.LOCAL_CHANGE or tr.READ & tr.EXTERNAL or tr.LOCAL_CHANGE & tr.EXTERNAL))
    st = tr.stats()
    check("паспорт у каждого навыка", st["total"] == len(names), st)
    m = tr.get("messaging.send")
    check("messaging.send: R3, сам спрашивает «да»", m.risk == "R3" and m.confirms, m.to_dict())
    check("basics.time: R0, проверка — ответ", tr.get("basics.time").risk == "R0" and tr.get("basics.time").verify == "answer")
    check("system.shutdown: R2, не обратимо", tr.get("system.shutdown").risk == "R2" and not tr.get("system.shutdown").reversible)
    check("apps.open: проверяет Nova", tr.get("apps.open").verify == "nova")
    check("незнакомый навык → R1 (не чтение и не наружу)", tr.risk_of("новый.плагин") == "R1")
    check("параметры из именованных групп", tr.get("test74.send").params == ["who"], tr.get("test74.send").params)
    r, who = tr.risk_for("отправь")
    check("«отправь» (условный app.submit) считается отправкой R3", r == "R3" and who.name == "app.submit", (r, who and who.name))
    check("«удали заметку» → R2", tr.risk_for("удали заметку")[0] == "R2")
    check("match «который час» → basics.time", tr.match("который час").name == "basics.time")
    found = [x.name for x in tr.search("поставь таймер на 10 минут", 10)]
    check("поиск: таймер среди первых", any(n in found[:4] for n in ("more.timer", "reminders.timer")), found)
    found = [x.name for x in tr.search("включи ютуб на телевизоре", 10)]
    check("поиск: телевизор находится", "prime.tv" in found or "tv.media" in found, found)


def agent_tests():
    # 1) справочный навык → success, с риском в доказательстве
    core.PENDING.clear()
    res = gemini_agent.execute("который час", "текст")
    check("«который час» → success (ответ и есть результат)", res.status == "success" and res.evidence.get("check") == "answer",
          res)
    check("в доказательстве — уровень риска", res.evidence.get("risk") == "R0", res.evidence)

    # 2) R3 без своего «да»: агент не отправляет, спрашивает владельца
    SENT.clear()
    with mock.patch.object(tr, "EXTERNAL", tr.EXTERNAL | {"test74.send", "test74.send_safe"}):
        tr._CACHE["ids"] = ()
        core.PENDING.clear()
        res = gemini_agent.execute("тест74 отправь маме", "текст")
        check("R3 без подтверждения → needs_user, ничего не отправлено",
              res.status == "needs_user" and res.error_code == "needs_confirmation" and not SENT, (res, SENT))
        check("вопрос владельцу называет команду", "тест74 отправь маме" in res.summary and "да или нет" in res.summary, res.summary)
        r = core.route("да", "ru", "текст", core.CONFIG)
        check("«да» владельца выполняет ровно эту команду", SENT == ["маме"] and r == "Отправил маме.", (SENT, r))
        # «нет» — не выполняется
        SENT.clear()
        gemini_agent.execute("тест74 отправь папе", "текст")
        core.route("нет", "ru", "текст", core.CONFIG)
        check("«нет» владельца — не отправлено", not SENT and not core.PENDING, SENT)
        # навык с собственным «да» — агент не спрашивает второй раз
        core.PENDING.clear()
        res = gemini_agent.execute("тест74 перешли брату", "текст")
        check("R3 со своим «да» — вопрос задаёт сам навык (без двойного)", res.status == "needs_user" and
              res.summary == "Точно переслать? Да или нет.", res)
        core.PENDING.clear()
    tr._CACHE["ids"] = ()

    # 3) агент целиком: R3-шаг останавливает задачу на вопросе
    SENT.clear()
    queue = [("", [("jarvis", {"command": "тест74 отправь коллеге"}), ("jarvis", {"command": "который час"})])]
    with mock.patch.object(tr, "EXTERNAL", tr.EXTERNAL | {"test74.send"}), \
            mock.patch.object(gemini_agent, "_think", lambda m: queue.pop(0) if queue else ("Готово.", [])), \
            mock.patch.object(core, "speak", lambda *a, **k: None), \
            mock.patch.object(gemini_agent, "report", lambda *a, **k: {"id": "t"}):
        tr._CACHE["ids"] = ()
        core.PENDING.clear()
        reply = gemini_agent.run("отправь коллеге отчёт и скажи время", "текст")
    steps = gemini_agent.LAST.get("steps", [])
    check("агент: R3-шаг → вопрос владельцу, дальше ни шага", len(steps) == 1 and "да или нет" in reply and not SENT, (reply, steps))
    core.PENDING.clear()
    tr._CACHE["ids"] = ()

    # 4) короткий список умений для модели
    cat = gemini_agent.catalog_for("включи музыку и сделай погромче")
    check("модели — короткий список, не все ~400", 5 <= cat.count("\n- ") + 1 <= 41 and "подходящие умения" in cat, cat[:200])
    with mock.patch.object(core, "setting", lambda *a, **k: 0):
        full = gemini_agent.catalog_for("включи музыку")
    check("catalog_top = 0 → весь список, как раньше", full.count("\n") > 200, full.count("\n"))

    # 5) execution: answer без признаков провала → success, с провалом → failed
    check("answer + «Не получилось» → failed", execution.from_step("Не получилось узнать погоду.", {}, False, "", "answer").status == "failed")
    check("answer + пустой ответ → не success", execution.from_step("", {}, False, "", "answer").status != "success")


registry_tests()
agent_tests()
journal.use(None)
print("stage 74:", "OK" if not FAILS else f"FAIL {FAILS}")
sys.exit(1 if FAILS else 0)
