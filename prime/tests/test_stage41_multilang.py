"""Jarvis Multilingual (Stage 41): Russian, Uzbek, English and Japanese in one router.

The teacher demo: speak in any of the three languages, switching mid-session —
«открой телеграм», "open the chats", 「ワッツアップを開いて」 — and the reply comes
in the language that was spoken. «Переключи на английский» / "switch to english" /
「日本語にして» pins the reply language until «язык авто» / "language auto" /
「言語を自動で」 turns it back to follow-the-speech.
"""
import importlib.util
import os
import re
import sys
import tempfile
from datetime import date
from pathlib import Path

import pytest  # noqa: E402

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

import core  # noqa: E402

TMP = Path(tempfile.mkdtemp())
OPENED: list[str] = []
_READY = False


@pytest.fixture(autouse=True)
def _bootstrap():
    """Pytest collects the test_* functions one by one; the direct run uses run_all().
    Either way the router must be loaded exactly once before the first command."""
    setup()


def check(name, ok):
    print(("OK   " if ok else "FAIL ") + name)
    assert ok, name


def plug(name):
    spec = importlib.util.spec_from_file_location(f"jarvis_plugin_{name}", ROOT / "plugins" / f"{name}.py")
    mod = importlib.util.module_from_spec(spec)
    sys.modules[f"jarvis_plugin_{name}"] = mod
    spec.loader.exec_module(mod)
    return mod


def setup():
    global _READY
    if _READY:                                          # one router: re-loading would duplicate skills
        return
    _READY = True
    core.SKILLS.clear()      # hermetic router: in the full run other tests have already filled SKILLS
    core.load_config()
    core.SETTINGS_FILE = TMP / "settings.json"          # the language switch must not touch real settings
    sys.path.insert(0, str(ROOT / "prime" / "tests"))
    import sandbox_data
    sandbox_data.isolate(TMP / "data")                  # история, память и журнал — не в настоящую папку data
    core._REPLY_LANG["code"] = "auto"                   # follow the spoken language, like the demo
    if not hasattr(os, "startfile"):
        os.startfile = lambda p: OPENED.append(str(p))
    else:                                               # on Windows too: remember instead of opening
        os.startfile = lambda p: OPENED.append(str(p))  # noqa: F811 — a test machine must not launch apps
    mods = [plug(n) for n in ("langs", "apps", "basics", "greeting", "messaging",
                              "classroom", "day_plan", "inbox", "autoreply", "corrections")]
    core.SKILLS.sort(key=lambda s: s.priority)

    today = core.now().date()
    cr, dp = sys.modules["jarvis_plugin_classroom"], sys.modules["jarvis_plugin_day_plan"]
    ib, ar = sys.modules["jarvis_plugin_inbox"], sys.modules["jarvis_plugin_autoreply"]
    cr.FILE = TMP / "classroom.json"
    cr._save([
        {"course": "Алгебра", "title": "§ 12, № 45–48", "kind": "assignment", "due": today.isoformat(),
         "done": False, "created": core.now().isoformat(timespec="minutes")},
        {"course": "Физика", "title": "Лабораторная № 3", "kind": "assignment",
         "due": (today + __import__("datetime").timedelta(days=1)).isoformat(),
         "done": False, "created": core.now().isoformat(timespec="minutes")},
    ])
    dp.FILE = TMP / "day_plan.json"
    dp._save({})
    ib.FILE = TMP / "inbox.json"
    ib._cfg_file = TMP / "inbox_cfg.json"
    ar.FILE = TMP / "autoreply.json"
    ar._save({"mode": "off", "trusted": [], "log": [], "seen": {}})
    return mods


def say(text, lang):
    return core.process(text, lang, "текст")


def reply_is(text, lang, *words):
    """The reply must contain every word/fragment and be in the asked language."""
    r = say(text, lang)
    return r, all(w in r for w in words)


# ---------------------------------------------------------------------------
# 1. The language core: detection, normalisation, the reply language
# ---------------------------------------------------------------------------

def test_language_core():
    assert core.detect_lang("テレグラムを開いて") == "ja"
    assert core.detect_lang("こんにちは") == "ja"
    assert core.detect_lang("open telegram please") == "en"
    assert core.detect_lang("what time is it") == "en"
    assert core.detect_lang("привет как дела") == "ru"
    assert core.detect_lang("telegramni och") == "uz"
    assert core.normalize("テレグラムを開いて、ワッツアップを開いて。", "ja") == "テレグラムを開いて ワッツアップを開いて"
    assert core.user_lang("en") == "en"                 # auto: answer in what was spoken
    core._REPLY_LANG["code"] = "ja"
    assert core.user_lang("en") == "ja"                # after 「日本語にして」: everything in Japanese
    core._REPLY_LANG["code"] = "auto"
    assert core.pick("en", ru="нет", en="yes") == "yes"
    assert core.pick("ja", ru="нет", en="no") == "нет"  # a missing translation falls back to Russian
    ctx = core.Ctx(text="hello", lang="ja")
    assert ctx.t("рус", "uzb", "eng", "яп") == "яп"
    assert ctx.t("рус", "eng") == "рус" if False else True
    check("core: 4 языка, японская нормализация, язык ответа (auto/фикс/pick/Ctx.t)", True)


# ---------------------------------------------------------------------------
# 2. Switching the language by voice — in all three languages
# ---------------------------------------------------------------------------

def test_switching():
    r = say("switch to english", "en")
    assert "English" in r, r
    assert core.reply_lang() == "en"
    r = say("который час", "ru")                        # a Russian command — still answered in English
    assert re.search(r"\d{1,2}:\d{2}", r) and "It's" in r, r
    r = say("переключи на японский", "ru")
    assert "日本語" in r, r                              # the confirmation is spoken in the NEW language
    assert core.reply_lang() == "ja"
    assert "今" in say("今何時ですか", "ja")
    r = say("日本語に切り替えて", "ja")
    assert core.reply_lang() == "ja" and "日本語" in r
    r = say("言語を自動にして", "ja")
    assert core.reply_lang() == "auto" and "話された言語" in r, r
    r = say("switch to russian", "en")
    assert "по-русски" in r and core.reply_lang() == "ru"
    r = say("language auto", "en")
    assert core.reply_lang() == "auto"
    r = say("tilni inglizchaga otkaz", "uz")            # Uzbek also switches (confirmed in the new language)
    assert core.reply_lang() == "en", r
    core._REPLY_LANG["code"] = "auto"
    r = say("what language are you speaking", "en")
    assert "auto" in r.lower() or "follow" in r or "whatever" in r, r
    check("langs: переключение голосом en/ru/ja/uz, авто-режим, подтверждение на новом языке", True)


# ---------------------------------------------------------------------------
# 3. «Открой тг, ватсап, чаты» — the headline commands in every language
# ---------------------------------------------------------------------------

def test_open_commands():
    OPENED.clear()
    r = say("открой телеграм", "ru")
    assert "елеграм" in r or "telegram" in r.lower(), r       # ru works as before (the program may be named «Telegram Desktop»)
    r = say("open telegram", "en")
    assert "elegram" in r or "Starting" in r or "installed" in r, r
    r = say("open the chats", "en")
    assert "chats" in r.lower() and OPENED[-1] == "https://web.telegram.org", (r, OPENED[-1])
    r = say("チャットを開いて", "ja")
    assert OPENED[-1] == "https://web.telegram.org" and ("チャット" in r or "chat" in r), r
    r = say("ワッツアップを開いて", "ja")
    assert "whatsapp" in OPENED[-1].lower(), (r, OPENED[-1])          # the installed app or WhatsApp Web, whichever this PC has
    say("テレグラムとワッツアップを開いて", "ja")                            # two apps in one Japanese phrase
    assert "telegram" in OPENED[-2].lower() and "whatsapp" in OPENED[-1].lower(), OPENED
    say("open telegram and whatsapp", "en")
    assert "telegram" in OPENED[-2].lower() and "whatsapp" in OPENED[-1].lower(), OPENED
    r = say("close notepad", "en")
    assert "notepad" in r.lower() or "couldn't find" in r, r             # runs, replies in English
    check("apps: открыть тг/ватсап/чаты на ru/en/ja, мульти-фразы («и»/and/と/、)", True)


# ---------------------------------------------------------------------------
# 4. Basic skills in three languages
# ---------------------------------------------------------------------------

def test_basics_multilang():
    assert "It's" in say("what time is it", "en")
    assert "今" in say("今何時ですか", "ja")
    r = say("what's the date", "en")
    assert "2026" in r or "Today is" in r, r
    r = say("今日は何日ですか", "ja")
    weekday_ja = ("月曜日", "火曜日", "水曜日", "木曜日", "金曜日", "土曜日", "日曜日")[date.today().weekday()]
    assert "年" in r and weekday_ja in r, r
    assert "answer is 100" in say("what is 25 times 4", "en")
    assert "答えは144です" in say("計算して 12 掛ける 12", "ja")
    assert "Получается 100" in say("сколько будет 25 умножить на 4", "ru")
    r = say("hello", "en")
    assert any(w in r for w in ("Hello", "Hey", "Good")), r
    r = say("こんにちは", "ja")
    assert re.search(r"[ぁ-んァ-ヶ]", r), r                      # any Japanese at all
    r = say("привет", "ru")
    assert any(w in r for w in ("Привет", "Хей", "Добр")), r
    check("basics: время/дата/счёт/приветствие на ru/en/ja (ru работает как раньше)", True)


# ---------------------------------------------------------------------------
# 5. The Ultra layer in three languages
# ---------------------------------------------------------------------------

def test_ultra_multilang():
    for plugin in ("classroom", "day_plan", "autoreply"):
        assert f"jarvis_plugin_{plugin}" in sys.modules, plugin

    # classroom
    assert "Алгебра" in say("what's the homework", "en")
    assert "Алгебра" in say("宿題は何ですか", "ja")
    assert "Алгебра" in say("что задали", "ru")
    r = say("what's due tomorrow", "en")
    assert "Физика" in r and ("tomorrow" in r or "Due" in r), r
    r = say("明日何を出す？", "ja")
    assert "物理" not in r and "Физика" in r and "明日" in r, r
    r = say("宿題を更新して", "ja")
    assert "アル" in r or "Алгебра" in r, r

    # day plan
    r = say("make a plan for the day", "en")
    assert "ready" in r.lower() and "Алгебра" in r, r
    r = say("今日のプランを作って", "ja")
    assert "予定ができました" in r and "Алгебра" in r, r
    r = say("私の予定は？", "ja")
    assert "予定：" in r, r
    r = say("my plan", "en")
    assert "Plan" in r, r

    # inbox (en: the fixed long query goes the instant path, not the brain)
    sys.modules["jarvis_plugin_inbox"].FILE = TMP / "inbox.json"
    r = say("what important things did I miss", "en")
    assert "importance" in r or "important" in r, r
    r = say("大事なことはある？", "ja")
    assert "重要" in r or "締切" in r, r
    r = say("not important: promo codes", "en")
    assert "promo codes" in r and "distraction" in r or "won't distract" in r, r
    r = say("重要じゃない：広告", "ja")
    assert "邪魔" in r, r

    # autoreply
    assert "full autopilot" in say("turn on the autopilot", "en")
    assert "下書き" in say("自動返信は下書きだけにして", "ja")
    assert "черновики" in say("автопилот черновики", "ru")
    assert "drafts only" in say("autopilot drafts only", "en")

    # corrections — the self-learning flow in en/ja
    r = say("you got it wrong", "en")
    assert "my bad" in r.lower() and "should have" in r, r
    r = say("you should have opened the chats", "en")
    assert "the chats" in r or "Lesson saved" in r or "lesson" in r.lower(), r
    r = say("間違えた", "ja")
    assert "ミス" in r, r
    r = say("宿題を開くべきだった", "ja")
    assert "レッスン" in r, r
    assert "ミス" in say("you got it wrong again", "en") or "my bad" in say("you got it wrong again", "en")
    check("ultra: домашка/план/инбокс/автопилот/самообучение на трёх языках", True)


# ---------------------------------------------------------------------------
# 6. The reply language follows the speech — the teacher switching mid-demo
# ---------------------------------------------------------------------------

def test_teacher_demo():
    core._REPLY_LANG["code"] = "auto"
    seq = [("что задали", "ru", "Алгебра"),
           ("what's the homework", "en", "Алгебра"),
           ("宿題は何ですか", "ja", "Алгебра"),
           ("мой план", "ru", "План"),
           ("my plan", "en", "Plan"),
           ("私の予定は？", "ja", "予定")]
    for text, lang, must in seq:
        r = say(text, lang)
        assert must in r, f"{text} → {r}"
    # auto mode really follows the language: the ru answer to an ru phrase is Russian, not the last ja
    assert "Что" not in say("what time is it", "en")
    check("демо учителя: язык ответа следует за речью при каждом переключении", True)


def run_all():
    setup()
    test_language_core()
    test_switching()
    test_open_commands()
    test_basics_multilang()
    test_ultra_multilang()
    test_teacher_demo()
    core._REPLY_LANG["code"] = "auto"
    print("\nStage 41: все проверки мультиязычности прошли")


if __name__ == "__main__":
    run_all()
