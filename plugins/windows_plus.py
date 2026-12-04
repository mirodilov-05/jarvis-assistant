"""Where each program's window goes when a mode opens it: full screen, left or right half, minimised.

core.run_profile_actions takes a snapshot of the windows before it starts a program, then waits (up to 20 s) for a new
window and places it. Voice: «в режим работы добавь Telegram справа», «… Chrome на весь экран».
"""
from __future__ import annotations

import ctypes
import time
from ctypes import wintypes

import core

IS_WIN = hasattr(ctypes, "windll")
u32 = ctypes.windll.user32 if IS_WIN else None
EnumProc = (ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM) if IS_WIN else None)
SW_MAXIMIZE, SW_MINIMIZE, SW_RESTORE = 3, 6, 9


def windows() -> set[int]:
    """Visible top-level windows with a title."""
    out: set[int] = set()
    if not IS_WIN:                      # не Windows: окон нет, маршруты живут, вызовы отдают пустоту
        return out

    def cb(hwnd, _l):
        if u32.IsWindowVisible(hwnd) and u32.GetWindowTextLengthW(hwnd) > 0 and not u32.GetWindow(hwnd, 4):   # no owner
            out.add(int(hwnd))
        return True

    u32.EnumWindows(EnumProc(cb), 0)
    return out


def work_area() -> tuple[int, int, int, int]:
    if not IS_WIN:
        return 0, 0, 1920, 1080
    r = wintypes.RECT()
    u32.SystemParametersInfoW(0x0030, 0, ctypes.byref(r), 0)
    return r.left, r.top, r.right, r.bottom


def place(hwnd: int, where: str) -> None:
    if not IS_WIN:
        return
    if where == "max":
        u32.ShowWindow(hwnd, SW_MAXIMIZE)
    elif where == "min":
        u32.ShowWindow(hwnd, SW_MINIMIZE)
    elif where in ("left", "right"):
        u32.ShowWindow(hwnd, SW_RESTORE)
        left, top, right, bottom = work_area()
        half = (right - left) // 2
        x = left if where == "left" else left + half
        u32.MoveWindow(hwnd, x, top, half, bottom - top, True)


def place_new_window(where: str, before: set[int] | None = None, wait: float = 20.0) -> bool:
    before = windows() if before is None else before
    end = time.time() + wait
    while time.time() < end:
        new = windows() - before
        if new:
            time.sleep(0.8)                  # let it finish opening, or it may restore its own size afterwards
            for hwnd in new:
                place(hwnd, where)
            return True
        time.sleep(0.4)
    core.log.info("no new window to place (%s)", where)
    return False


# ------------------------------------------------------------------ finding and focusing a window

def _exe(hwnd: int) -> str:
    if not IS_WIN:
        return ""
    pid = wintypes.DWORD()
    u32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    k32 = ctypes.windll.kernel32
    h = k32.OpenProcess(0x1000, False, pid.value)
    if not h:
        return ""
    try:
        buf, size = ctypes.create_unicode_buffer(1024), wintypes.DWORD(1024)
        return buf.value.rsplit("\\", 1)[-1].lower() if k32.QueryFullProcessImageNameW(h, 0, buf, ctypes.byref(size)) else ""
    finally:
        k32.CloseHandle(h)


def title(hwnd: int) -> str:
    if not IS_WIN:
        return ""
    n = u32.GetWindowTextLengthW(hwnd)
    buf = ctypes.create_unicode_buffer(n + 1)
    u32.GetWindowTextW(hwnd, buf, n + 1)
    return buf.value


def find_window(exe: str = "", in_title: str = "") -> int:
    """The first visible window of a program (by its .exe) and/or with these words in its title."""
    for hwnd in windows():
        if exe and _exe(hwnd) != exe.lower():
            continue
        if in_title and in_title.lower() not in title(hwnd).lower():
            continue
        return hwnd
    return 0


def focus(hwnd: int) -> bool:
    """Bring a window to the front. Windows lets only the app in front do this, so Alt is tapped first (the usual trick)."""
    if not hwnd:
        return False
    if not IS_WIN:
        return False
    if u32.IsIconic(hwnd):
        u32.ShowWindow(hwnd, SW_RESTORE)
    u32.keybd_event(0x12, 0, 0, 0)
    u32.keybd_event(0x12, 0, 2, 0)
    u32.SetForegroundWindow(hwnd)
    time.sleep(0.15)
    return u32.GetForegroundWindow() == hwnd


def _window_keys(words: list[str]) -> list[str]:
    import re
    common = {"desktop", "app", "application", "launcher", "beta", "the", "for", "windows", "microsoft", "программа", "приложение"}
    return [k for k in (re.sub(r"[^a-zа-я0-9]", "", x) for w in words for x in str(w).lower().split()) if len(k) >= 3 and k not in common]


def find_by_words(words: list[str]) -> int:
    """Окно программы по словам из её имени (exe или заголовок); 0 — такого окна нет."""
    import re
    keys = _window_keys(words)
    if not keys:
        return 0
    for hwnd in windows():
        exe = re.sub(r"\.exe$", "", _exe(hwnd))
        name = (exe + " " + title(hwnd)).lower().replace(" ", "")
        if any(k in name for k in keys) and "jarvis" not in exe:
            return hwnd
    return 0


def bring_to_front(words: list[str], wait: float = 8.0) -> bool:
    """After «открой телеграм»: the program's window, new or already open behind others, is put in front."""
    if not _window_keys(words):
        return False
    end = time.time() + wait
    while time.time() < end:
        hwnd = find_by_words(words)
        if hwnd:
            time.sleep(0.3)
            return focus(hwnd)
        time.sleep(0.4)
    return False
