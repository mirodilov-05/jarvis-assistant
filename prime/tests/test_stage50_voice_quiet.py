"""Stage 50: Jarvis does not talk when nobody asked him; a sentence cut by a pause is put back together."""
import sys
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "prime" / "tests"))

import core  # noqa: E402
import test_stage36_wayvel_plus as s36  # noqa: E402


def check(name, ok):
    print(("OK   " if ok else "FAIL ") + name)
    assert ok, name


def voice(text):
    return core.route(text, "ru", "голос", core.CONFIG)


def test_a_stray_word_is_never_answered_aloud():
    s36.setup()
    core.FOLLOWUP.clear()
    with mock.patch.object(core, "_ask_brain", lambda t, s: "BRAIN"):
        for word in ("Иоанн.", "Аккуратно.", "Вывод.", "Да.", "Рарю."):
            core.FOLLOWUP.clear()
            check(f"«{word}» heard alone: no reply and no «повторите»", voice(word) == "" and not core.FOLLOWUP.is_set())


def test_half_a_command_waits_for_the_rest():
    s36.setup()
    core._FRAGMENT.update(text="", at=None)
    with mock.patch.object(core, "_ask_brain", lambda t, s: "BRAIN:" + t):
        core.FOLLOWUP.clear()
        check("«Включи.» alone is silent and waits", voice("Включи.") == "" and core.FOLLOWUP.is_set() and core._FRAGMENT["text"] == "включи")
        core.LAST_ACTION.update(skill="")
        voice("ноутбук")
        check("the next phrase is glued to it: «включи ноутбук»", core.LAST_ACTION.get("skill") == "multi.already_on")
        check("the fragment is used once", not core._FRAGMENT.get("text"))
        voice("Закрой.")
        voice("Открой телеграм")
        check("a phrase that starts with its own verb is not glued", not core._FRAGMENT.get("text"))


def test_an_old_fragment_is_forgotten():
    s36.setup()
    old = core.now() - core.dt.timedelta(seconds=30)
    core._FRAGMENT.update(text="включи", at=old)
    seen = []
    with mock.patch.object(core, "_ask_brain", lambda t, s: seen.append(t) or "BRAIN"):
        voice("какая-то совсем другая фраза про погоду завтра")
    check("after ten seconds the verb is not glued any more", seen and not seen[0].startswith("включи"))


def test_commands_have_time_to_think_and_the_laptop_is_on():
    src = (ROOT / "assistant.py").read_text(encoding="utf-8")
    check("a command waits for a longer pause than the name check", "command_silence" in src and "base_silence" in src)
    s36.setup()
    core.LAST_ACTION.update(skill="")
    reply = voice("Включи ноутбук")
    check("«включи ноутбук» says it is on (and never offers a restart)", core.LAST_ACTION.get("skill") == "multi.already_on" and "уже включён" in reply)
    check("the hearing table fixes «сверния»", core.fix_hearing("Сверния окна яндекс").lower().startswith("сверни окна"))


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_") and callable(fn):
            fn()
    print("stage50: all passed")
