"""YouTube in the browser on this laptop: your saved videos, «уютный вечер», next video, rewind, full screen.

«Сохрани это видео как уютный вечер» — takes the address of the YouTube tab in front (or a link in the clipboard).
«Уютный вечер» / «включи сохранённое видео дождь» — opens it. In a playing video: «следующее видео», «перемотай вперёд
на 30 секунд», «назад на минуту», «на весь экран», «субтитры» — the YouTube keys, pressed in its window.
(«… на телевизоре» stays with the TV.)
"""
from __future__ import annotations

import os
import re
import sys
import time

import core
from core import Ctx, skill

FILE = core.DATA / "saved_videos.json"       # {name: url}
TV = re.compile(r"телев|телик|телек|\bтв\b")
YT = re.compile(r"https?://(?:www\.|m\.)?(?:youtube\.com|youtu\.be)/\S+")


def wp():
    return sys.modules.get("jarvis_plugin_windows_plus")


def yt_window() -> int:
    w = wp()
    return w.find_window(in_title="youtube") if w else 0


def _keys(seq: str, times: int = 1) -> None:
    import keyboard
    for _ in range(times):
        keyboard.send(seq)
        time.sleep(0.05)


def saved() -> dict:
    return core.load_json(FILE, {}) or {}


def current_url() -> str:
    """The address of the YouTube tab in front: Ctrl+L, Ctrl+C in its window. Falls back to a link in the clipboard."""
    pc = sys.modules.get("jarvis_plugin_pc_plus")
    hwnd = yt_window()
    if hwnd and wp().focus(hwnd) and pc:
        _keys("ctrl+l")
        time.sleep(0.15)
        _keys("ctrl+c")
        time.sleep(0.2)
        _keys("esc")
        m = YT.search(pc.clip_get() or "")
        if m:
            return m.group(0)
    m = YT.search((pc.clip_get() if pc else "") or "")
    return m.group(0) if m else ""


@skill("yt.save", title={"ru": "Сохранить видео YouTube под своим названием («уютный вечер»)"},
       patterns={"ru": [r"^(?:джарвис )?(?:сохрани|запомни) (?:это |этот |текущее )?(?:видео|ролик|ютуб) (?:как|под названием) (?P<n>.+)$"]},
       examples={"ru": ["Сохрани это видео как уютный вечер"]}, priority=5)
def yt_save(ctx: Ctx) -> str:
    url = current_url()
    if not url:
        return "Не вижу видео: откройте его на YouTube или скопируйте ссылку и повторите."
    name = ctx.match.group("n").strip().lower()
    data = saved()
    data[name] = url
    core.save_json(FILE, data)
    return f"Сохранил видео «{name}». Скажите «{name}» или «включи сохранённое видео {name}»."


def _open(name: str):
    url = saved().get(name.lower().strip())
    if not url:
        return None
    os.startfile(url)
    return f"Включаю «{name}»."


@skill("yt.cozy", title={"ru": "Уютный вечер: включить своё видео"},
       patterns={"ru": [r"^(?:джарвис )?(?:включи |давай |устрой )?уютный вечер$"]},
       examples={"ru": ["Уютный вечер"]}, priority=5)
def yt_cozy(ctx: Ctx) -> str:
    said = _open("уютный вечер")
    if said:
        return said + " Хорошего вечера."
    return "Видео для уютного вечера ещё нет. Откройте любимое на YouTube и скажите «сохрани это видео как уютный вечер»."


@skill("yt.play_saved", title={"ru": "Включить сохранённое видео"},
       patterns={"ru": [r"^(?:джарвис )?(?:включи|открой|поставь) (?:моё |мое )?сохран[её]нное видео (?P<n>.+)$",
                        r"^(?:джарвис )?(?:какие|мои) сохран[её]нные видео$"]},
       examples={"ru": ["Включи сохранённое видео дождь"]}, priority=5)
def yt_play_saved(ctx: Ctx) -> str:
    name = ctx.match.groupdict().get("n")
    if not name:
        names = list(saved())
        return ("Сохранённые видео: " + ", ".join(f"«{n}»" for n in names) + ".") if names else "Сохранённых видео пока нет."
    return _open(name) or f"Нет сохранённого видео «{name}»."


def _in_video(ctx: Ctx):
    """The YouTube window in front, or None (then the phrase is for someone else: the TV, music)."""
    if TV.search(ctx.norm):
        return None
    hwnd = yt_window()
    if not hwnd or not wp().focus(hwnd):
        return None
    return hwnd


NO_VIDEO = "Не вижу открытого видео на YouTube. Откройте ролик — и повторите."


def _no_video(ctx: Ctx):
    """Команда точно про видео, а окна YouTube нет: честный ответ вместо догадок ИИ (фраза про ТВ идёт дальше)."""
    return None if TV.search(ctx.norm) else NO_VIDEO


@skill("yt.control", title={"ru": "YouTube: следующее видео, на весь экран, субтитры"},
       patterns={"ru": [r"^(?:джарвис )?(?P<a>следующее видео|следующий ролик|дальше видео|предыдущее видео|видео на весь экран|"
                        r"на весь экран|выйди из полного экрана|включи субтитры|выключи субтитры|субтитры)$"]},
       examples={"ru": ["Следующее видео", "Видео на весь экран"]}, priority=4)
def yt_control(ctx: Ctx):
    v = sys.modules.get("jarvis_plugin_video")
    if v and v._alive() and re.search(r"следующ|предыдущ|дальше", ctx.match.group("a")):
        return None                                   # идёт очередь найденных видео: переключает plugins/video.py
    a = ctx.match.group("a")
    if not _in_video(ctx):
        return _no_video(ctx) if re.search(r"видео|субтитр", a) and not re.search(r"следующ|предыдущ|дальше", a) else None
    if "следующ" in a or "дальше" in a:
        _keys("shift+n")
        return "Следующее видео."
    if "предыдущ" in a:
        _keys("shift+p")
        return "Предыдущее."
    if "субтитр" in a:
        _keys("c")
        return ""
    _keys("f")
    return ""


@skill("yt.seek", title={"ru": "YouTube: перемотать вперёд или назад"},
       patterns={"ru": [r"^(?:джарвис )?(?:перемотай|промотай|отмотай|мотай)(?: видео)? (?P<d>вперёд|вперед|назад)(?: на (?P<n>\d+|минуту|полминуты|пару минут) ?(?P<u>секунд\w*|сек|минут\w*|мин)?)?$",
                        r"^(?:джарвис )?(?P<d2>вперёд|вперед|назад) на (?P<n2>\d+) (?P<u2>секунд\w*|минут\w*)$"]},
       examples={"ru": ["Перемотай вперёд на 30 секунд", "Перемотай назад на минуту"]}, priority=4)
def yt_seek(ctx: Ctx):
    if not _in_video(ctx):
        return _no_video(ctx)
    g = ctx.match.groupdict()
    d, n, u = g.get("d") or g.get("d2"), g.get("n") or g.get("n2") or "10", g.get("u") or g.get("u2") or "секунд"
    secs = 60 if n == "минуту" else 30 if n == "полминуты" else 120 if n == "пару минут" else int(n) * (60 if u.startswith("мин") else 1)
    _keys("l" if d.startswith("вперед") or d.startswith("вперёд") else "j", max(1, min(60, round(secs / 10))))
    return ""


core._LONG_OK.update({"yt.save", "yt.seek", "yt.play_saved"})
