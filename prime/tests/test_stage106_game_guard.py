"""Stage 106: развёрнутый WhatsApp (WhatsApp.Root.exe), Word, Discord… — не игра; настоящие игры — игра, как раньше.

Проверяется на копии логики assistant._is_game (assistant.py в тестах не запускается): список исключений, который
плагин game_guard добавляет в _NOT_GAMES, и настройка [performance] not_game_exes.
"""
import os
import sys
import types
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "prime" / "tests"))

import skill_sweep  # noqa: E402,F401
import core  # noqa: E402

FAILS: list[str] = []


def check(name, ok, detail=""):
    print(("OK   " if ok else "FAIL ") + name + (f" — {detail}" if detail and not ok else ""), flush=True)
    if not ok:
        FAILS.append(name)


def fake_main():
    """Те же правила, что assistant._is_game (fullscreen_is_game = true по умолчанию)."""
    m = types.ModuleType("fake_assistant")
    m._NOT_GAMES = {"explorer.exe", "chrome.exe", "telegram.exe", "whatsapp.exe", "code.exe", "claude.exe"}

    def _is_game(path, fullscreen):
        low = path.lower()
        exe = os.path.basename(low)
        if not low or exe in m._NOT_GAMES or "\\windows\\" in low:
            return False
        if any(k in low for k in ("\\steamapps\\common\\", "\\epic games\\", "\\riot games\\", "\\games\\")):
            return True
        return fullscreen
    m._is_game = _is_game
    return m


def main():
    core.load_plugins()
    gg = sys.modules["jarvis_plugin_game_guard"]
    m = fake_main()
    wa = r"C:\Program Files\WindowsApps\5319275A.WhatsAppDesktop_2.2549\WhatsApp.Root.exe"
    check("до исправления: развёрнутый WhatsApp считался игрой (как 13.12)", m._is_game(wa, True))
    n = gg.extend(m)
    check("плагин добавил исключения", n > 30, n)
    apps = [wa, r"C:\Program Files\Microsoft Office\root\Office16\WINWORD.EXE", r"C:\Users\u\AppData\Local\Discord\app-1\Discord.exe",
            r"C:\Program Files\Zoom\bin\Zoom.exe", r"C:\Users\u\AppData\Roaming\Spotify\Spotify.exe"]
    check("WhatsApp, Word, Discord, Zoom, Spotify на весь экран — не игра", not any(m._is_game(a, True) for a in apps),
          [a for a in apps if m._is_game(a, True)])
    games = [r"D:\SteamLibrary\steamapps\common\Counter-Strike Global Offensive\game\bin\win64\cs2.exe",
             r"C:\Riot Games\VALORANT\live\VALORANT.exe", r"C:\Games\Minecraft\minecraft.exe"]
    check("настоящие игры — по-прежнему игра", all(m._is_game(g, True) for g in games))
    check("незнакомая программа на весь экран — как раньше (игра)", m._is_game(r"C:\Tools\SomeGame\someunknown.exe", True))
    with mock.patch.object(core, "setting", lambda sec, key, default=None: ["myeditor.exe"] if (sec, key) == ("performance", "not_game_exes") else default):
        m2 = fake_main()
        gg.extend(m2)
        check("[performance] not_game_exes тоже учитывается", not m2._is_game(r"C:\Apps\MyEditor.exe", True))
    check("в тестах и не в Джарвисе ничего не ломает", gg.extend(types.ModuleType("x")) == 0)
    print("stage 106:", "FAIL" if FAILS else "OK")
    sys.exit(1 if FAILS else 0)


if __name__ == "__main__":
    main()
