"""Stage 37: the rest of the other assistant's features. Fakes stand in for the keyboard, mouse, windows, Steam and Telegram."""
import struct
import sys
import tempfile
import zlib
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


def setup():
    t = s36.setup()
    return t


def plugin(name):
    return sys.modules[f"jarvis_plugin_{name}"]


def run(skill_name, text, source="текст"):
    sk, c = s36.ctx_for(skill_name, text, source)
    return sk.handler(c)


def route(text, source="голос"):
    return core.route(text, "ru", source, core.CONFIG)


def test_routes():
    setup()
    want = {"спи": "sleep.on", "молчи пока не позову": "sleep.on", "курсор вверх на 200": "cursor.move", "двойной клик": "cursor.click",
            "характер редактор": "modes.persona", "какие у меня шутеры": "games.genre", "переименуй игру cs2 в контра": "games.rename",
            "в этой игре микрофон от наушников": "game.mic", "в режим работы добавь хром на весь экран": "modes.action_add",
            "когда я говорю погнали делай включи режим игры": "alias.add", "какие команды в папке дом": "folders.list",
            "продиктуй ахмаду": "tg.dictate", "уютный вечер": "yt.cozy", "сохрани это видео как дождь": "yt.save",
            "сохрани скриншот в заметки": "notes.photo", "сохрани картинку из буфера в галерею": "shots.paste",
            "включи снег": "look.fx", "прозрачность окна 70": "look.opacity", "покорми питомца": "pet.care",
            "подключи бота к майнкрафту": "mc.connect", "бот добудь 20 дерева": "mc.order", "молчи": None}
    def got(p, w):
        if w in s36.PASS_ON:                   # these hand a phrase on when it is not theirs: their own pattern must catch it
            sk = next(x for x in core.SKILLS if x.name == w)
            return w if any(r.search(core.normalize(p, "ru")) for r in sk.patterns["ru"]) else None
        return s36.first_match(p)
    bad = [(p, w, got(p, w)) for p, w in want.items() if got(p, w) != w]
    check(f"every new phrase goes to its skill ({bad})", not bad)


def test_sleep_hears_only_the_wake_word():
    setup()
    with mock.patch.object(core, "stop_speaking"):
        run("sleep.on", "Спи")
    check("asleep", core.CONFIG.get("_asleep") is True)
    check("a voice command is ignored silently", route("открой ютуб") == "")
    check("typed commands still work while asleep", core.INTERCEPTS and all(h("открой ютуб", "ru", "текст") is None for h in core.INTERCEPTS[:1]))
    check("«Джарвис, просыпайся» wakes him", route("джарвис просыпайся") == "Я снова слушаю." and not core.CONFIG.get("_asleep"))


def test_cursor_moves_and_clicks():
    setup()
    moved, clicks = [], []

    class M:
        position = property(lambda s: (500, 500), lambda s, v: moved.append(v))
        def click(self, b, n): clicks.append((str(b), n))
        def press(self, b): clicks.append(("down", str(b)))
        def release(self, b): clicks.append(("up", str(b)))

    sc = plugin("sleep_cursor")
    with mock.patch.object(sc, "_mouse", lambda: M()), mock.patch.object(sc, "screen", lambda: (1920, 1080)):
        run("cursor.move", "Курсор вверх на 200")
        run("cursor.move", "Курсор в центр")
        run("cursor.click", "Двойной клик")
        run("cursor.click", "Правый клик")
    check("up by 200, then the centre", moved == [(500, 300), (960, 540)])
    check("double left and one right click", clicks == [("Button.left", 2), ("Button.right", 1)])


def test_steam_catalog_offers_what_is_not_installed():
    t = setup()
    cat = plugin("steam_catalog")
    cat.META, cat.NAMES, cat.STATS = t / "m.json", t / "n.json", t / "st.json"
    with mock.patch.object(cat, "store_search", return_value=[{"id": "1172470", "name": "Apex Legends"}]), \
            mock.patch.object(cat, "details", return_value={"name": "Apex Legends", "genres": ["Экшены"], "free": True}):
        said = cat.install_offer(core.Ctx(text="apex", lang="ru"), "apex")
    check("not installed: Jarvis asks to install it from Steam", "не установлена" in said and core.PENDING)
    with mock.patch("os.startfile") as start:
        core.PENDING["action"]()
    check("«да» opens the free game's installer", start.call_args[0][0] == "steam://install/1172470")
    core.PENDING.clear()
    games = plugin("games")
    fake = [{"name": "Counter-Strike 2", "launch": "steam://rungameid/730", "store": "Steam"}]
    with mock.patch.object(games, "all_games", return_value=fake):
        run("games.rename", "Переименуй игру Counter-Strike 2 в контра")
        check("your own name finds the game", games.find_game("контра")["name"] == "Counter-Strike 2")
        core.save_json(cat.META, {"730": {"name": "Counter-Strike 2", "genres": ["Экшены", "Бесплатные"], "free": True}})
        check("genres from Steam", "Counter-Strike 2" in run("games.genre", "Какие у меня шутеры"))
    cat.record_launch(fake[0])
    cat.record_launch(fake[0])
    check("the most played game is first, for the home buttons", cat.top_games()[0]["count"] == 2)


def test_mode_step_with_volume_and_window():
    setup()
    run("modes.action_add", "В режим работы добавь хром через 2 секунды на весь экран")
    run("modes.action_add", "В режим игры добавь яндекс музыку громкость 30")
    p = core.profiles()["profiles"]
    check("a window place is saved", {"target": "хром", "delay": 2, "window": "max"} in p["work"]["actions"])
    check("a volume is saved", {"target": "яндекс музыку", "delay": 0, "volume": 30} in p["game"]["actions"])
    check("«яндекс музыку» finds its process", "yandex" in core._proc_words("яндекс музыку"))
    placed, vols = [], []
    wp = plugin("windows_plus")
    with mock.patch.object(core, "open_target", return_value=True), mock.patch.object(core.time, "sleep"), \
            mock.patch.object(core.threading, "Thread", lambda target, args=(), **k: type("T", (), {"start": lambda s: target(*args)})()), \
            mock.patch.object(wp, "windows", return_value={1}), mock.patch.object(wp, "place_new_window", lambda w, b: placed.append((w, b))), \
            mock.patch.object(core, "set_app_volume", lambda t, v: vols.append((t, v))):
        core.run_profile_actions({"actions": [{"target": "chrome", "window": "left"}, {"target": "spotify", "volume": 25}]})
    check("the window is placed, with the snapshot taken before the start", placed == [("left", {1})])
    check("the program's volume is set", vols == [("spotify", 25)])


def test_aliases_run_any_command_and_never_loop():
    setup()
    al = plugin("aliases")
    al.FILE = Path(tempfile.mkdtemp()) / "a.json"
    run("alias.add", "Когда я говорю погнали делай включи режим игры")
    with mock.patch.object(core, "route", wraps=core.route) as r:
        core.route("погнали", "ru", "текст", core.CONFIG)
    check("the alias runs its command", any(c.args[0] == "включи режим игры" for c in r.call_args_list))
    al.upsert("пинг", "понг")
    al.upsert("понг", "пинг")
    check("two aliases pointing at each other do not hang", isinstance(core.route("пинг", "ru", "текст", core.CONFIG), str))
    run("folders.put", "Положи команду погнали в папку игры")
    check("an alias can go into a folder", "погнали" in run("folders.list", "Какие команды в папке игры"))


def test_dictation_types_and_sends_only_on_command():
    setup()
    d = plugin("tg_dictate")
    keys, pasted = [], []
    with mock.patch.object(d, "_deep_link", return_value=""), mock.patch.object(d, "tg_window", return_value=42), \
            mock.patch.object(d, "_keys", keys.append), mock.patch.object(d, "_paste", pasted.append), \
            mock.patch.object(d.time, "sleep"), mock.patch.object(plugin("windows_plus"), "focus", return_value=True):
        run("tg.dictate", "Продиктуй Ахмаду")
        check("the chat is searched by name", pasted[0] == "Ахмад" and "enter" in keys)
        keys.clear()
        pasted.clear()
        check("a phrase is typed, nothing is sent", route("привет как дела") == "" and pasted == ["Привет как дела"] and "enter" not in keys)
        route("буду через час")
        check("the next phrase follows with a space", pasted[-1] == " буду через час")
        check("«отправь» presses Enter", "Отправил" in route("отправь") and keys[-1] == "enter")
        check("«закончи диктовку» ends it", route("закончи диктовку") == "Диктовку закончил." and not d.DICT["on"])


def test_youtube_keys_only_in_its_window():
    setup()
    y = plugin("youtube_plus")
    y.FILE = Path(tempfile.mkdtemp()) / "v.json"
    keys = []
    with mock.patch.object(y, "_keys", lambda k, n=1: keys.append((k, n))), mock.patch.object(y, "yt_window", return_value=0):
        check("no YouTube window: the phrase is passed on", run("yt.seek", "Перемотай вперёд на 30 секунд") is None)
    with mock.patch.object(y, "_keys", lambda k, n=1: keys.append((k, n))), mock.patch.object(y, "yt_window", return_value=7), \
            mock.patch.object(plugin("windows_plus"), "focus", return_value=True):
        run("yt.seek", "Перемотай вперёд на 30 секунд")
        run("yt.seek", "Перемотай назад на минуту")
        run("yt.control", "Следующее видео")
    check("30 s forward = L×3, a minute back = J×6, next = Shift+N", keys == [("l", 3), ("j", 6), ("shift+n", 1)])
    with mock.patch.object(y, "current_url", return_value="https://www.youtube.com/watch?v=abc"):
        run("yt.save", "Сохрани это видео как уютный вечер")
    with mock.patch("os.startfile") as start:
        said = run("yt.cozy", "Уютный вечер")
    check("«уютный вечер» opens the saved video", start.call_args[0][0].endswith("v=abc") and "Хорошего вечера" in said)


def test_photo_notes_and_pasted_pictures():
    t = setup()
    npl = plugin("notes_plus")
    npl.PHOTOS = t / "photos"
    w, h = 2, 1
    png = npl.parse_dib(struct.pack("<IiiHHIIiiII", 40, w, h, 1, 24, 0, 0, 0, 0, 0, 0) + bytes([0, 0, 255, 0, 255, 0, 0, 0]))
    raw = zlib.decompress(png[png.index(b"IDAT") + 4:png.index(b"IEND") - 8])
    check("a clipboard picture becomes a real PNG with the right colours", raw[1:7] == bytes([255, 0, 0, 0, 255, 0]))
    with mock.patch.object(npl, "screen_png", return_value=png):
        run("notes.photo", "Сохрани скриншот в заметки")
    items = npl.note_items()
    check("the note keeps its photo", items and items[-1]["photos"] and (npl.PHOTOS / items[-1]["photos"][0]).exists())
    try:
        npl._png_from_data_url("data:image/png;base64,AAAA")
        ok = False
    except ValueError:
        ok = True
    check("something that is not a PNG is refused", ok)


def test_snow_opacity_and_the_pet():
    setup()
    run("look.fx", "Включи снег")
    check("snow is saved", core.setting("ui", "fx") == "snow")
    with mock.patch.object(plugin("look_plus"), "apply_opacity"):
        run("look.opacity", "Прозрачность окна 20")
    check("the window never goes below 40 %", core.setting("ui", "opacity") == 40)
    pet = plugin("pet")
    core.save_setting("pet", "fed_at", 1.0)
    check("an unfed pet is hungry", pet.hunger() == 100)
    run("pet.care", "Покорми питомца")
    check("fed: not hungry, and the window is told", pet.hunger() == 0 and pet.PET["event"] == "feed")
    js = (ROOT / "web" / "app.js").read_text(encoding="utf-8")
    check("the snow stops in a hidden window and for reduced motion", "document.hidden" in js and "prefers-reduced-motion" in js)
    pw = (ROOT / "pet_window.py").read_text(encoding="utf-8")
    check("the pet has a feed menu and shows hunger", "Покормить" in pw and "🍖" in pw)


def test_the_minecraft_bot_is_wired():
    setup()
    mc = plugin("minecraft")
    with mock.patch.object(mc, "running", return_value=False):
        check("no bot: a «бот …» phrase about something else is passed on", run("mc.order", "Бот привет") is None)
        check("no bot: a game order says how to connect", "подключи бота" in run("mc.order", "Бот иди ко мне"))
    sent = []
    with mock.patch.object(mc, "running", return_value=True), mock.patch.object(mc, "send", lambda c, timeout=8: sent.append(c) or "ok"), \
            mock.patch.object(mc.threading, "Thread", lambda target, **k: type("T", (), {"start": lambda s: target()})()), \
            mock.patch.object(core, "speak"):
        run("mc.order", "Бот добудь 20 дерева")
        run("mc.order", "Бот иди ко мне")
        run("mc.order", "Бот построй дом")
    check("orders reach the bot", sent == [{"cmd": "collect", "n": 20, "what": "дерева"}, {"cmd": "come"}, {"cmd": "build"}])
    bot = (ROOT / "minecraft_bot" / "bot.js").read_text(encoding="utf-8")
    check("the bot listens only on this computer", '.listen(Number(ctlPort), "127.0.0.1")' in bot)
    check("path planning is limited (an unreachable block once ate 4 GB)", "bot.pathfinder.thinkTimeout = 4000" in bot and "--max-old-space-size=768" in (ROOT / "plugins" / "minecraft.py").read_text(encoding="utf-8"))
    check("it mines only blocks open to the air, and stone only with a pickaxe", ".filter(exposed)" in bot and "нужна кирка" in bot)
    check("it reports what it really picked up", "const picked = total() - start;" in bot)


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_") and callable(fn):
            fn()
    print("stage37: all passed")
