"""Управление ЛЮБОЙ программой голосом — через Windows UI Automation, как это делает экранный диктор.

Джарвис «видит» в окне программы её кнопки, меню, вкладки, ссылки, поля ввода, галочки и списки — по их
настоящим именам — и нажимает/заполняет их. Координаты экрана и картинки не нужны, поэтому работает в любой
программе с обычным интерфейсом Windows (Проводник, Блокнот, Калькулятор, Параметры, Office, Telegram,
Яндекс Браузер и страницы в нём, Steam, …).

Каждое действие проверяется: после нажатия Джарвис снова смотрит на окно и сравнивает (заголовок, набор
элементов, значение поля, состояние галочки). Изменений нет — так и говорит, а не «Готово».

Здесь только доступ к Windows (подменяется в тестах); фразы и ответы — в plugins/app_control.py.
"""
from __future__ import annotations

import ctypes
import difflib
import re
import time
from ctypes import wintypes
from dataclasses import dataclass, field

KINDS = {   # UIA ControlType id → наше имя
    50000: "button", 50011: "menuitem", 50005: "link", 50019: "tab", 50007: "listitem", 50002: "checkbox",
    50013: "radio", 50004: "edit", 50003: "combobox", 50024: "treeitem", 50031: "splitbutton", 50010: "menu",
    50009: "menubar", 50030: "document", 50020: "text",
}
CLICKABLE = {"button", "menuitem", "link", "tab", "listitem", "checkbox", "radio", "treeitem", "splitbutton", "combobox"}
FIELDS = {"edit", "combobox", "document"}
SKIP_EXE = ("python", "pythonw", "jarvis")
SKIP_TITLE = re.compile(r"джарвис|jarvis|^$|program manager|^Пуск$|NVIDIA GeForce Overlay", re.I)
MAX_ELEMENTS = 700


@dataclass
class Ctl:
    name: str
    kind: str
    el: object = None                     # IUIAutomationElement (в тестах — что угодно)
    value: str = ""
    toggled: bool | None = None
    enabled: bool = True
    extra: dict = field(default_factory=dict)


@dataclass
class Snap:
    hwnd: int
    title: str
    exe: str
    controls: list[Ctl]

    def signature(self) -> tuple:
        return (self.title, tuple((c.kind, c.name, c.value, c.toggled) for c in self.controls[:300]))


# ---- поиск по имени ----------------------------------------------------------------------------------------------

def _norm(s: str) -> str:
    s = s.lower().replace("ё", "е")
    s = re.sub(r"[«»\"'.,!?:;()\[\]…]+", " ", s)
    return re.sub(r"\s+", " ", s).strip()


def _stem(w: str) -> str:
    """Грубая основа русского слова: «настройки», «настройках», «настройку» → «настройк»."""
    return re.sub(r"(ами|ями|ого|его|ому|ему|ах|ях|ой|ей|ую|юю|ом|ем|ам|ям|ы|и|а|я|у|ю|е|о|ь)$", "", w) if len(w) > 4 else w


def score(name: str, query: str) -> float:
    n, q = _norm(name), _norm(query)
    if not n or not q:
        return 0.0
    if n == q:
        return 1.0
    ns, qs = " ".join(_stem(w) for w in n.split()), " ".join(_stem(w) for w in q.split())
    if ns == qs:
        return 0.95
    if n.startswith(q) or ns.startswith(qs):
        return 0.85 - min(0.2, (len(n) - len(q)) / 200)
    if re.search(rf"(?<!\w){re.escape(qs)}", ns):
        return 0.75 - min(0.2, (len(n) - len(q)) / 200)
    r = difflib.SequenceMatcher(None, ns, qs).ratio()
    return r * 0.8 if r >= 0.8 else 0.0


def best(controls: list[Ctl], query: str, kinds: set[str] | None = None) -> Ctl | None:
    pool = [c for c in controls if c.enabled and c.name and (kinds is None or c.kind in kinds)]
    scored = sorted(((score(c.name, query), i, c) for i, c in enumerate(pool)), key=lambda t: (-t[0], t[1]))
    return scored[0][2] if scored and scored[0][0] >= 0.6 else None


# ---- окно, с которым работаем ---------------------------------------------------------------------------------------

def _exe_of(hwnd: int) -> str:
    import psutil
    pid = wintypes.DWORD()
    ctypes.windll.user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    try:
        return psutil.Process(pid.value).name().lower()
    except Exception:  # noqa: BLE001
        return ""


def _title(hwnd: int) -> str:
    buf = ctypes.create_unicode_buffer(512)
    ctypes.windll.user32.GetWindowTextW(hwnd, buf, 512)
    return buf.value


def target_window() -> int:
    """Окно программы, о которой речь: верхнее видимое окно, кроме самого Джарвиса (его окно бывает спереди,
    когда команду пишут в чат)."""
    u32 = ctypes.windll.user32
    found: list[int] = []

    def cb(h, _l):
        if u32.IsWindowVisible(h) and not u32.IsIconic(h) and u32.GetWindow(h, 4) == 0:     # без владельца
            t = _title(h)
            if not SKIP_TITLE.search(t) and not _exe_of(h).startswith(SKIP_EXE):
                cloaked = ctypes.c_int(0)
                ctypes.windll.dwmapi.DwmGetWindowAttribute(h, 14, ctypes.byref(cloaked), ctypes.sizeof(cloaked))
                if not cloaked.value:
                    found.append(h)
                    return False
        return True
    u32.EnumWindows(ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p)(cb), 0)
    return found[0] if found else 0


# ---- UI Automation ------------------------------------------------------------------------------------------------

def _api():
    import uiclick
    return uiclick._api()


def _pattern(el, pid, iface):
    try:
        p = el.GetCurrentPattern(pid)
        return p.QueryInterface(iface) if p else None
    except Exception:  # noqa: BLE001
        return None


def snapshot(hwnd: int, deadline: float = 2.5) -> Snap:
    """Что сейчас есть в окне: элементы управления с именами (не больше MAX_ELEMENTS, не дольше deadline)."""
    uia, m = _api()
    root = uia.ElementFromHandle(hwnd)
    cond = uia.CreatePropertyCondition(m.UIA_IsOffscreenPropertyId, False)
    els = root.FindAll(m.TreeScope_Descendants, cond)
    out: list[Ctl] = []
    end = time.time() + deadline
    for i in range(min(els.Length, MAX_ELEMENTS * 3)):
        if time.time() > end or len(out) >= MAX_ELEMENTS:
            break
        e = els.GetElement(i)
        try:
            kind = KINDS.get(e.CurrentControlType)
            if not kind or kind in ("menu", "menubar"):
                continue
            name = (e.CurrentName or "").strip()
            c = Ctl(name=name, kind=kind, el=e, enabled=bool(e.CurrentIsEnabled))
            if kind in FIELDS:
                vp = _pattern(e, m.UIA_ValuePatternId, m.IUIAutomationValuePattern)
                c.value = (vp.CurrentValue or "")[:200] if vp else ""
                c.extra["readonly"] = bool(vp.CurrentIsReadOnly) if vp else False
                c.extra["focus"] = bool(e.CurrentHasKeyboardFocus)
                c.extra["hint"] = (e.CurrentHelpText or "")[:80]
                r = e.CurrentBoundingRectangle
                c.extra["area"] = max(0, r.right - r.left) * max(0, r.bottom - r.top)
            if kind in ("checkbox", "radio", "button", "listitem", "tab"):
                tp = _pattern(e, m.UIA_TogglePatternId, m.IUIAutomationTogglePattern)
                if tp:
                    c.toggled = tp.CurrentToggleState == 1
                elif kind in ("radio", "listitem", "tab"):
                    sp = _pattern(e, m.UIA_SelectionItemPatternId, m.IUIAutomationSelectionItemPattern)
                    if sp:
                        c.toggled = bool(sp.CurrentIsSelected)
            if name or kind in FIELDS:
                out.append(c)
        except Exception:  # noqa: BLE001 — элемент исчез, пока мы его читали
            continue
    return Snap(hwnd, _title(hwnd), _exe_of(hwnd), out)


def press(c: Ctl) -> str:
    """Нажать элемент как человек: Invoke → Toggle → выбрать → раскрыть → клик по центру. Возвращает способ."""
    _, m = _api()
    e = c.el
    for pid, iface, call, how in (
            (m.UIA_InvokePatternId, m.IUIAutomationInvokePattern, lambda p: p.Invoke(), "invoke"),
            (m.UIA_TogglePatternId, m.IUIAutomationTogglePattern, lambda p: p.Toggle(), "toggle"),
            (m.UIA_SelectionItemPatternId, m.IUIAutomationSelectionItemPattern, lambda p: p.Select(), "select"),
            (m.UIA_ExpandCollapsePatternId, m.IUIAutomationExpandCollapsePattern, lambda p: p.Expand(), "expand")):
        p = _pattern(e, pid, iface)
        if p:
            try:
                call(p)
                return how
            except Exception:  # noqa: BLE001
                continue
    r = e.CurrentBoundingRectangle
    if r.right <= r.left:
        raise RuntimeError("элемент не на экране")
    u32 = ctypes.windll.user32
    u32.SetForegroundWindow(c.extra.get("hwnd", 0) or u32.GetForegroundWindow())
    u32.SetCursorPos((r.left + r.right) // 2, (r.top + r.bottom) // 2)
    u32.mouse_event(0x0002, 0, 0, 0, 0)
    u32.mouse_event(0x0004, 0, 0, 0, 0)
    return "click"


def set_text(c: Ctl, text: str) -> str:
    """Вписать текст в поле: ValuePattern, иначе фокус + печать."""
    _, m = _api()
    vp = _pattern(c.el, m.UIA_ValuePatternId, m.IUIAutomationValuePattern)
    if vp and not vp.CurrentIsReadOnly:
        try:
            c.el.SetFocus()
        except Exception:  # noqa: BLE001
            pass
        vp.SetValue(text)
        return "value"
    c.el.SetFocus()
    import keyboard
    keyboard.send("ctrl+a")
    keyboard.write(text, delay=0.01)
    return "typed"


def read_value(c: Ctl) -> str:
    _, m = _api()
    vp = _pattern(c.el, m.UIA_ValuePatternId, m.IUIAutomationValuePattern)
    return (vp.CurrentValue or "") if vp else ""


def send_enter() -> None:
    import keyboard
    keyboard.send("enter")


def focus(hwnd: int) -> None:
    u32 = ctypes.windll.user32
    u32.keybd_event(0x12, 0, 0, 0)
    u32.keybd_event(0x12, 0, 2, 0)
    u32.SetForegroundWindow(hwnd)


def sleep(s: float) -> None:
    time.sleep(s)


# ---- главное поле ввода: поиск, промпт ИИ, сообщение -------------------------------------------------------------

PROMPT = re.compile(r"поиск|search|найти|искать|запрос|query|спроси|ask|message|сообщен|prompt|промпт|чат|chat|"
                    r"введите|напиш|type|вопрос|question|текст|ввод", re.I)
ADDRESS = re.compile(r"адрес|address|умная строка|omnibox|url", re.I)
BROWSERS = ("browser.exe", "chrome.exe", "msedge.exe", "firefox.exe", "opera.exe")


SEARCHY = re.compile(r"поиск|search|найти|искать|запрос|query", re.I)


def main_input(snap: Snap, want: str = "") -> Ctl | None:
    """Поле, куда человек стал бы печатать: в фокусе, поиск/промпт/сообщение, крупное; адресная строка браузера —
    только если на странице поля нет (тогда Enter ищет в интернете — тоже поиск)."""
    best_c, best_s = None, -9.0
    for c in snap.controls:
        if c.kind not in ("edit", "combobox") or not c.enabled or c.extra.get("readonly"):
            continue
        label = f"{c.name} {c.extra.get('hint', '')}"
        sc = 0.0
        if c.extra.get("focus"):
            sc += 3.5                                   # «напиши здесь» — туда, где курсор
        if PROMPT.search(label):
            sc += 3.0
        if want == "search" and SEARCHY.search(label):
            sc += 2.0                                   # «напиши в поиске» — именно поиск, даже если курсор в другом поле
        if ADDRESS.search(label):
            sc -= 4.0
        sc += min(2.0, (c.extra.get("area") or 0) / 40000)          # большое окно ввода чата ИИ важнее мелких полей
        if sc > best_s:
            best_c, best_s = c, sc
    return best_c


def read_text(c: Ctl) -> str:
    """Текст в поле: ValuePattern, иначе TextPattern (поля ввода чатов ИИ на страницах)."""
    _, m = _api()
    vp = _pattern(c.el, m.UIA_ValuePatternId, m.IUIAutomationValuePattern)
    if vp:
        try:
            return vp.CurrentValue or ""
        except Exception:  # noqa: BLE001
            pass
    tp = _pattern(c.el, m.UIA_TextPatternId, m.IUIAutomationTextPattern)
    if tp:
        try:
            return tp.DocumentRange.GetText(4000) or ""
        except Exception:  # noqa: BLE001
            pass
    return ""


def type_into(hwnd: int, c: Ctl, text: str, replace: bool) -> None:
    """Печатать как человек: окно вперёд → курсор в поле → вставка из буфера (любой язык, и страницы видят ввод).
    Буфер обмена владельца возвращается обратно."""
    import keyboard
    import pcx
    import sys
    pro = sys.modules.get("jarvis_plugin_pro")
    old = pcx.clipboard() or ""
    focus(hwnd)
    time.sleep(0.15)
    try:
        c.el.SetFocus()
    except Exception:  # noqa: BLE001
        pass
    time.sleep(0.1)
    keyboard.send("ctrl+a" if replace else "ctrl+end")     # заменить всё / дописать в конец
    time.sleep(0.05)
    if not (pro and pro.set_clipboard(text)):
        keyboard.write(text, delay=0.01)
        return
    time.sleep(0.08)
    keyboard.send("ctrl+v")
    time.sleep(0.25)
    if old and pro:
        pro.set_clipboard(old)


def submit(hwnd: int, c: Ctl) -> None:
    import keyboard
    focus(hwnd)
    time.sleep(0.1)
    try:
        c.el.SetFocus()
    except Exception:  # noqa: BLE001
        pass
    time.sleep(0.05)
    keyboard.send("enter")
