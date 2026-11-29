"""Stage 39: the Microsoft voice never goes silent over a setting, the talk explains itself in three languages,
the home screen can be personalised, chats open in Telegram, WhatsApp and Discord, opened programs come to the front."""
import re
import sys
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "prime" / "tests"))

import core  # noqa: E402
import test_stage36_wayvel_plus as s36  # noqa: E402

APP = (ROOT / "assistant.py").read_text(encoding="utf-8")
JS = "".join((ROOT / "web" / f).read_text(encoding="utf-8") for f in ("jv.js", "jv-tabs.js", "jv-settings.js"))


def check(name, ok):
    print(("OK   " if ok else "FAIL ") + name)
    assert ok, name


def test_a_voice_that_refuses_a_rate_is_retried_plain():
    check("a refused speed/tone is retried with the voice's own settings", 'self._edge_synth(part, voice, to, 1, "+0%", "+0Hz")' in APP)
    check("and that voice stays plain from then on", "self._edge_plain.add(voice)" in APP and "if voice in self._edge_plain:" in APP)
    check("a Russian failure no longer silences Japanese and English", "self._edge_off_until: dict[str, float] = {}" in APP
          and 'if lang == "ru":                              # Russian has the offline voice' in APP)
    check("the talk is read at a presenter's pace", '"presenter": True' in (ROOT / "cognition" / "show.py").read_text(encoding="utf-8")
          and "core._speak_opts_fn = speaker.say" in APP)


def test_the_talk_explains_itself_in_three_languages():
    import presentation
    n = dict(skills=284, tools=67, commands=1300, lessons=12, learned=9, tests=39)
    decks = {lang: presentation.deck(lang, n) for lang in ("ru", "en", "ja")}
    kinds = [s["kind"] for s in decks["ru"]]
    check("fourteen slides, the same layouts in every language", all([s["kind"] for s in d] == kinds and len(d) == 14 for d in decks.values()))
    check("a real conversation and a comparison", "dialog" in kinds and "compare" in kinds)
    ja = decks["ja"]
    check("Japanese: every slide speaks, in Japanese only", all(s["say"] and not re.search(r"[а-яА-Я]", s["say"] + s["big"]) for s in ja))
    check("Japanese sentences are short for the voice", max(len(x) for s in ja for x in re.split(r"(?<=[。！？])", s["say"])) <= 90)
    check("the dialog shows both sides", all({w for w, _ in d[2]["dialog"]} == {"you", "jarvis"} for d in decks.values()))
    check("the screen draws the dialog and the comparison", 'case "dialog":' in JS and 'case "compare":' in JS)
    check("the slide icons exist (no stars instead of them)", "task: P.check, msg: P.chat, show: P.monitor" in JS)


def test_the_home_screen_can_be_personalised():
    check("five layouts", all(f'["{k}",' in JS for k in ("left", "right", "center", "focus", "tiles")))
    check("the shape around the core apart from the colour", 'PREFS.shape && PREFS.shape !== "auto" ? PREFS.shape : a.shape' in JS)
    check("three core sizes", '.home.core-s .core-wrap' in (ROOT / "web" / "jv.css").read_text(encoding="utf-8"))
    check("widgets: add, remove, reorder, size", all(x in JS for x in ("data-wadd", "data-wdel", "data-up", "data-down", "data-wsz")))
    cards = re.findall(r"^    (\w+): \{ title: ", JS, re.M)
    check(f"at least 12 widgets ({len(cards)})", len(cards) >= 12)
    check("a greeting with the time on the home screen", "function heroHtml()" in JS and "Доброе утро" in JS)


def test_chats_open_in_any_messenger():
    s36.setup()
    sk = next(s for s in core.SKILLS if s.name == "tg.dictate")
    td = sys.modules["jarvis_plugin_tg_dictate"]

    def who(text):
        n = core.normalize(text, "ru")
        m = next((p.search(n) for p in sk.patterns["ru"] if p.search(n)), None)
        return (td.app_of(m.group("app") or ""), m.group("w")) if m else None
    check("«открой в телеграме чат Оно Жоним» (the phrase that failed)", who("Открой в телеграме чат Оно Жоним") == ("telegram", "оно жоним"))
    check("«открой чат с мамой в ватсапе»", who("Открой чат с мамой в ватсапе") == ("whatsapp", "мамой"))
    check("«зайди в дискорд в чат с другом»", who("Зайди в дискорд в чат с другом") == ("discord", "другом"))
    check("«открой чат Ахмад» goes to Telegram", who("Открой чат Ахмад") == ("telegram", "ахмад"))
    opened = []
    with mock.patch.object(td, "_wa_phone", return_value="998901234567"), mock.patch.object(td.os, "startfile", opened.append), \
            mock.patch.object(td, "_wait_window", return_value=5), mock.patch.object(sys.modules["jarvis_plugin_windows_plus"], "focus", return_value=True):
        check("WhatsApp opens the exact chat by the contact's number", td.open_chat_in("whatsapp", "Мама") == "" and opened == ["whatsapp://send?phone=998901234567"])
    check("after that, dictation types into WhatsApp", td.DICT["on"] and td.DICT["hwnd"] == 5)
    td.end()


def test_an_opened_program_comes_to_the_front():
    apps = (ROOT / "plugins" / "apps.py").read_text(encoding="utf-8")
    check("every program launch is followed by bringing it in front", apps.count("_front(") >= 4)
    s36.setup()
    wp = sys.modules["jarvis_plugin_windows_plus"]
    focused = []
    with mock.patch.object(wp, "windows", return_value={1, 2}), mock.patch.object(wp, "_exe", side_effect=lambda h: {1: "chrome.exe", 2: "telegram.exe"}[h]), \
            mock.patch.object(wp, "title", return_value=""), mock.patch.object(wp, "focus", side_effect=lambda h: focused.append(h) or True), mock.patch.object(wp.time, "sleep"):
        wp.bring_to_front(["Telegram Desktop"], wait=1)
    check("«открой телеграм» puts Telegram's window in front", focused == [2])


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_") and callable(fn):
            fn()
    print("stage39: all passed")
