"""Адаптеры операционной системы (Jarvis 2.0, фаза 12): общая логика не зовёт ctypes / pycaw / keyboard напрямую.

get() — адаптер текущей ОС. Windows реализован полностью (то, что уже работало в плагинах); macOS и Linux —
настоящие реализации там, где есть стандартный способ (open / xdg-open, playerctl, osascript, amixer / pactl),
а где нет — честное NotSupported с причиной, а не тихий успех. Android и iOS — только через облачную часть
(команды в Telegram / веб-панель), локального адаптера у них нет.

Новые плагины пишутся через этот слой; старые переводятся по мере правок (см. docs/JARVIS_2_0_PHASES.md).
"""
from __future__ import annotations

import os
import shutil
import subprocess
import sys


class NotSupported(RuntimeError):
    """Эта ОС не умеет действие — сообщить владельцу, а не делать вид, что получилось."""


class Adapter:
    name = "base"

    def browser_exes(self) -> set[str]:
        return set()

    def open_url(self, url: str) -> None:
        raise NotSupported(f"{self.name}: открыть адрес нечем")

    def open_path(self, path: str) -> None:
        raise NotSupported(f"{self.name}: открыть файл нечем")

    def media_key(self, kind: str) -> None:
        """kind: play_pause | next | previous."""
        raise NotSupported(f"{self.name}: медиа-клавиши недоступны")

    def system_volume(self, delta: float) -> None:
        raise NotSupported(f"{self.name}: системная громкость недоступна")

    def capabilities(self) -> dict:
        """Что эта ОС умеет: метод переопределён у адаптера (базовый только говорит NotSupported)."""
        return {k: getattr(type(self), k) is not getattr(Adapter, k) for k in ("open_url", "open_path", "media_key", "system_volume")}


class Windows(Adapter):
    name = "windows"

    def browser_exes(self) -> set[str]:
        return {"chrome.exe", "msedge.exe", "browser.exe", "firefox.exe", "opera.exe", "brave.exe", "vivaldi.exe", "yandex.exe"}

    def open_url(self, url: str) -> None:
        os.startfile(url)  # noqa: S606 — так же, как во всех навыках

    def open_path(self, path: str) -> None:
        os.startfile(path)  # noqa: S606

    def media_key(self, kind: str) -> None:
        import keyboard
        keyboard.send({"play_pause": "play/pause media", "next": "next track", "previous": "previous track"}[kind])

    def system_volume(self, delta: float) -> None:
        import keyboard
        key = "volume up" if delta > 0 else "volume down"
        for _ in range(max(1, int(abs(delta) * 50))):        # одна клавиша = 2 %
            keyboard.send(key)


class MacOS(Adapter):
    name = "macos"

    def browser_exes(self) -> set[str]:
        return {"Google Chrome", "Safari", "Firefox", "Yandex", "Microsoft Edge"}

    def open_url(self, url: str) -> None:
        subprocess.run(["open", url], check=True, timeout=10)

    def open_path(self, path: str) -> None:
        subprocess.run(["open", path], check=True, timeout=10)

    def media_key(self, kind: str) -> None:
        cmd = {"play_pause": "playpause", "next": "next track", "previous": "previous track"}[kind]
        subprocess.run(["osascript", "-e", f'tell application "Music" to {cmd}'], check=True, timeout=10)

    def system_volume(self, delta: float) -> None:
        step = int(delta * 100)
        subprocess.run(["osascript", "-e", f"set volume output volume ((output volume of (get volume settings)) + {step})"],
                       check=True, timeout=10)


class Linux(Adapter):
    name = "linux"

    def browser_exes(self) -> set[str]:
        return {"chrome", "chromium", "firefox", "yandex_browser", "brave", "opera"}

    def open_url(self, url: str) -> None:
        if not shutil.which("xdg-open"):
            raise NotSupported("linux: нет xdg-open")
        subprocess.run(["xdg-open", url], check=True, timeout=10)

    def open_path(self, path: str) -> None:
        self.open_url(path)

    def media_key(self, kind: str) -> None:
        if not shutil.which("playerctl"):
            raise NotSupported("linux: нет playerctl (sudo apt install playerctl)")
        subprocess.run(["playerctl", {"play_pause": "play-pause", "next": "next", "previous": "previous"}[kind]],
                       check=True, timeout=10)

    def system_volume(self, delta: float) -> None:
        sign = "+" if delta > 0 else "-"
        if shutil.which("pactl"):
            subprocess.run(["pactl", "set-sink-volume", "@DEFAULT_SINK@", f"{sign}{int(abs(delta) * 100)}%"], check=True, timeout=10)
        elif shutil.which("amixer"):
            subprocess.run(["amixer", "set", "Master", f"{int(abs(delta) * 100)}%{sign}"], check=True, timeout=10)
        else:
            raise NotSupported("linux: нет pactl / amixer")


_ADAPTER: Adapter | None = None


def detect(platform: str | None = None) -> Adapter:
    p = platform or sys.platform
    if p.startswith("win"):
        return Windows()
    if p == "darwin":
        return MacOS()
    if p.startswith("linux"):
        return Linux()
    return Adapter()


def get() -> Adapter:
    global _ADAPTER
    if _ADAPTER is None:
        _ADAPTER = detect()
    return _ADAPTER


def use(adapter: Adapter | None) -> None:
    global _ADAPTER
    _ADAPTER = adapter
