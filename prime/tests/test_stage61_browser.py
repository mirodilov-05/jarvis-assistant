"""Stage 61: интернет открывается в основном браузере Джарвиса (по умолчанию — Яндекс Браузер).

Ни один браузер не запускается: подменены subprocess.Popen, «настоящий» os.startfile и поиск окна.
"""
import os
import subprocess
import sys
import webbrowser
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "prime" / "tests"))

FAILS: list[str] = []
YA = r"C:\Users\me\AppData\Local\Yandex\YandexBrowser\Application\browser.exe"


def check(name, ok, detail=""):
    print(("OK   " if ok else "FAIL ") + name + (f" — {detail}" if detail and not ok else ""))
    if not ok:
        FAILS.append(name)


def test_links_go_to_yandex():
    import test_stage36_wayvel_plus as s36
    s36.setup()
    import core
    import webopen
    started, real, focused = [], [], []
    core.CONFIG.setdefault("browser", {})["preferred"] = "yandex"
    with mock.patch.object(os, "startfile", lambda p, *a, **k: real.append(str(p)), create=True), \
            mock.patch.object(subprocess, "Popen", lambda args, **k: started.append(list(args))), \
            mock.patch.object(webopen, "find_exe", lambda n: YA if n == "yandex" else None), \
            mock.patch.object(webopen, "_focus", lambda h: focused.append(h)), \
            mock.patch.object(Path, "is_file", lambda self: str(self) == YA):
        webopen.install()
        try:
            os.startfile("https://www.youtube.com")
            check("ссылка через os.startfile → Яндекс Браузер", started[-1] == [YA, "https://www.youtube.com"] and not real, str(started))
            webbrowser.open("https://ya.ru/search/?text=плов")
            check("webbrowser.open → Яндекс Браузер", started[-1] == [YA, "https://ya.ru/search/?text=плов"], str(started[-1:]))
            os.startfile("www.kun.uz")
            check("www.-адрес получает https://", started[-1] == [YA, "https://www.kun.uz"])
            os.startfile(r"C:\Users\me\Downloads")
            check("папки и файлы открываются как раньше", real[-1] == r"C:\Users\me\Downloads")
            with mock.patch.object(webopen, "_running_window", return_value=4242):
                os.startfile(YA)
            check("«открой яндекс», браузер уже открыт → окно вперёд, без нового окна", focused == [4242] and real[-1] != YA)
            with mock.patch.object(webopen, "_running_window", return_value=0):
                os.startfile(YA)
            check("браузер не открыт → запускается", real[-1] == YA)
            core.CONFIG["browser"]["preferred"] = "default"
            n = len(started)
            os.startfile("https://github.com")
            check("preferred = default → как в Windows", len(started) == n and real[-1] == "https://github.com")
            core.CONFIG["browser"]["preferred"] = "yandex"
            # маршрут: «Открой яндекс» — это программа, а не ya.ru в Edge
            bp = sys.modules["jarvis_plugin_browser_pref"]
            bp.apply()
            apps = sys.modules["jarvis_plugin_apps"]
            check("«яндекс» в списке = Яндекс Браузер", apps.SITES["яндекс"] == YA and apps.SITES["яндекс браузер"] == YA)
            for phrase, want in (("Сделай хром основным браузером", "Google Chrome не нашёл"),
                                 ("Открывай ссылки в яндексе", "в Яндекс Браузере"), ("Какой браузер основной", "в Яндекс Браузере")):
                with mock.patch.object(core, "save_setting", lambda *a: None):
                    r = core.route(phrase, "ru", "текст", core.CONFIG)
                check(f"«{phrase}» → {want}", want in r and core.LAST_ACTION.get("skill", "").startswith("browser."), r)
        finally:
            webopen.uninstall()


if __name__ == "__main__":
    test_links_go_to_yandex()
    print("\nИТОГ:", "всё прошло" if not FAILS else f"провалов: {len(FAILS)}")
    sys.exit(1 if FAILS else 0)
