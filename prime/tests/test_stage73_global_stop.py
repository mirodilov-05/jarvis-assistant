"""Stage 73: глобальный «Стоп» — одно слово останавливает Gemini-агента, очередь задач ядра понимания и цепочку.

«Стоп» перехватывает assistant.py (речь, презентация), поэтому плагин plugins/stop_all.py слушает событие
«сообщение владельца». Тест шлёт это событие так же, как голосовой и текстовый каналы. Сеть подменена.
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
import gemini_agent  # noqa: E402
from cognition import intent_engine  # noqa: E402
from nova import journal  # noqa: E402

FAILS: list[str] = []
journal.use(journal.Journal(Path(tempfile.mkdtemp(prefix="jarvis73_")) / "events.db"))
stop_all = sys.modules["jarvis_plugin_stop_all"]
teach = sys.modules["jarvis_plugin_teach"]


def check(name, ok, detail=""):
    print(("OK   " if ok else "FAIL ") + name + (f" — {detail}" if detail and not ok else ""), flush=True)
    if not ok:
        FAILS.append(name)


def emit(event):
    """Как настоящий core.emit (в песочнице он заглушён): событие всем подписчикам."""
    for fn in list(core._listeners):
        fn(event)


def user_says(text, lang="ru"):
    emit({"type": "message", "role": "user", "text": text, "lang": lang, "source": "голос"})


class FakeEngine:
    def __init__(self):
        self.calls = 0

    def stop(self, task_id=None):
        self.calls += 1
        return 2


@core.skill("test73.step", patterns={"ru": [r"^тест73 шаг (\w+)$"]}, priority=1)
def _step(ctx):
    if ctx.match.group(1) == "один":
        user_says("Стоп")                     # владелец сказал «стоп», пока шёл первый шаг
    return f"Сделал {ctx.match.group(1)}."


def tests():
    # 1) распознавание стоп-слов, без ложных срабатываний
    for t in ("стоп", "Стоп.", "хватит", "Джарвис, стоп", "отмена", "toxta"):
        check(f"«{t}» — стоп-слово", stop_all.is_stop(t), t)
    for t in ("стоп музыка", "хватит музыки", "останови запись действий", "стоп-кран это что"):
        check(f"«{t}» — не глобальный стоп", not stop_all.is_stop(t), t)

    # 2) подписчик один, даже после повторной загрузки плагинов
    n = sum(1 for f in core._listeners if getattr(f, "__name__", "") == "_on_event"
            and getattr(f, "__module__", "") == "jarvis_plugin_stop_all")
    core.load_plugins()
    n2 = sum(1 for f in core._listeners if getattr(f, "__name__", "") == "_on_event"
             and getattr(f, "__module__", "") == "jarvis_plugin_stop_all")
    check("подписчик «стоп» ровно один и после перезагрузки плагинов", n == 1 and n2 == 1, (n, n2))
    globals()["stop_all"] = sys.modules["jarvis_plugin_stop_all"]
    globals()["teach"] = sys.modules["jarvis_plugin_teach"]
    core.skill("test73.step", patterns={"ru": [r"^тест73 шаг (\w+)$"]}, priority=1)(_step)   # перезагрузка стёрла тестовый навык

    # 3) «стоп» голосом → агент, очередь, цепочка
    eng = FakeEngine()
    gemini_agent.STOP.clear()
    teach.STOP.clear()
    with mock.patch.object(intent_engine, "_ENGINE", eng):
        user_says("стоп")
    check("агент получил стоп", gemini_agent.STOP.is_set())
    check("очередь задач ядра понимания отменена", eng.calls == 1, eng.calls)
    check("цепочка получила стоп", teach.STOP.is_set())
    gemini_agent.STOP.clear()
    teach.STOP.clear()

    # 4) реплика Джарвиса и обычные фразы стоп не вызывают
    with mock.patch.object(intent_engine, "_ENGINE", eng):
        emit({"type": "message", "role": "assistant", "text": "Стоп", "lang": "ru"})
        user_says("включи музыку")
    check("реплика Джарвиса и обычная команда — без стопа", not gemini_agent.STOP.is_set() and eng.calls == 1, eng.calls)

    # 5) настоящий запуск агента: «стоп» во время первого шага → второй не выполняется
    queue = [("", [("jarvis", {"command": "тест73 шаг один"})]), ("", [("jarvis", {"command": "тест73 шаг два"})])]
    with mock.patch.object(gemini_agent, "_think", lambda m: queue.pop(0) if queue else ("Готово.", [])), \
            mock.patch.object(core, "speak", lambda *a, **k: None), \
            mock.patch.object(gemini_agent, "report", lambda *a, **k: {"id": "t"}), \
            mock.patch.object(intent_engine, "_ENGINE", None):
        core.PENDING.clear()
        reply = gemini_agent.run("сделай два шага", "голос")
    cmds = [s["command"] for s in gemini_agent.LAST.get("steps", [])]
    check("агент остановился после голосового «стоп»", cmds == ["тест73 шаг один"] and reply.startswith("Остановился"), (cmds, reply))
    gemini_agent.STOP.clear()

    # 6) навык «Останови все задачи» с отчётом
    with mock.patch.object(intent_engine, "_ENGINE", FakeEngine()):
        r = core.route("Останови все задачи", "ru", "текст", core.CONFIG) or ""
    check("«Останови все задачи» → навык system.stop_all", core.LAST_ACTION.get("skill") == "system.stop_all", core.LAST_ACTION)
    check("отчёт называет остановленную очередь", "очереди (2)" in r, r)
    with mock.patch.object(intent_engine, "_ENGINE", None):
        r = core.route("Останови все задачи", "ru", "текст", core.CONFIG) or ""
    check("ничего не шло → честно говорит", r.startswith("Сейчас ничего не выполнялось"), r)

    # 7) сбой одной части не мешает остальным
    def boom():
        raise RuntimeError("агент сломан")
    teach.STOP.clear()
    with mock.patch.object(gemini_agent, "stop", boom), mock.patch.object(intent_engine, "_ENGINE", None):
        out = stop_all.stop_everything()
    check("агент упал — цепочка всё равно остановлена", teach.STOP.is_set() and out["agent"] is False, out)
    teach.STOP.clear()
    gemini_agent.STOP.clear()


tests()
journal.use(None)
print("stage 73:", "OK" if not FAILS else f"FAIL {FAILS}")
sys.exit(1 if FAILS else 0)
