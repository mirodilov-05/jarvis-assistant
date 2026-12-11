"""Stage 84 (Jarvis 2.0, фаза 2): Яндекс Музыка играет и это проверяется; громкость плеера ≠ громкость ноутбука.

Маршрут фраз из мастер-промпта (раздел 14), текущий плеер (media_player.py) на подделке аудио-сессий, проверка смены
трека, отказ в ответ на «что включить?», запасной путь «Моя волна» при пустом поиске, проверка звука браузера,
адаптеры ОС. Ничего настоящего не нажимается и не открывается (песочница + подделки).
"""
import sys
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "prime" / "tests"))

import skill_sweep  # noqa: E402,F401 — песочница ставится при импорте
import core  # noqa: E402
import gemini_agent  # noqa: E402
import media_player as mp  # noqa: E402
import os_adapters  # noqa: E402

FAILS: list[str] = []


def check(name, ok, detail=""):
    print(("OK   " if ok else "FAIL ") + name + (f" — {detail}" if detail and not ok else ""), flush=True)
    if not ok:
        FAILS.append(name)


class FakePorts:
    def __init__(self):
        self.sound, self.vol, self.track, self.keys, self.skips, self.change_track = [], {}, None, [], [], True

    def sounding(self):
        return list(self.sound)

    def levels(self, exes):
        return {e: v for e, v in self.vol.items() if e in exes}

    def set_delta(self, exes, delta):
        for e in list(self.vol):
            if e in exes:
                self.vol[e] = max(0.0, min(1.0, self.vol[e] + delta))
        return sorted(exes)

    def yandex_track(self):
        return self.track

    def yandex_skip(self, forward):
        self.skips.append(forward)
        if self.track is None:
            return False
        if self.change_track:
            self.track = "Артист — Новый" if forward else "Артист — Старый"
        return True

    def media_key(self, forward):
        self.keys.append(forward)

    def wait(self, s):
        pass


def route(text):
    core.PENDING.clear()
    core.LAST_ACTION.update(skill="", failed=False, verdict="")
    with mock.patch.object(gemini_agent, "wanted", lambda *a, **k: False):
        r = core.route(text, "ru", "голос", core.CONFIG) or ""
    return r, core.LAST_ACTION.get("skill")


def main():
    f = FakePorts()
    mp.use(f)
    mp._STATE.update(exes=set(), service="", at=0.0)
    music = sys.modules["jarvis_plugin_music"]
    started = []

    # --- маршрут (раздел 14) ---------------------------------------------------------------------------------
    with mock.patch.object(music, "_yandex_play", lambda url, what: started.append((url, what))):
        r, sk = route("Открой Яндекс и поставь музыку")
        check("«Открой Яндекс и поставь музыку» → сразу играет, без вопроса", sk == "music.play" and "Включаю" in r
              and started and "music.yandex.ru" in started[-1][0], (sk, r, started))
        r, sk = route("Открой музыку")
        check("«Открой музыку» → музыка, а не папка", sk == "music.play", (sk, r))
    f.sound, f.vol = ["browser.exe"], {"browser.exe": 0.5}
    for phrase in ("Сделай музыку погромче", "Сделай музыку чуть громче", "Громче музыку", "Музыку громче",
                   "Прибавь музыку", "Сделай звук музыки громче", "Сделай её громче"):
        f.vol["browser.exe"] = 0.5
        r, sk = route(phrase)
        check(f"«{phrase}» → громкость плеера", sk == "music.volume" and f.vol["browser.exe"] > 0.5, (sk, r, f.vol))
    for phrase in ("Убавь музыку", "Сделай музыку потише"):
        f.vol["browser.exe"] = 0.5
        r, sk = route(phrase)
        check(f"«{phrase}» → тише плеер", sk == "music.volume" and f.vol["browser.exe"] < 0.5, (sk, r))
    r, sk = route("Сделай ноутбук громче")
    check("«Сделай ноутбук громче» → системная, плеер не тронут", sk == "system.volume_up" and f.vol["browser.exe"] < 0.5, (sk, r))
    for phrase, want in (("Следующий трек", "music.next"), ("Включи следующую песню", "music.next"),
                         ("Верни предыдущую", "music.prev"), ("Предыдущий трек", "music.prev")):
        r, sk = route(phrase)
        check(f"«{phrase}» → {want}", sk == want, (sk, r))
    r, sk = route("Поставь на паузу")
    check("«Поставь на паузу» → пауза плеера", sk == "music.pause", (sk, r))

    # --- громкость плеера: честность --------------------------------------------------------------------------
    f.vol["browser.exe"] = 1.0
    res = mp.change_volume(True)
    check("плеер уже 100% → «уже максимальная», не «готово»", "максимальная" in res["say"] and f.vol["browser.exe"] == 1.0, res)
    f.vol["browser.exe"] = 0.4
    res = mp.change_volume(True)
    check("громче → success, до и после в доказательстве", res["status"] == "success" and res["evidence"]["after"]["browser.exe"] > 0.4, res)
    check("ответ говорит, что системную не трогал", "Системную громкость не трогал" in res["say"], res["say"])
    with mock.patch.object(f, "set_delta", lambda exes, d: []):
        res = mp.change_volume(True)
    check("громкость не сдвинулась → failed", res["status"] == "failed", res)
    f.sound = []
    mp._STATE.update(at=0.0)
    res = mp.change_volume(True)
    check("ничего не играет и не включали → needs_user", res["status"] == "needs_user", res)
    r, sk = route("Сделай её громче")
    check("«её громче» без музыки → обычная громкость, не плеер", sk != "music.volume", (sk, r))
    mp.remember("yandex", {"browser.exe"})
    f.vol["browser.exe"] = 0.3
    res = mp.change_volume(True)
    check("тишина, но музыку включали недавно → её плеер", res["status"] == "success" and res["evidence"]["why"] == "включали последним", res)
    f.sound = ["telegram.exe", "spotify.exe"]
    f.vol = {"spotify.exe": 0.5, "telegram.exe": 0.5}
    mp.change_volume(True)
    check("звонок в Telegram не считается музыкой", f.vol["telegram.exe"] == 0.5 and f.vol["spotify.exe"] > 0.5, f.vol)

    # --- переключение треков с проверкой ----------------------------------------------------------------------
    f.track = "Артист — Первый"
    res = mp.skip(True)
    check("следующий: трек сменился → success с названием", res["status"] == "success" and "Новый" in res["say"], res)
    f.change_track = False
    res = mp.skip(True)
    check("нажал, а трек не сменился → failed", res["status"] == "failed", res)
    f.track, f.sound = None, ["chrome.exe"]
    res = mp.skip(False)
    check("плеер не Яндекс → медиа-клавиша и честный unknown", res["status"] == "unknown" and f.keys[-1] is False, res)
    f.sound = []
    mp._STATE.update(at=0.0)
    n = len(f.keys)
    res = mp.skip(True)
    check("ничего не играет → needs_user, клавиша не нажата", res["status"] == "needs_user" and len(f.keys) == n, res)

    # --- ответ на «что включить?» -----------------------------------------------------------------------------
    core.CONFIG.setdefault("music", {})["ask_what"] = True
    try:
        with mock.patch.object(music, "_yandex_play", lambda url, what: started.append((url, what))):
            for answer in ("Стоп музыка", "Не надо", "Выключи"):
                r, _ = route("Включи музыку")
                check("ask_what=true → вопрос", "Что включить" in r, r)
                n = len(started)
                r, sk = route(answer)
                check(f"ответ «{answer}» → отказ, без поиска", sk == "music.choice" and "без музыки" in r and len(started) == n, (sk, r))
            route("Включи музыку")
            with mock.patch.object(music, "youtube_first", lambda q: ("abcdefghijk", "Хиты")), \
                    mock.patch.object(music, "_play_checked", lambda *a: None):
                r, sk = route("На ютубе")
            check("ответ «на ютубе» → музыка на YouTube, а не поиск слова «ютубе»", "Хиты" in r, (sk, r))
    finally:
        core.CONFIG["music"].pop("ask_what", None)

    # --- Яндекс: пустой поиск → Моя волна, проверка по звуку --------------------------------------------------
    said, opened, calls = [], [], []

    def fake_press(url, run):
        calls.append(url)
        return (False, "по запросу ничего не нашлось") if "search" in url else (True, "нажатий: 1")
    with mock.patch.object(music, "_press_until_playing", fake_press), \
            mock.patch.object(music.os, "startfile", lambda u: opened.append(u)), \
            mock.patch.object(core, "speak", lambda t, l="ru": said.append(t)), \
            mock.patch.object(music, "_browser_sound", lambda run, wait=6.0: True), \
            mock.patch.object(music.threading, "Thread", lambda target, **k: mock.Mock(start=target)), \
            mock.patch.dict(sys.modules, {"comtypes": mock.Mock(), "uiclick": mock.Mock(windows_with_title=lambda p: [])}):
        music._yandex_play("https://music.yandex.ru/search?text=успокаивающая", "успокаивающая")
    check("поиск пуст → сказано честно и включена Моя волна", calls == ["https://music.yandex.ru/search?text=успокаивающая",
                                                                       "https://music.yandex.ru/"] and any("Мою волну" in s for s in said), (calls, said))
    said.clear()
    with mock.patch.object(music, "_press_until_playing", lambda url, run: (True, "ok")), \
            mock.patch.object(music.os, "startfile", lambda u: None), \
            mock.patch.object(core, "speak", lambda t, l="ru": said.append(t)), \
            mock.patch.object(music, "_browser_sound", lambda run, wait=6.0: False), \
            mock.patch.object(music.threading, "Thread", lambda target, **k: mock.Mock(start=target)), \
            mock.patch.dict(sys.modules, {"comtypes": mock.Mock(), "uiclick": mock.Mock(windows_with_title=lambda p: [])}):
        music._yandex_play("https://music.yandex.ru/", "Моя волна")
    check("кнопка «Пауза», но звука нет → вслух причина, не «играет»", any("звука от браузера нет" in s for s in said), said)
    check("«успокаивающую» — настроение, а не слово", "спокойная" in music.play.__globals__["MOODS"]["успока"])

    # --- адаптеры ОС ------------------------------------------------------------------------------------------
    check("Windows-адаптер умеет всё", all(os_adapters.detect("win32").capabilities().values()))
    check("Linux и macOS — свои реализации", os_adapters.detect("linux").name == "linux" and os_adapters.detect("darwin").name == "macos")
    try:
        os_adapters.detect("sunos").media_key("next")
        check("неизвестная ОС — NotSupported, не тихий успех", False)
    except os_adapters.NotSupported:
        check("неизвестная ОС — NotSupported, не тихий успех", True)

    print("stage 84:", "OK" if not FAILS else f"FAIL ({len(FAILS)}): {FAILS}")
    return 1 if FAILS else 0


if __name__ == "__main__":
    sys.exit(main())
