"""Тихий фон: пока идёт игра, Джарвис почти ничего не тратит — и всё возвращается само, когда игра закрыта.

Игровой режим (assistant.py, game_watcher) уже выгружает локальный ИИ и молчит. Здесь — остальное:
- окно Джарвиса, мост WhatsApp и прочие его процессы получают самый низкий приоритет процессора (игра всегда первая);
- мост WhatsApp, который ни к чему не подключён (ждёт QR-код), выключается до конца игры: не ходит в сеть;
- окно Джарвиса само перестаёт рисовать сферу и опрашивать видеокарту (web/jv.js и web/v2/v2.js слушают событие game).
Голосовые команды в игре работают как раньше: сам Джарвис не замедляется.

Плюс: окно Джарвиса, развёрнутое на весь экран, больше не принимается за игру (было «Game mode ON pythonw.exe»).
"""
from __future__ import annotations

import os
import sys
import threading

import core

IDLE, BELOW_NORMAL = 0x40, 0x4000
NOT_GAMES = {"pythonw.exe", "python.exe", "msedgewebview2.exe", "node.exe", "windowsterminal.exe", "powershell.exe",
             "cmd.exe", "taskmgr.exe",
             # системные окна во весь экран — не игры (было «Game mode ON SnippingTool.exe» при снимке экрана)
             "snippingtool.exe", "screenclippinghost.exe", "screensketch.exe", "photos.exe", "microsoft.photos.exe",
             "video.ui.exe", "microsoft.media.player.exe", "magnify.exe", "screenrecorder.exe", "gamebar.exe",
             "gamebarftserver.exe", "msteams.exe", "ms-teams.exe", "zoom.exe", "obs64.exe", "sharex.exe", "lightshot.exe"}
STATE: dict = {"on": False, "prio": {}, "wa_paused": False}
_lock = threading.Lock()


def _children():
    import psutil
    try:
        return psutil.Process(os.getpid()).children(recursive=True)
    except Exception:  # noqa: BLE001
        return []


def _set_priority(proc, cls: int) -> None:
    try:
        proc.nice(cls)
    except Exception:  # noqa: BLE001 — процесс уже закрыт или чужой
        pass


def lower() -> int:
    """Все процессы, запущенные Джарвисом (окно, его браузерный движок, мост WhatsApp), — на самый низкий приоритет."""
    n = 0
    for p in _children():
        try:
            if p.pid not in STATE["prio"]:
                STATE["prio"][p.pid] = p.nice()
            if p.nice() != IDLE:
                _set_priority(p, IDLE)
                n += 1
        except Exception:  # noqa: BLE001
            continue
    return n


def restore() -> None:
    import psutil
    for pid, cls in list(STATE["prio"].items()):
        try:
            _set_priority(psutil.Process(pid), cls)
        except Exception:  # noqa: BLE001
            pass
    STATE["prio"].clear()


def _whatsapp():
    return sys.modules.get("jarvis_plugin_whatsapp")


def game_on() -> None:
    with _lock:
        if STATE["on"]:
            return
        STATE["on"] = True
        wa = _whatsapp()
        try:
            STATE["wa_paused"] = bool(wa and wa.pause_bridge())
        except Exception:  # noqa: BLE001
            core.log.exception("quiet: whatsapp")
        n = lower()
        core.log.info("Тихий фон: игра — %d процессов Джарвиса на низком приоритете%s", n,
                      ", WhatsApp-мост на паузе" if STATE["wa_paused"] else "")


def game_off() -> None:
    with _lock:
        if not STATE["on"]:
            return
        STATE["on"] = False
        restore()
        if STATE["wa_paused"]:
            STATE["wa_paused"] = False
            wa = _whatsapp()
            try:
                if wa and wa.enabled():
                    wa.start_bridge()
            except Exception:  # noqa: BLE001
                core.log.exception("quiet: whatsapp")
        core.log.info("Тихий фон: игра закончилась — всё как было")


def _on_event(ev: dict) -> None:
    if ev.get("type") != "game":
        return
    threading.Thread(target=game_on if ev.get("on") else game_off, daemon=True, name="quiet-games").start()


def _teach_game_detector() -> None:
    """Окно Джарвиса, терминал и т. п. на весь экран — не игра."""
    main = sys.modules.get("__main__")
    games = getattr(main, "_NOT_GAMES", None)
    if isinstance(games, set):
        games.update(NOT_GAMES)


core.subscribe(_on_event)
_teach_game_detector()


@core.on_start
def _already_playing() -> None:
    """Джарвис запущен, когда игра уже открыта: событие game не придёт — включиться сразу."""
    if core.CONFIG.get("_game_mode"):
        game_on()
