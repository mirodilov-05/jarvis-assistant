"""Настоящие операции Windows для сценариев cognition.action_verifier (открыть чат, включить воспроизведение).

Всё, что можно проверить, проверяется через Windows UI Automation (список чатов Telegram, заголовок окна) и аудио-сессии
Windows (идёт ли звук). Модуль не знает про core: окна, буфер обмена и клавиши берутся из плагинов через sys.modules,
поэтому его можно импортировать где угодно, а в тестах подменять целиком.
"""

from __future__ import annotations

import os
import re
import sys
import time
from typing import Optional

ZW = re.compile(r"[‎‏‪-‮⁦-⁩]")
_TYPE_WORDS = {"bot", "group", "channel", "supergroup", "secret chat", "бот", "группа", "канал"}


def _wp():
    return sys.modules.get("jarvis_plugin_windows_plus")


def _pc():
    return sys.modules.get("jarvis_plugin_pc_plus")


def keys(seq: str) -> None:
    import keyboard
    keyboard.send(seq)


def paste(text: str) -> None:
    p = _pc()
    if p and p.clip_set(text):
        time.sleep(0.05)
        keys("ctrl+v")
    else:
        import keyboard
        keyboard.write(text)


def window_title(hwnd: int) -> str:
    w = _wp()
    return ZW.sub("", w.title(hwnd)).strip() if (w and hwnd) else ""


def uia_items(hwnd: int, control_type: Optional[int] = None) -> Optional[list[tuple[int, str, tuple[int, int, int, int]]]]:
    """(тип, имя, прямоугольник) элементов окна; None — UI Automation недоступна для этого окна."""
    try:
        import uiclick
        uia, m = uiclick._api()
        root = uia.ElementFromHandle(hwnd)
        cond = uia.CreatePropertyCondition(m.UIA_ControlTypePropertyId, control_type) if control_type else uia.CreateTrueCondition()
        els = root.FindAll(m.TreeScope_Descendants, cond)
        out = []
        for i in range(min(els.Length, 1500)):
            e = els.GetElement(i)
            r = e.CurrentBoundingRectangle
            out.append((e.CurrentControlType, ZW.sub("", e.CurrentName or "").strip(), (r.left, r.top, r.right, r.bottom)))
        return out
    except Exception:  # noqa: BLE001 — нет COM/UIA: проверить нечем, это не «успех»
        return None


def chat_name_from_item(text: str) -> str:
    """Элемент списка чатов Telegram: «Bot, jarvis, Доброе утро…» / «Наргиза» / «Group, MEGA, …» -> имя чата."""
    parts = [p.strip() for p in text.split(",")]
    if len(parts) > 1 and parts[0].lower() in _TYPE_WORDS:
        return parts[1]
    return parts[0]


class TelegramOps:
    """Telegram Desktop: поиск по Esc-Esc-ввод, список чатов и заголовок окна читаются через UI Automation."""
    EXE, URL = "telegram.exe", "tg://"
    LIST_ITEM = 50007

    def __init__(self, link: str = ""):
        self.link = link                                    # tg://resolve?… если аккаунт подключён в Джарвисе

    def ensure_app_running(self) -> int:
        w = _wp()
        if not w:
            return 0
        if self.link:
            os.startfile(self.link)                         # сразу нужный чат
            time.sleep(1.2)
        hwnd = w.find_window(exe=self.EXE)
        if not hwnd:
            try:
                os.startfile(self.URL)
            except OSError:
                return 0
            for _ in range(30):
                time.sleep(0.5)
                hwnd = w.find_window(exe=self.EXE)
                if hwnd:
                    break
        return hwnd

    def wait_window_ready(self, hwnd: int) -> bool:
        w = _wp()
        return bool(w and hwnd and w.focus(hwnd))

    def open_search(self, hwnd: int) -> None:
        if self.link:
            return
        keys("esc")
        time.sleep(0.1)
        keys("esc")
        time.sleep(0.2)
        keys("ctrl+a")                                      # в поле поиска могло остаться прошлое имя

    def type_query(self, text: str) -> None:
        if self.link:
            return
        paste(text)
        time.sleep(0.8)

    def search_results(self, hwnd: int) -> Optional[list[str]]:
        if self.link:                                       # по ссылке поиск не нужен: проверим сразу открытый чат
            t = self.opened_chat_title(hwnd)
            return [t] if t else None
        items = uia_items(hwnd, self.LIST_ITEM)
        if items is None:
            return None
        width = max((r[2] for _t, _n, r in items), default=0)
        names = [chat_name_from_item(n) for _t, n, r in items if n and r[0] < max(400, width * 0.45)]
        return names

    def select_chat(self, hwnd: int, name: str) -> None:
        if self.link:
            return
        names = self.search_results(hwnd) or []
        if names and names[0] == name:
            keys("enter")                                   # первый результат — нужный
        else:
            try:
                import uiclick
                for _t, n, _r in uia_items(hwnd, self.LIST_ITEM) or []:
                    if chat_name_from_item(n) == name:
                        uiclick.click_named(hwnd, [n], timeout=2.0)
                        break
                else:
                    keys("enter")
            except Exception:  # noqa: BLE001
                keys("enter")
        time.sleep(0.5)

    def opened_chat_title(self, hwnd: int) -> Optional[str]:
        t = re.sub(r"^\(\d+\)\s*|\s*[-–—]\s*Telegram$|\s*\(\d+\)$", "", ZW.sub("", window_title(hwnd))).strip()
        if not t:
            return None
        return "" if t.lower() == "telegram" else t      # «Telegram» — ни один чат не открыт


class SearchBoxOps:
    """WhatsApp Desktop и Discord: свой поиск (Ctrl+F / Ctrl+K). Открытый чат читаем из верхней части правой панели."""

    def __init__(self, exe: str, title_word: str, url: str, search_keys: str, link: str = ""):
        self.exe, self.title_word, self.url, self.search_keys, self.link = exe, title_word, url, search_keys, link

    def ensure_app_running(self) -> int:
        w = _wp()
        if not w:
            return 0
        if self.link:
            try:
                os.startfile(self.link)                     # whatsapp://send?phone=… открывает ровно этот чат
            except OSError:
                self.link = ""
            time.sleep(1.2)
        find = (lambda: w.find_window(exe=self.exe)) if self.exe else (lambda: w.find_window(in_title=self.title_word))
        hwnd = find()
        if not hwnd:
            try:
                os.startfile(self.url)
            except OSError:
                return 0
            for _ in range(30):
                time.sleep(0.5)
                hwnd = find()
                if hwnd:
                    break
        return hwnd

    def wait_window_ready(self, hwnd: int) -> bool:
        w = _wp()
        return bool(w and hwnd and w.focus(hwnd))

    def open_search(self, hwnd: int) -> None:
        if self.link:
            return
        keys(self.search_keys)
        time.sleep(0.4)
        keys("ctrl+a")

    def type_query(self, text: str) -> None:
        if self.link:
            return
        paste(text)
        time.sleep(1.0)

    def _texts(self, hwnd: int, x0: float, y0: float, x1: float, y1: float) -> Optional[list[str]]:
        items = uia_items(hwnd)
        if not items:
            return None
        L = min(r[0] for *_x, r in items)
        T = min(r[1] for *_x, r in items)
        R = max(r[2] for *_x, r in items)
        B = max(r[3] for *_x, r in items)
        W, H = max(1, R - L), max(1, B - T)
        out = []
        for _t, n, r in items:
            cx, cy = ((r[0] + r[2]) / 2 - L) / W, ((r[1] + r[3]) / 2 - T) / H
            if n and x0 <= cx <= x1 and y0 <= cy <= y1:
                out.append(n)
        return out

    def search_results(self, hwnd: int) -> Optional[list[str]]:
        if self.link:
            t = self.opened_chat_title(hwnd)
            return [t] if t else None
        got = self._texts(hwnd, 0.0, 0.08, 0.45, 1.0)
        return [chat_name_from_item(n) for n in got] if got else None

    def select_chat(self, hwnd: int, name: str) -> None:
        if self.link:
            return
        keys("down")
        keys("enter")
        time.sleep(0.6)

    def opened_chat_title(self, hwnd: int) -> Optional[str]:
        got = self._texts(hwnd, 0.35, 0.0, 1.0, 0.14)
        return " ".join(got) if got else None


def chat_ops(app: str, link: str = ""):
    if app == "telegram":
        return TelegramOps(link)
    if app == "whatsapp":
        return SearchBoxOps("", "whatsapp", "whatsapp:", "ctrl+f", link)
    return SearchBoxOps("discord.exe", "", "discord://", "ctrl+k")


# ---------------------------------------------------------------------------
# воспроизведение
# ---------------------------------------------------------------------------

def sound_apps() -> Optional[list[str]]:
    """Какие программы сейчас звучат (кроме самого Джарвиса); None — проверить нечем."""
    try:
        import pcx
        return [a for a in pcx.playing_apps() if a not in ("python.exe", "pythonw.exe")]
    except Exception:  # noqa: BLE001
        return None


class BrowserMediaOps:
    """Ссылка в браузере (YouTube с autoplay, сайт музыки): открыть, вывести вперёд, медиа-клавиша Play, проверить звук."""

    def __init__(self, url: str, front=None):
        self.url, self.front = url, front
        self._before: list[str] = []

    def ensure_player_or_tab(self) -> bool:
        self._before = sound_apps() or []
        try:
            os.startfile(self.url)
        except OSError:
            return False
        return True

    def focus_player(self) -> bool:
        if self.front:
            try:
                self.front()
                return True
            except Exception:  # noqa: BLE001
                return False
        return False

    def trigger_play(self) -> None:
        keys("play/pause media")

    def is_playing(self) -> Optional[bool]:
        now = sound_apps()
        if now is None:
            return None
        if not now:
            return False
        if any(a not in self._before for a in now):
            return True
        return None          # звучит то же, что звучало до команды: новое ли это — не отличить
