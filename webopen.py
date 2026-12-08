"""Через какой браузер Джарвис открывает интернет.

Все навыки открывают ссылки через os.startfile(url) или webbrowser.open(url). Windows отдаёт такие ссылки браузеру
по умолчанию (у владельца это Edge), поэтому «найди в интернете…» и «открой ютуб» уходили не туда.
install() перехватывает оба пути в одном месте: ссылки уходят в выбранный браузер (по умолчанию Яндекс Браузер),
а запуск самого Яндекс Браузера, когда он уже открыт, выводит его окно вперёд вместо лишнего нового окна.
Файлы, папки и программы открываются как раньше. Настройка: [browser] preferred = "yandex" | "chrome" | "edge" |
"default" (как в Windows).
"""
from __future__ import annotations

import os
import re
import subprocess
import webbrowser
from pathlib import Path

URL = re.compile(r"^(?:https?://|www\.)", re.I)
EXES = {"yandex": "browser.exe", "chrome": "chrome.exe", "edge": "msedge.exe"}
NAMES = {"yandex": "Яндекс Браузер", "chrome": "Google Chrome", "edge": "Microsoft Edge", "default": "браузер Windows"}
IN_NAMES = {"yandex": "в Яндекс Браузере", "chrome": "в Google Chrome", "edge": "в Microsoft Edge", "default": "в браузере Windows"}
_STATE: dict = {"installed": False, "real_startfile": None}


def find_exe(name: str) -> str | None:
    la, pf, pf86 = os.environ.get("LOCALAPPDATA", ""), os.environ.get("ProgramFiles", ""), os.environ.get("ProgramFiles(x86)", "")
    candidates = {
        "yandex": [Path(la) / "Yandex/YandexBrowser/Application/browser.exe", Path(pf) / "Yandex/YandexBrowser/Application/browser.exe"],
        "chrome": [Path(pf) / "Google/Chrome/Application/chrome.exe", Path(pf86) / "Google/Chrome/Application/chrome.exe",
                   Path(la) / "Google/Chrome/Application/chrome.exe"],
        "edge": [Path(pf86) / "Microsoft/Edge/Application/msedge.exe", Path(pf) / "Microsoft/Edge/Application/msedge.exe"],
    }.get(name, [])
    return next((str(p) for p in candidates if p.is_file()), None)


def preferred() -> str:
    import core
    return str(core.setting("browser", "preferred", "yandex") or "yandex").lower()


def browser_exe() -> str | None:
    """Путь к выбранному браузеру или None (тогда — как в Windows)."""
    p = preferred()
    return None if p == "default" else find_exe(p)


def _running_window(exe_name: str) -> int:
    try:
        from nova.ports import RealPorts
        return RealPorts().visible_window_of_exe(exe_name)
    except Exception:  # noqa: BLE001
        return 0


def _focus(hwnd: int) -> None:
    import sys
    wp = sys.modules.get("jarvis_plugin_windows_plus")
    if wp:
        wp.focus(hwnd)


def open_url(url: str) -> bool:
    """Открыть ссылку в выбранном браузере (новая вкладка, если он уже открыт). False — браузера нет."""
    exe = browser_exe()
    if not exe:
        return False
    if url.lower().startswith("www."):
        url = "https://" + url
    subprocess.Popen([exe, url], close_fds=True)            # noqa: S603 — путь из Program Files / LOCALAPPDATA
    return True


def open_browser(exe: str) -> None:
    """«Открой яндекс»: уже открыт — окно вперёд; нет — запустить."""
    hwnd = _running_window(Path(exe).name.lower())
    if hwnd:
        _focus(hwnd)
        return
    _STATE["real_startfile"](exe)


def _startfile(path, *args, **kw):
    real = _STATE["real_startfile"]
    s = os.fspath(path) if isinstance(path, (str, os.PathLike)) else ""
    if s and not args and URL.match(s) and open_url(s):
        return None
    if s and not args and s.lower().endswith(tuple(EXES.values())) and Path(s).is_file():
        return open_browser(s)
    return real(path, *args, **kw)


class _Preferred(webbrowser.BaseBrowser):
    def open(self, url, new=0, autoraise=True):
        if not open_url(url):
            _STATE["real_startfile"](url)          # «как в Windows»
        return True


def install() -> None:
    """Включить: один раз при старте настоящего Джарвиса (тесты вызывают сами, с подменами)."""
    if _STATE["installed"]:
        return
    _STATE["real_startfile"] = os.startfile
    os.startfile = _startfile
    webbrowser.register("jarvis-preferred", None, _Preferred("jarvis-preferred"), preferred=True)
    _STATE["installed"] = True


def uninstall() -> None:
    if _STATE["installed"]:
        os.startfile = _STATE["real_startfile"]
        _STATE["installed"] = False
