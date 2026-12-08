"""The only place where Nova touches Windows. Tests use FakePorts; nothing else in nova imports a WinAPI module.

RealPorts reuses the proven lookups of the old plugins (shortcuts, sites, commands, the program catalog with Russian
names) but only their exact or near-exact matches: a name Nova is not sure about is left to the old path.
"""
from __future__ import annotations

import os
import re
import subprocess
import sys
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

NO_WINDOW = 0x08000000
BROWSERS = {"browser.exe", "chrome.exe", "msedge.exe", "firefox.exe", "opera.exe", "brave.exe", "yandex.exe"}
# Never closed by voice: the Windows shell and Jarvis himself
PROTECTED = {"explorer.exe", "dwm.exe", "winlogon.exe", "csrss.exe", "svchost.exe", "lsass.exe", "services.exe",
             "python.exe", "pythonw.exe", "system", "smss.exe", "wininit.exe", "textinputhost.exe"}


@dataclass
class Target:
    kind: str                 # app | site | folder | settings
    label: str                # what Jarvis says: «Telegram», «Загрузки»
    launch: str               # path, URL or shell: URI
    words: list[str] = field(default_factory=list)    # how its window is recognised


def _kind(launch: str) -> str:
    if launch.startswith(("http://", "https://")):
        return "site"
    if launch.startswith("ms-settings:"):
        return "settings"
    if launch.startswith("shell:") or (len(launch) > 2 and Path(launch).is_dir()):
        return "folder"
    return "app"


class RealPorts:
    def _plugin(self, name: str):
        return sys.modules.get(f"jarvis_plugin_{name}")

    # ---- programs -------------------------------------------------------------------------------------------
    def find_target(self, name: str) -> Optional[Target]:
        apps = self._plugin("apps")
        n = name.strip().lower()
        if not n or not apps:
            return None
        custom = apps.shortcuts()
        for table in (custom, apps.SITES, apps.COMMANDS):
            if n in table:
                launch = table[n]
                return Target(_kind(launch), name.strip(), launch, [n, Path(launch).stem] if _kind(launch) == "app" else [n])
        if re.match(r"^[\w.-]+\.(ru|com|org|net|io|uz|ai|tv)$", n):
            return Target("site", n, "https://" + n, [n])
        finder = self._plugin("appfinder")
        hit = finder.find(n, use_brain=False) if finder else None
        if hit:
            return Target("app", hit[0], hit[1], [hit[0], Path(str(hit[1])).stem, n])
        alias = apps.ALIASES.get(n, n)
        idx = apps.app_index()
        if alias in idx:                       # exact name in the Start menu; fuzzy guesses stay with the old path
            return Target("app", alias, idx[alias], [alias, n])
        return None

    def launch(self, t: Target) -> None:
        os.startfile(t.launch)                 # noqa: S606 — the target comes from the owner's own catalogs

    def windows(self) -> set[int]:
        wp = self._plugin("windows_plus")
        return wp.windows() if wp else set()

    def window_of(self, words: list[str]) -> int:
        """Окно на экране по словам имени (exe или заголовок); фоновые «спрятанные» окна Store-приложений не в счёт."""
        wp = self._plugin("windows_plus")
        if not wp:
            return 0
        keys = wp._window_keys(words)
        for h in wp.windows() if keys else ():
            exe = re.sub(r"\.exe$", "", wp._exe(h))
            name = (exe + " " + wp.title(h)).lower().replace(" ", "")
            if "jarvis" not in exe and any(k in name for k in keys) and self.window_alive(h):
                return h
        return 0

    def exe_of(self, hwnd: int) -> str:
        wp = self._plugin("windows_plus")
        return wp._exe(hwnd) if wp and hwnd else ""

    def foreground_exe(self) -> str:
        try:
            import ctypes
            return self.exe_of(int(ctypes.windll.user32.GetForegroundWindow() or 0))
        except Exception:  # noqa: BLE001 — not Windows
            return ""

    def front(self, hwnd: int) -> None:
        wp = self._plugin("windows_plus")
        if wp and hwnd:
            wp.focus(hwnd)

    def processes(self) -> set[str]:
        import psutil
        out = set()
        for p in psutil.process_iter(["name"]):
            if p.info.get("name"):
                out.add(p.info["name"].lower())
        return out

    def running_exe(self, name: str) -> Optional[str]:
        apps = self._plugin("apps")
        n = name.strip().lower()
        procs = self.processes()
        exe = apps.PROCESS_ALIASES.get(n) if apps else None
        if exe and exe in procs:
            return exe
        if apps:
            key = n.translate(apps._TRANSLIT).replace(" ", "")
            hit = next((p for p in sorted(procs) if key and p.startswith(key)), None)
            if hit:
                return hit
        finder = self._plugin("appfinder")
        return finder.find_running(n) if finder else None

    def close(self, exe: str) -> None:
        # without /F: the program gets a normal «close», so it can ask to save unsaved work
        subprocess.run(["taskkill", "/IM", exe], capture_output=True, creationflags=NO_WINDOW, timeout=15)

    def visible_window_of_exe(self, exe: str) -> int:
        wp = self._plugin("windows_plus")
        return next((h for h in (wp.windows() if wp else ()) if self.window_alive(h) and wp._exe(h) == exe), 0)

    def windows_for(self, exe: str, words: list[str]) -> list[int]:
        """Окна программы на экране: её собственные и рамки Store-приложений (ApplicationFrameHost) с её именем."""
        wp = self._plugin("windows_plus")
        if not wp:
            return []
        keys = wp._window_keys(words)
        out = []
        for h in wp.windows():
            if not self.window_alive(h):
                continue
            e = wp._exe(h)
            if e == exe or (e == "applicationframehost.exe" and keys
                            and any(k in wp.title(h).lower().replace(" ", "") for k in keys)):
                out.append(h)
        return out

    def close_windows(self, hwnds: list[int]) -> None:
        """Как кнопка ×: программа сама решает, спросить ли о сохранении."""
        import ctypes
        for h in hwnds:
            ctypes.windll.user32.PostMessageW(h, 0x0010, 0, 0)       # WM_CLOSE

    def window_alive(self, hwnd: int) -> bool:
        """Окно есть и видно: не закрыто, не скрыто и не «спрятано» Windows (cloaked — фоновое Store-приложение)."""
        import ctypes
        u = ctypes.windll.user32
        if not (u.IsWindow(hwnd) and u.IsWindowVisible(hwnd)):
            return False
        cloaked = ctypes.c_int(0)
        ctypes.windll.dwmapi.DwmGetWindowAttribute(hwnd, 14, ctypes.byref(cloaked), 4)     # DWMWA_CLOAKED
        return not cloaked.value

    # ---- sound ------------------------------------------------------------------------------------------------
    def volume(self) -> Optional[tuple[int, bool]]:
        try:
            import hud_data
            hud_data._com()
            _, vol = hud_data._volume_iface()
            return round(vol.GetMasterVolumeLevelScalar() * 100), bool(vol.GetMute())
        except Exception:  # noqa: BLE001 — no audio device or no pycaw: the caller says «не могу проверить»
            return None

    def set_volume(self, level: int) -> None:
        import hud_data
        hud_data._com()
        _, vol = hud_data._volume_iface()
        vol.SetMasterVolumeLevelScalar(max(0, min(100, level)) / 100, None)

    def set_mute(self, on: bool) -> None:
        import hud_data
        hud_data._com()
        _, vol = hud_data._volume_iface()
        vol.SetMute(1 if on else 0, None)

    def press(self, key: str, times: int = 1) -> None:
        import keyboard
        for _ in range(times):
            keyboard.send(key)
            time.sleep(0.03)

    # ---- reminders (data/reminders.json of the reminders plugin: its scheduler fires them) ------------------------
    def add_reminder(self, at: str, text: str, kind: str) -> None:
        import datetime as dt
        self._plugin("reminders")._add(dt.datetime.fromisoformat(at), text, "ru", kind)

    def reminders(self) -> list[dict]:
        import core
        rem = self._plugin("reminders")
        return list(core.load_json(rem.FILE, [])) if rem else []

    def now(self):
        import core
        return core.now()

    # ---- time -------------------------------------------------------------------------------------------------
    def sleep(self, secs: float) -> None:
        time.sleep(secs)

    def clock(self) -> float:
        return time.monotonic()


class FakePorts:
    """A small fake Windows for tests: programs, windows, processes and a speaker. Records every action."""

    def __init__(self, catalog: dict[str, Target] | None = None, procs: set[str] | None = None,
                 volume: Optional[tuple[int, bool]] = (30, False)):
        self.catalog = catalog or {}
        self.procs = set(procs or ())
        self.wins: dict[int, tuple[str, str]] = {}        # hwnd -> (exe, title)
        self.vol = volume
        self.actions: list[tuple] = []
        self.t = 0.0
        self.fg = 0
        self.opens_window = True            # a launched program shows a window
        self.window_delay = 0.0             # … after this many seconds
        self.close_works = True             # the program obeys «close»
        self.keeps_tray = set()             # exe that stay in the tray after close
        self.volume_sticks = True           # set_volume really changes the volume
        self.rem: list[dict] = []
        self.reminders_stick = True         # the reminder file accepts the write
        self._pending: list[tuple[float, Target]] = []
        self._next = 100

    def add_window(self, exe: str, title: str) -> int:
        self._next += 1
        self.wins[self._next] = (exe, title)
        self.procs.add(exe)
        self.fg = self._next
        return self._next

    def _tick(self) -> None:
        for at, t in list(self._pending):
            if self.t >= at:
                self._pending.remove((at, t))
                exe = Path(t.launch).name.lower() if t.kind == "app" else ("chrome.exe" if t.kind == "site" else "explorer.exe")
                self.add_window(exe, t.label)

    def find_target(self, name):
        return self.catalog.get(name.strip().lower())

    def launch(self, t):
        self.actions.append(("launch", t.label))
        if self.opens_window:
            self._pending.append((self.t + self.window_delay, t))
            self._tick()

    def windows(self):
        self._tick()
        return set(self.wins)

    def window_of(self, words):
        self._tick()
        keys = [w.lower().replace(" ", "") for w in words if len(w) >= 3]
        for h, (exe, title) in self.wins.items():
            name = (exe.replace(".exe", "") + title).lower().replace(" ", "")
            if any(k in name for k in keys):
                return h
        return 0

    def exe_of(self, hwnd):
        return self.wins.get(hwnd, ("", ""))[0]

    def foreground_exe(self):
        self._tick()
        return self.exe_of(self.fg)

    def front(self, hwnd):
        self.actions.append(("front", hwnd))
        self.fg = hwnd

    def processes(self):
        self._tick()
        return set(self.procs)

    def running_exe(self, name):
        n = name.strip().lower()
        for p in sorted(self.procs):
            if p.startswith(n) or any(t.label.lower() == n and Path(t.launch).name.lower() == p for t in self.catalog.values()):
                return p
        return None

    def close(self, exe):
        self.actions.append(("close", exe))
        if not self.close_works:
            return
        for h in [h for h, (e, _) in self.wins.items() if e == exe]:
            del self.wins[h]
        if exe not in self.keeps_tray:
            self.procs.discard(exe)

    def visible_window_of_exe(self, exe):
        return next((h for h, (e, _) in self.wins.items() if e == exe), 0)

    def windows_for(self, exe, words):
        keys = [w.lower().replace(" ", "") for w in words if len(w) >= 3]
        return [h for h, (e, t) in self.wins.items()
                if e == exe or (e == "applicationframehost.exe" and any(k in t.lower().replace(" ", "") for k in keys))]

    def close_windows(self, hwnds):
        self.actions.append(("close_windows", tuple(hwnds)))
        if not self.close_works:
            return
        exes = {self.wins[h][0] for h in hwnds if h in self.wins}
        for h in hwnds:
            self.wins.pop(h, None)
        for e in exes:                                   # last window closed: an ordinary program exits
            if not any(x == e for x, _ in self.wins.values()) and e not in self.keeps_tray and e != "applicationframehost.exe":
                self.procs.discard(e)

    def window_alive(self, hwnd):
        return hwnd in self.wins

    def volume(self):
        return self.vol

    def set_volume(self, level):
        self.actions.append(("volume", level))
        if self.vol is not None and self.volume_sticks:
            self.vol = (max(0, min(100, level)), self.vol[1])

    def set_mute(self, on):
        self.actions.append(("mute", on))
        if self.vol is not None and self.volume_sticks:
            self.vol = (self.vol[0], on)

    def press(self, key, times=1):
        self.actions.append(("press", key, times))

    def add_reminder(self, at, text, kind):
        self.actions.append(("reminder", at, text, kind))
        if self.reminders_stick:
            self.rem.append({"at": at, "text": text, "lang": "ru", "kind": kind})

    def reminders(self):
        return list(self.rem)

    def now(self):
        import datetime as dt
        return dt.datetime(2026, 12, 6, 12, 0, 0) + dt.timedelta(seconds=self.t)

    def sleep(self, secs):
        self.t += secs
        self._tick()

    def clock(self):
        return self.t


_ports = None


def get():
    global _ports
    if _ports is None:
        _ports = RealPorts()
    return _ports


def use(p) -> None:
    global _ports
    _ports = p
