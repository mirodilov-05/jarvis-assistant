"""Не путать обычные программы с играми (13.12: развёрнутый на весь экран WhatsApp — «WhatsApp.Root.exe» — включил
игровой режим: Джарвис притих, сфера и подсказки пропали).

assistant.py считает игрой любую программу на весь экран, кроме списка _NOT_GAMES. Этот плагин при запуске добавляет
в тот список мессенджеры, офис, редакторы, плееры и браузеры, а также имена из настройки
[performance] not_game_exes = ["myapp.exe"]. Настоящие игры (Steam, Epic, Riot, XboxGames…) и [performance] game_exes
определяются как раньше.
"""
import sys

import core

NON_GAMES = {
    # мессенджеры и созвоны
    "whatsapp.root.exe", "whatsapp.exe", "telegram.exe", "ayugram.exe", "discord.exe", "slack.exe", "teams.exe",
    "ms-teams.exe", "zoom.exe", "skype.exe", "viber.exe", "signal.exe",
    # офис и документы
    "winword.exe", "excel.exe", "powerpnt.exe", "onenote.exe", "outlook.exe", "olk.exe", "acrobat.exe", "acrord32.exe",
    "sumatrapdf.exe", "foxitpdfreader.exe", "notion.exe", "obsidian.exe", "figma.exe",
    # разработка и терминалы
    "cursor.exe", "pycharm64.exe", "idea64.exe", "windowsterminal.exe", "wt.exe", "cmd.exe", "powershell.exe", "pwsh.exe",
    "notepad.exe", "notepad++.exe", "devenv.exe",
    # браузеры, плееры, музыка, фото
    "vivaldi.exe", "brave.exe", "arc.exe", "yandex.exe", "mpv.exe", "wmplayer.exe", "spotify.exe", "яндекс музыка.exe",
    "yandexmusic.exe", "music.ui.exe", "photos.exe", "mspaint.exe", "obs64.exe", "netflix.exe",
}


def non_games() -> set[str]:
    extra = {str(x).lower() for x in (core.setting("performance", "not_game_exes", []) or [])}
    return NON_GAMES | extra


def extend(main_module) -> int:
    """Добавить исключения в _NOT_GAMES запущенного Джарвиса. -> сколько добавлено (0 — это не Джарвис или уже есть)."""
    target = getattr(main_module, "_NOT_GAMES", None)
    if not isinstance(target, set):
        return 0
    before = len(target)
    target.update(non_games())
    return len(target) - before


added = extend(sys.modules.get("__main__"))
if added:
    core.log.info("game guard: %d programs are never games", added)
