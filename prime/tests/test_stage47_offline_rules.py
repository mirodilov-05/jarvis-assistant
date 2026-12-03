"""Stage 47: the offline rules (Stage 45 core) are the router's last resort when the brain is not available."""
import sys
import tempfile
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "prime" / "tests"))

import core  # noqa: E402
import test_stage36_wayvel_plus as s36  # noqa: E402
import offline_rules  # noqa: E402
from prime.core import memory_core  # noqa: E402


def check(name, ok):
    print(("OK   " if ok else "FAIL ") + name)
    assert ok, name


def say(text):
    return core.route(text, "ru", "текст", core.CONFIG)


def test_offline_rules_act_only_when_the_brain_is_down():
    s36.setup()
    real = memory_core.Memory
    tmp = Path(tempfile.mkdtemp()) / "p.db"
    offline_rules._state.clear()
    with mock.patch.object(memory_core, "Memory", lambda _p: real(tmp)), \
            mock.patch.object(core, "_ask_brain", lambda t, s: None), \
            mock.patch.object(core, "feature", lambda n: True):
        check("a calculator phrase is answered", "675" in say("посчитай 15% от 4500"))
        check("a task is written down and listed", "купить хлеб" in say("надо купить хлеб"))
        check("an expense is written", "500" in say("потратил 500 на еду"))
        check("the day summary sees them", "потрачено: 500" in say("сводка дня"))
        say("таймер на 5 минут")
        check("timers stay with the window's own skill (it comes first)", core.LAST_ACTION.get("skill") == "more.timer")
        say("отмени таймеры")
        check("small talk is answered by the offline rules themselves", "На связи" in (offline_rules.answer("ты тут?") or ""))
        check("nothing understood: no offline answer, the router goes on", offline_rules.answer("абракадабра фыр") is None)
    with mock.patch.object(core, "_ask_brain", lambda t, s: "ответ мозга"), mock.patch.object(core, "feature", lambda n: True):
        check("with the brain up, the brain answers (offline rules are not asked)", say("абракадабра фыр") == "ответ мозга")
    offline_rules._state.clear()


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_") and callable(fn):
            fn()
    print("stage47: all passed")
