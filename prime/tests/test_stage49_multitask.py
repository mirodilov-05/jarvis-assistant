"""Stage 49: multitasking by voice — tiling, several programs at once, focus, virtual desktops, everyday shortcuts."""
import sys
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "prime" / "tests"))

import core  # noqa: E402
import test_stage36_wayvel_plus as s36  # noqa: E402

AREA = (0, 0, 1920, 1040)


def check(name, ok):
    print(("OK   " if ok else "FAIL ") + name)
    assert ok, name


def mod():
    s36.setup()
    return sys.modules["jarvis_plugin_multitask"]


def test_the_layouts_fill_the_screen_without_overlap():
    m = mod()
    for n in range(1, 7):
        rects = m.layout(n, AREA)
        area = sum(w * h for _, _, w, h in rects)
        inside = all(x >= 0 and y >= 0 and x + w <= 1920 and y + h <= 1040 for x, y, w, h in rects)
        overlap = any(a is not b and a[0] < b[0] + b[2] and b[0] < a[0] + a[2] and a[1] < b[1] + b[3] and b[1] < a[1] + a[3]
                      for a in rects for b in rects)
        check(f"{n} window(s): {len(rects)} places, inside the screen, no overlap", len(rects) == n and inside and not overlap)
        if n <= 4:
            check(f"{n} window(s) cover the whole work area", area == 1920 * 1040)
    check("two windows are halves", m.layout(2, AREA) == [(0, 0, 960, 1040), (960, 0, 960, 1040)])
    check("cascade keeps every window on the screen", all(x + w <= 1920 and y + h <= 1040 for x, y, w, h in m.cascade(6, AREA)))
    check("corners are quarters and the centre is inside", m.corner("lt", AREA) == (0, 0, 960, 520) and m.corner("rb", AREA) == (960, 520, 960, 520))


def test_the_spoken_program_names_find_windows():
    m = mod()

    class W:
        IS_WIN = True
        names = {1: ("chrome.exe", "Google"), 2: ("telegram.exe", "Telegram"), 3: ("winword.exe", "Документ1 - Word"), 4: ("explorer.exe", "Загрузки")}

        @staticmethod
        def _exe(h):
            return W.names[h][0]

        @staticmethod
        def title(h):
            return W.names[h][1]

    with mock.patch.object(m, "_wp", lambda: W):
        ids = [1, 2, 3, 4]
        check("«хром» is Chrome", m.find_by_name("хром", ids) == [1])
        check("«телеграм» is Telegram", m.find_by_name("телеграм", ids) == [2])
        check("«ворд» is Word", m.find_by_name("ворд", ids) == [3])
        check("«проводник» is Explorer", m.find_by_name("проводник", ids) == [4])
        check("an unknown program is not guessed", m.find_by_name("фотошоп", ids) == [])
        check("the words are split by commas and «и»", m._words("хром, ворд и проводник") == ["хром", "ворд", "проводник"])


def test_the_phrases_reach_their_skills():
    m = mod()
    keys = []

    class NoWin:
        IS_WIN = False

    cases = {"Разложи окна": "multi.tile", "Режим многозадачности": "multi.tile", "Раздели экран": "multi.tile",
             "Окна каскадом": "multi.cascade", "Сверни остальные окна": "multi.others", "Окно в левый верхний угол": "multi.corner",
             "Окно по центру": "multi.corner", "Новый рабочий стол": "multi.desktops", "Следующий рабочий стол": "multi.desktops",
             "Обзор окон": "multi.desktops", "Скриншот области": "multi.quickkeys", "Быстрые настройки": "multi.quickkeys",
             "Очисти буфер обмена": "multi.clipclear", "Включи тёмную тему": "multi.theme", "Светлую тему": "multi.theme",
             "Открой хром и телеграм рядом": "multi.open", "Открой хром, ворд и проводник для многозадачности": "multi.open",
             "Выключи компьютер через час": "multi.shutdown_timer"}
    with mock.patch.object(m, "_keys", keys.append), mock.patch.object(m, "_wp", lambda: NoWin), \
            mock.patch.object(m.subprocess, "run", lambda *a, **k: None), mock.patch.object(m, "_theme", lambda light: None), \
            mock.patch.object(core, "_ask_brain", lambda t, s: "BRAIN"):
        for phrase, name in cases.items():
            core.LAST_ACTION.update(skill="")
            core.route(phrase, "ru", "текст", core.CONFIG)
            check(f"«{phrase}» -> {name}", core.LAST_ACTION.get("skill") == name)
        check("the shortcuts are the real Windows ones", {"windows+ctrl+d", "windows+ctrl+right", "windows+tab", "windows+shift+s", "windows+a"} <= set(keys))
        core.PENDING.clear()
        for phrase in ("оставь заметку позвонить маме", "оставь меня в покое", "открой хром"):
            core.LAST_ACTION.update(skill="")
            core.route(phrase, "ru", "текст", core.CONFIG)
            check(f"«{phrase}» is not taken by multitasking", not str(core.LAST_ACTION.get("skill", "")).startswith("multi."))
        core.PENDING.clear()


def test_nothing_is_closed_or_deleted():
    src = (ROOT / "plugins" / "multitask.py").read_text(encoding="utf-8")
    check("no window is closed, killed or deleted", all(x not in src for x in ("alt+f4", "taskkill", "TerminateProcess", "os.remove", "rmtree", "WM_CLOSE")))
    check("the shutdown timer asks first", "core.ask_confirm" in src)


def test_the_talk_is_a_3d_show_in_three_languages():
    import re
    import presentation
    n = dict(skills=284, tools=67, commands=1250, lessons=14, learned=9, tests=40)
    decks = {lang: presentation.deck(lang, n) for lang in ("ru", "en", "ja")}
    kinds = [x["kind"] for x in decks["ru"]]
    check("fourteen slides, the same layouts in every language", all(len(d) == 14 and [x["kind"] for x in d] == kinds for d in decks.values()))
    check("the skills circle in orbit and multitasking has its own slide", "orbit" in kinds and "multitask" in kinds and len(set(kinds)) == 14)
    for lang, d in decks.items():
        mt = next(x for x in d if x["kind"] == "multitask")
        check(f"{lang}: the multitask slide has four windows, four phrases and a spoken text", len(mt["windows"]) == 4 and len(mt["phrases"]) == 4 and mt["say"] and mt["big"])
        check(f"{lang}: the demo shows the newest commands", any("Хром и Телеграм рядом" in p for p in next(x for x in d if x["kind"] == "demo")["phrases"]))
    ja = decks["ja"]
    check("Japanese slides have no Russian letters in the headline or the text", all(not re.search(r"[а-яА-Я]", x["say"] + x["big"]) for x in ja))
    check("Japanese sentences stay short for the voice", max(len(t) for x in ja for t in re.split(r"(?<=[。！？])", x["say"])) <= 90)
    check("the opening says who he is", "Меня зовут Джарвис" in decks["ru"][0]["say"])


def test_the_screen_draws_the_3d_stage():
    web = ROOT / "web"
    js3d = (web / "stage3d.js").read_text(encoding="utf-8")
    ui = (web / "jv-settings.js").read_text(encoding="utf-8")
    css = (web / "jv.css").read_text(encoding="utf-8")
    html = (web / "index.html").read_text(encoding="utf-8")
    check("the page loads the 3D stage", "stage3d.js" in html)
    check("every layout of the talk has a 3D shape behind it", all(f"{k}:" in js3d for k in ("title", "problem", "dialog", "orbit", "multitask", "pipeline", "cycle", "emotions", "compare", "security", "layers", "stats", "demo", "end")))
    check("the shapes morph (a cloud of points, not a picture) and need no library", "SHAPES" in js3d and "THREE" not in js3d and "import " not in js3d)
    check("the stage draws it and falls back to the globe", "Stage3D.draw(" in ui and "JarvisCore.earth" in ui)
    check("the two new layouts are drawn", 'case "orbit":' in ui and 'case "multitask":' in ui)
    check("cards lean toward the pointer, the headline flips in letter by letter", "--rx" in ui and 'class="ch"' in ui and "letter-in" in css)
    check("3D depth, an orbit and tiling windows exist in the styles", all(x in css for x in ("perspective: 1600px", "orbit-spin", "@keyframes tile", "rise3d")))
    check("reduced motion switches the animation off", "prefers-reduced-motion: reduce" in css and "reduce" in js3d)


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_") and callable(fn):
            fn()
    print("stage49: all passed")
