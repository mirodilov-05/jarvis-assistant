"""Stage 36: the features that close the gap with other assistants, and the routing of every skill's example.

Nothing real is pressed, clicked, switched or opened: keyboards, mice, sound devices and windows are replaced by fakes.
"""
import sys
import tempfile
import wave
from pathlib import Path
from unittest import mock

import numpy as np

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "prime" / "tests"))

import core  # noqa: E402
import test_stage11_jarvis_routes as routes  # noqa: E402


def check(name, ok):
    print(("OK   " if ok else "FAIL ") + name)
    assert ok, name


def setup():
    t = Path(tempfile.mkdtemp())
    import sandbox_data
    sandbox_data.isolate(t)                          # история, память, уроки и журнал Nova — во временной папке
    core.DATA, core.SETTINGS_FILE, core.PROFILES_FILE = t, t / "s.json", t / "p.json"
    core._profile_cache.clear()
    (t / "dictations").mkdir()
    core.load_config()
    core.CONFIG["engine"] = {"enabled": False}      # старые тесты проверяют классический путь, не новый движок
    if not any(s.name == "game.key" for s in core.SKILLS):
        core.load_plugins()
    return t


def plugin(name):
    return sys.modules[f"jarvis_plugin_{name}"]


def ctx_for(skill_name, text, source="текст"):
    sk = next(s for s in core.SKILLS if s.name == skill_name)
    n = core.normalize(text, "ru")
    m = next(p.search(n) for p in sk.patterns["ru"] if p.search(n))
    return sk, core.Ctx(text=text, lang="ru", source=source, match=m, norm=n)


# skills that pass a phrase on (return None) unless their condition holds: a static match on them is not a conflict
PASS_ON = {"game.key", "rec.play", "brain.prefer", "modes.action_add", "modes.action_list", "modes.action_clear",
           "app.submit", "app.ask"}
# examples that an earlier skill matches first and then hands on at run time (found 2026-11-28, all older skills)
KNOWN = {("app.press", "Нажми кнопку Сохранить"),     # assist.keys видит не клавиши и передаёт дальше (2026-12-07)
         ("show.say", "Повтори слайд"), ("show.play", "Пауза"), ("modes.toggle", "Включи режим не беспокоить"),
         ("system.volume_down", "Тише"), ("system.media", "Пауза"), ("reminders.timer", "Поставь таймер на 5 минут"),
         ("notes.recall", "Что я говорил про Ахмада?"), ("music.play", "Включи Imagine Dragons"),
         ("apps.music", "Включи музыку"), ("apps.music", "Включи песню Шахзода"),
         ("apps.music", "Поставь Imagine Dragons на Яндекс Музыке"), ("apps.open", "Открой загрузки"),
         ("apps.search", "Найди в интернете курс доллара"), ("music.artist", "Включи G-Eazy"),
         ("llm.chat", "Объясни, что такое инфляция"), ("llm.chat", "Как прошёл твой день?"),
         ("game.key", "Перезарядка"), ("game.key", "Граната")}


def first_match(text):
    n = core.normalize(text, "ru")
    for sk in sorted(core.SKILLS, key=lambda s: s.priority):
        if sk.name in routes.CATCH_ALL or sk.name in PASS_ON:
            continue
        for pat in sk.patterns.get("ru", []):
            m = pat.search(n)
            if m:
                if sk.name == "modes.toggle":
                    if not plugin("modes").find_feature(m.group(2)):
                        continue
                return sk.name
    return None


def test_every_example_reaches_its_skill():
    setup()
    bad = []
    for sk in core.SKILLS:
        for ex in sk.examples.get("ru", []):
            if (sk.name, ex) in KNOWN or sk.name in PASS_ON or sk.name == "game.key":
                continue
            got = first_match(ex)
            if got != sk.name:
                bad.append((sk.name, ex, got))
    check(f"every example goes to its own skill ({len(bad)} wrong: {bad[:5]})", not bad)
    for sk_name in PASS_ON - {"game.key"}:
        sk = next(s for s in core.SKILLS if s.name == sk_name)
        for ex in sk.examples.get("ru", []):
            n = core.normalize(ex, "ru")
            check(f"«{ex}» is caught by {sk_name}", any(p.search(n) for p in sk.patterns["ru"]))


def test_game_keys_only_in_the_game_window():
    setup()
    g = plugin("game_plus")
    check("a game's own word wins over the common set", g.keyset("javaw.exe")["инвентарь"] == "e" and g.keyset("x.exe")["инвентарь"] == "tab")
    sk = next(s for s in core.SKILLS if s.name == "game.key")
    c = core.Ctx(text="Перезарядка", lang="ru")
    with mock.patch.dict(core.CONFIG, {"_game_exe": ""}):
        check("out of a game its pattern catches nothing", not sk.patterns["ru"][0].search("перезарядка"))
    with mock.patch.dict(core.CONFIG, {"_game_exe": "cs2.exe"}):
        check("in CS2 it catches «перезарядка» and «купить», not «открой стим»",
              sk.patterns["ru"][0].search("перезарядка") and sk.patterns["ru"][0].search("купить") and not sk.patterns["ru"][0].search("открой стим"))
    with mock.patch("keyboard.send") as send:
        with mock.patch.dict(core.CONFIG, {"_game_exe": ""}):
            check("not in a game: the phrase is passed on", sk.handler(c) is None)
        with mock.patch.dict(core.CONFIG, {"_game_exe": "cs2.exe"}), mock.patch.object(g, "front_exe", return_value="chrome.exe"):
            check("the game is not in front: nothing is pressed", "вернитесь" in sk.handler(c) and not send.called)
        with mock.patch.dict(core.CONFIG, {"_game_exe": "cs2.exe"}), mock.patch.object(g, "front_exe", return_value="cs2.exe"):
            check("in the game: R is pressed and nothing is said", sk.handler(c) == "" and send.call_args[0][0] == "r")
        c2 = core.Ctx(text="Привет как дела", lang="ru")
        with mock.patch.dict(core.CONFIG, {"_game_exe": "cs2.exe"}):
            check("an ordinary phrase in a game is passed on", sk.handler(c2) is None)
    sk, c = ctx_for("game.key_add", "Добавь игровую команду фонарик клавиша F")
    with mock.patch.dict(core.CONFIG, {"_game_exe": ""}):
        sk.handler(c)
    check("your own word is saved for all games", g.own_keys().get("*", {}).get("фонарик") == "f")


def test_game_sound_switches_and_comes_back():
    setup()
    g = plugin("game_plus")
    dev = lambda n: type("D", (), {"FriendlyName": n, "id": n})()  # noqa: E731
    head, spk = dev("Наушники (USB)"), dev("Динамики (Realtek)")
    core.save_setting("game_audio", "cs2.exe", head.FriendlyName)
    g.AUDIO["before"] = None
    switched = []
    speakers = type("S", (), {"FriendlyName": spk.FriendlyName})()
    with mock.patch.object(g, "outputs", return_value=[head, spk]), mock.patch.object(g, "set_output", lambda d: switched.append(d.FriendlyName)), \
            mock.patch("pycaw.pycaw.AudioUtilities.GetSpeakers", return_value=speakers):
        g.on_game({"type": "game", "on": True, "name": "cs2.exe"})
        g.on_game({"type": "game", "on": False, "name": ""})
    check("game start → headphones, game end → speakers back", switched == [head.FriendlyName, spk.FriendlyName])


def test_mode_apps_open_in_order_with_delays():
    setup()
    check("a streamer mode exists", "stream" in core.profiles()["profiles"])
    check("«режим стрима» finds it", plugin("modes").find_profile("включи режим стрима") == "stream")
    opened, slept = [], []
    with mock.patch.object(core, "open_target", lambda t: opened.append(t) or True), mock.patch.object(core.time, "sleep", slept.append), \
            mock.patch.object(core.threading, "Thread", lambda target, **k: type("T", (), {"start": lambda s: target()})()):
        core.run_profile_actions({"actions": ["obs", {"target": "discord", "delay": 3}, {"target": "steam", "delay": 999}]})
    check("in order, each after its delay (capped at 2 min)", opened == ["obs", "discord", "steam"] and slept == [3.0, 120.0])
    sk, c = ctx_for("modes.action_add", "В режим игры добавь Steam через 5 секунд")
    sk.handler(c)
    check("a step added by voice", {"target": "steam", "delay": 5} in core.profiles()["profiles"]["game"]["actions"])


def test_excel_and_word_without_office():
    t = setup()
    core.save_setting("office", "folder", str(t / "docs"))
    say = {}
    for skill_name, text in [("office.xlsx_new", "Создай таблицу расходы с колонками товар, цена"), ("office.xlsx_row", "Добавь строку молоко, 120"),
                             ("office.xlsx_row", "добавь строку хлеб 45"), ("office.xlsx_sum", "Посчитай сумму колонки цена"),
                             ("office.docx_new", "Создай документ отчёт"), ("office.docx_write", "Напиши в документ встреча прошла хорошо"),
                             ("office.docx_read", "Прочитай документ")]:
        sk, c = ctx_for(skill_name, text)
        say[skill_name] = sk.handler(c)
    check("the table counts what you said, with and without commas", say["office.xlsx_sum"] == "Сумма: 165 (чисел: 2).")
    check("the document has your sentence", "Встреча прошла хорошо." in say["office.docx_read"])
    check("files are in Документы\\Джарвис", (t / "docs" / "расходы.xlsx").exists())


def test_clipboard_history_keeps_order_and_no_repeats():
    setup()
    pc = plugin("pc_plus")
    pc.CLIP.update(items=[], last="")
    for x in ["a", "b", "a", "c", "  ", "x" * 6000]:
        pc.remember_clip(x)
    check("newest first, repeats moved up, empty and huge ignored", pc.CLIP["items"] == ["c", "a", "b"])


def test_double_clap_wakes_but_speech_does_not():
    setup()
    cl = plugin("clap")
    core.CONFIG.setdefault("clap", {})["enabled"] = True
    rng = np.random.default_rng(3)

    def quiet():
        return rng.normal(0, 80, (1280, 1)).astype(np.int16)

    def clap():
        f = quiet().astype(np.float64)
        f[300:360, 0] += rng.normal(0, 15000, 60)
        return np.clip(f, -32767, 32767).astype(np.int16)

    def run(frames):
        fired, now = [], [100.0]
        cl.STATE.update(prev_mean=0.0, candidate=0.0, first=0.0, fired=0.0)
        with mock.patch.object(cl, "fire", lambda: fired.append(1)), mock.patch.object(cl.time, "monotonic", lambda: now[0]), \
                mock.patch.object(cl.threading, "Thread", lambda target, **k: type("T", (), {"start": lambda s: target()})()), \
                mock.patch.object(core, "speaking", lambda: False):
            for f in frames:
                cl.frame(f)
                now[0] += 0.08
        return len(fired)

    q = [quiet() for _ in range(5)]
    check("two claps → one action", run(q + [clap(), quiet(), quiet(), quiet(), clap(), quiet()] + q) == 1)
    check("one clap → nothing", run(q + [clap(), quiet()] + q * 3) == 0)
    loud = [(rng.normal(0, 4000, (1280, 1))).astype(np.int16) for _ in range(30)]
    check("talking → nothing", run(q + loud + q) == 0)
    core.CONFIG["clap"]["enabled"] = False
    check("off by default for new users", core.load_json(core.SETTINGS_FILE, {}).get("clap", {}).get("enabled") in (None, False))


def test_recorded_actions_play_back_and_release_keys():
    setup()
    ar = plugin("action_rec")
    ar.FOLDER = Path(tempfile.mkdtemp())
    core.save_json(ar._file("тест"), {"events": [[0.1, "click", 10, 20, "left", True], [0.2, "key", "Key.shift", True],
                                                [0.3, "key", "a", True], [0.4, "key", "a", False]]})
    calls = []

    class Mouse:
        position = property(lambda s: (0, 0), lambda s, v: calls.append(("move", v)))

        def press(self, b): calls.append(("down", str(b)))
        def release(self, b): calls.append(("up", str(b)))

    class Keys:
        def press(self, k): calls.append(("kdown", str(k)))
        def release(self, k): calls.append(("kup", str(k)))

    class Listener:
        def __init__(self, **k): pass
        def start(self): pass
        def stop(self): pass

    from pynput import keyboard, mouse
    with mock.patch.object(mouse, "Controller", Mouse), mock.patch.object(keyboard, "Controller", Keys), \
            mock.patch.object(keyboard, "Listener", Listener), mock.patch.object(ar.time, "sleep", lambda s: None):
        ar.play("тест")
    check("the click goes to its place", calls[:2] == [("move", (10, 20)), ("down", "Button.left")])
    check("a key or button left held is released at the end", ("kup", "Key.shift") in calls and ("up", "Button.left") in calls)
    sk, c = ctx_for("rec.play", "Повтори что-нибудь другое")
    check("«повтори» of an unknown name is passed on", sk.handler(c) is None)


def test_more_brains_and_their_order():
    import cloud
    with mock.patch.object(cloud, "key", lambda p: "k" if p in ("groq", "deepseek") else ""):
        names = [n for n, _, _ in cloud._providers(False)]
        check("free brains first, your own key after", names[0] == "groq" and names[-1] == "deepseek")
        with mock.patch.object(cloud, "setting", lambda k, d=None: "deepseek" if k == "prefer" else d):
            check("«отвечай через DeepSeek» puts it first", cloud._providers(False)[0][0] == "deepseek")
    check("six more brains", set(cloud.EXTRA) == {"openrouter", "mistral", "deepseek", "openai", "xai", "anthropic"})
    app = (ROOT / "assistant.py").read_text(encoding="utf-8")
    check("their keys can be saved", "**{n: f\"{n}:api_key\" for n in cloud.EXTRA}" in app)


def test_voice_pack_catalogue_builds_wavs():
    setup()
    vp = plugin("voice_packs")
    for style, d in vp.CATALOG.items():
        check(f"«{style}» has all four kinds", all(d.get(k) for k in ("start", "ok", "error", "wake")))
    if not vp.installed_voices():
        print("SKIP no Piper voice to build with")
        return
    vp.PACKS = Path(tempfile.mkdtemp())
    name = vp.build("друг", vp.installed_voices()[0])
    files = list((vp.PACKS / name).rglob("*.wav"))
    with wave.open(str(files[0])) as w:
        ok = w.getnframes() / w.getframerate() > 0.2
    check("the pack is real sound files", len(files) == sum(len(vp.CATALOG["друг"][k]) for k in ("start", "ok", "error", "wake")) and ok)


def test_plugins_have_their_own_addresses_and_widgets():
    setup()
    paths = {p for _, p, _ in core.API_ROUTES}
    check("gallery, disk, clipboard and pet addresses", {"/api/plus", "/api/shots/{name}", "/api/pet"} <= paths)
    app = (ROOT / "assistant.py").read_text(encoding="utf-8")
    check("the app server adds them", "core.API_ROUTES" in app)
    check("the microphone feeds the clap detector", "for hook in core.FRAME_HOOKS:" in app)
    js = (ROOT / "web" / "jv-tabs.js").read_text(encoding="utf-8")
    check("disk, clipboard and screenshots in the Computer tab", all(w in js for w in ("Место на диске", "Буфер обмена", "Скриншоты", "/api/shots/")))
    pet = (ROOT / "pet_window.py").read_text(encoding="utf-8")
    check("the pet is its own process and closes without Jarvis", "time.time() - STATE[\"alive\"] > 30" in pet)


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_") and callable(fn):
            fn()
    print("stage36: all passed")
