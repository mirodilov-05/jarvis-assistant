"""Адаптеры лестницы способов. Каждый работает через подменяемую «спину» (backend), поэтому тесты идут без Windows.

  XlsxAdapter   (1, api)    — таблицы .xlsx напрямую через openpyxl: читать, снимок, добавить строку, перечитать с диска;
  DomAdapter    (2, dom)    — DOM страницы через подключённый backend (CDP / расширение). Сейчас backend нет → способ
                              честно пропускается; страницы браузера доступны через UIA (дерево доступности);
  AppsAdapter   (3, uia)    — найти установленную программу, открыть / переключить / закрыть: ядро Nova (с проверкой окна);
  UIAAdapter    (3, uia)    — элементы окна по именам (appctl): прочитать, нажать, вписать, снимок до/после;
  VisionAdapter (4, vision) — только чтение экрана моделью (vision.look); текст помечается как чужие данные;
  InputAdapter  (5, input)  — клавиши и вставка текста в окно спереди. Последний резерв, только если разрешено.
"""
from __future__ import annotations

import hashlib
import time
from pathlib import Path

from execution import ExecutionResult, untrusted

from control import base
from control.base import (API, DOM, INPUT, UIA, VISION, Adapter, Element, Target, ask_user, no, needs_human)

XLSX = (".xlsx", ".xlsm")


# ==== 1. API: openpyxl ==============================================================================================

def _num(v) -> float | None:
    return float(v) if isinstance(v, (int, float)) and not isinstance(v, bool) else None


class XlsxAdapter(Adapter):
    name, level = "xlsx", API

    def supports(self, action, target):
        return bool(target.path) and Path(target.path).suffix.lower() in XLSX and super().supports(action, target)

    @staticmethod
    def _load(path, data_only=False):
        from openpyxl import load_workbook
        return load_workbook(path, data_only=data_only)

    def read_table(self, path) -> dict:
        """Таблица с диска: заголовки, строки значений, формулы и суммы числовых колонок (формулы не считаются)."""
        ws = self._load(path).active
        rows = [list(r) for r in ws.iter_rows(values_only=True)]
        while rows and all(v is None for v in rows[-1]):
            rows.pop()
        heads = [str(v) if v is not None else "" for v in (rows[0] if rows else [])]
        has_head = bool(heads) and all(_num(v) is None for v in rows[0] if v is not None)
        body = rows[1:] if has_head else rows
        sums: dict[str, float] = {}
        for ci in range(max((len(r) for r in rows), default=0)):
            vals = [_num(r[ci]) for r in body if ci < len(r)]
            vals = [v for v in vals if v is not None]
            if vals:
                key = (heads[ci] if has_head and ci < len(heads) and heads[ci] else f"#{ci + 1}")
                sums[key] = round(sum(vals), 6)
        formulas = {c.coordinate: c.value for row in ws.iter_rows() for c in row
                    if isinstance(c.value, str) and c.value.startswith("=")}
        digest = hashlib.sha256(Path(path).read_bytes()).hexdigest()[:16]
        return {"sheet": ws.title, "headers": heads if has_head else [], "rows": body, "n_rows": len(body),
                "sums": sums, "formulas": formulas, "sha": digest}

    def do_state(self, t: Target, **_):
        bad = base.check_file(t.path, XLSX, write=False)
        if bad:
            return bad
        tab = self.read_table(t.path)
        return ExecutionResult("success", f"Таблица «{Path(t.path).name}»: строк {tab['n_rows']}.",
                               {"path": t.path, "rows": tab["n_rows"], "headers": tab["headers"], "via": self.name})

    def do_snapshot(self, t: Target, **_):
        bad = base.check_file(t.path, XLSX, write=False)
        if bad:
            return bad
        tab = self.read_table(t.path)
        return ExecutionResult("success", "снимок таблицы", {k: tab[k] for k in ("sheet", "headers", "n_rows", "sums", "sha",
                                                                                "formulas")} | {"via": self.name})

    def do_elements(self, t: Target, **_):
        bad = base.check_file(t.path, XLSX, write=False)
        if bad:
            return bad
        tab = self.read_table(t.path)
        els = [Element(h, "column") for h in tab["headers"] if h]
        return ExecutionResult("success", ", ".join(e.name for e in els) or "без заголовков",
                               {"elements": [e.short() for e in els], "via": self.name})

    def do_read(self, t: Target, limit: int = 30, **_):
        bad = base.check_file(t.path, XLSX, write=False)
        if bad:
            return bad
        tab = self.read_table(t.path)
        lines = [" | ".join("" if v is None else str(v) for v in r) for r in tab["rows"][:limit]]
        head = " | ".join(tab["headers"])
        return ExecutionResult("success", "\n".join(([head] if head else []) + lines), {"rows": tab["n_rows"], "via": self.name})

    def do_append_row(self, t: Target, row: list, **_):
        """Записать строку. Если внизу строка «Итого» с формулами SUM — новая строка встаёт над ней, а диапазон формул
        растягивается на неё (иначе итог Excel её не посчитает)."""
        bad = base.check_file(t.path, XLSX, write=True)
        if bad:
            return bad
        wb = self._load(t.path)
        ws = wb.active
        last = ws.max_row
        while last > 1 and all(c.value is None for c in ws[last]):
            last -= 1
        total_row = last if any(isinstance(c.value, str) and c.value.upper().startswith("=SUM(") for c in ws[last]) else 0
        if total_row:
            ws.insert_rows(total_row)
            for ci, v in enumerate(row, 1):
                ws.cell(total_row, ci, v)
            fixed = _stretch_sums(ws, total_row + 1, total_row)
            at = total_row
        else:
            ws.append(row)
            at, fixed = ws.max_row, {}
        try:
            wb.save(t.path)
        except PermissionError:
            return ask_user(base.FILE_BUSY, "Файл открыт в другой программе. Закройте его и повторите.",
                            "владелец закрывает файл", path=t.path)
        return ExecutionResult("success", f"записал строку {at}", {"row_index": at, "formulas": fixed, "via": self.name})


def _stretch_sums(ws, total_row: int, new_row: int) -> dict:
    """=SUM(B2:B5) в строке итога → =SUM(B2:B6), если новая строка вставлена сразу под диапазоном."""
    import re
    out = {}
    for c in ws[total_row]:
        if not (isinstance(c.value, str) and c.value.upper().startswith("=SUM(")):
            continue

        def grow(m):
            col1, r1, col2, r2 = m.group(1), int(m.group(2)), m.group(3), int(m.group(4))
            return f"{col1}{r1}:{col2}{max(r2, new_row) if r2 >= new_row - 1 else r2}"
        # openpyxl.insert_rows не двигает формулы: диапазон «до итога» кончался на new_row - 1
        c.value = re.sub(r"([A-Z]{1,3})(\d+):([A-Z]{1,3})(\d+)", grow, c.value, flags=re.I)
        out[c.coordinate] = c.value
    return out


# ==== 2. DOM =========================================================================================================

class DomAdapter(Adapter):
    """Backend: объект с page(url_or_title) → страница с title, elements() → [Element], click(name) → bool,
    fill(name, text) → bool, value(name) → str, text() → str. Без backend способ пропускается."""
    name, level = "dom", DOM

    def __init__(self, backend=None):
        self.backend = backend

    def supports(self, action, target):
        return self.backend is not None and bool(target.url or target.window) and super().supports(action, target)

    def _page(self, t):
        page = self.backend.page(t.url or t.window)
        return page

    def _gate(self, t):
        page = self._page(t)
        if page is None:
            return None, no(base.WINDOW_NOT_FOUND, f"Не вижу вкладку «{t.url or t.window}».")
        stop = needs_human(page.title, page.elements())
        return page, stop

    def do_elements(self, t, **_):
        page, stop = self._gate(t)
        if stop:
            return stop
        els = page.elements()
        return ExecutionResult("success", f"элементов: {len(els)}", {"elements": [e.short() for e in els[:60]], "via": self.name})

    def do_read(self, t, **_):
        page, stop = self._gate(t)
        if stop:
            return stop
        return ExecutionResult("success", untrusted(page.text(), 2000), {"via": self.name, "title": page.title})

    def do_press(self, t, name: str = "", **_):
        page, stop = self._gate(t)
        if stop:
            return stop
        if not page.click(name):
            return no(base.ELEMENT_NOT_FOUND, f"На странице нет «{name}».", via=self.name)
        return ExecutionResult("unknown", f"нажал «{name}» на странице", {"via": self.name}, base.NO_VISIBLE_CHANGE)

    def do_type(self, t, text: str = "", field: str = "", **_):
        page, stop = self._gate(t)
        if stop:
            return stop
        if not page.fill(field, text):
            return no(base.ELEMENT_NOT_FOUND, f"На странице нет поля «{field}».", via=self.name)
        got = page.value(field)
        if got != text:
            return no(base.VALUE_NOT_SET, f"Поле «{field}» не приняло текст.", via=self.name, got=got[:80])
        return ExecutionResult("success", f"вписал в «{field}»", {"via": self.name, "value": got[:80]})


# ==== 3. Программы через Nova ======================================================================================

_NOVA_STATUS = {"verified": "success", "pending": "partial", "failed": "failed", "unchecked": "unknown"}
_NOVA_CODE = {"not_found": base.APP_NOT_INSTALLED, "window_not_found": base.WINDOW_NOT_FOUND}


class AppsAdapter(Adapter):
    """Открыть / закрыть — инструменты Nova app.open / app.close (они сами проверяют окно и процесс)."""
    name, level = "apps", UIA

    def __init__(self, ports=None, background=None, on_late=None):
        self._ports, self._bg, self._late = ports, background, on_late

    @property
    def ports(self):
        if self._ports is None:
            from nova import ports
            return ports.get()
        return self._ports

    def supports(self, action, target):
        return bool(target.app) and super().supports(action, target)

    def _nova(self, tool: str, **args) -> ExecutionResult:
        from nova import pipeline, session
        from nova.tools import TOOLS
        import nova.toolset  # noqa: F401 — регистрирует app.open / app.close
        x = pipeline.Exec(self.ports, session.get("control"), "control", self._late or pipeline.ON_LATE,
                          self._bg or pipeline.BACKGROUND)
        t = TOOLS[tool]
        try:
            out = t.verify(x, t.run(x, **args), **args)
        except LookupError as e:
            return no(base.APP_NOT_INSTALLED, f"Не нашёл программу: {e}.", via=self.name)
        st = _NOVA_STATUS.get(out.verdict.value, "unknown")
        code = _NOVA_CODE.get(out.reason, out.reason) if st == "failed" else ""
        return ExecutionResult(st, out.reply, {**out.evidence, "via": self.name, "nova": tool}, code)

    def do_state(self, t, **_):
        p = self.ports
        found = p.find_target(t.app)
        exe = p.running_exe(t.app)
        hwnd = p.window_of(found.words if found else [t.app])
        ev = {"installed": found is not None, "running": bool(exe), "exe": exe or "", "window": hwnd,
              "front": bool(hwnd) and p.foreground_exe() == p.exe_of(hwnd), "via": self.name}
        if not found and not exe:
            return no(base.APP_NOT_INSTALLED, f"«{t.app}» не нашёл среди программ.", **ev)
        say = "открыта" + (" и спереди" if ev["front"] else "") if hwnd else ("запущена без окна" if exe else "не запущена")
        return ExecutionResult("success", f"{t.label()}: {say}.", ev)

    def do_open(self, t, **_):
        return self._nova("app.open", name=t.app)

    def do_switch(self, t, **_):
        p = self.ports
        found = p.find_target(t.app)
        hwnd = p.window_of(found.words if found else [t.app])
        if not hwnd:
            return no(base.WINDOW_NOT_FOUND, f"Окна «{t.label()}» нет — сначала откройте программу.", via=self.name)
        p.front(hwnd)
        if p.foreground_exe() != p.exe_of(hwnd):
            return no(base.UI_CHANGED, f"Не смог вывести «{t.label()}» вперёд.", via=self.name, window=hwnd)
        return ExecutionResult("success", f"Переключился на {t.label()}.", {"window": hwnd, "via": self.name})

    def do_close(self, t, **_):
        p = self.ports
        exe = p.running_exe(t.app) or ""
        return self._nova("app.close", exe=exe, label=t.label())


# ==== 3. Windows UI Automation =====================================================================================

class RealUIA:
    """Тонкая обёртка над appctl (её одну подменяют тесты)."""

    def window(self, words: list[str]) -> int:
        import appctl
        if words:
            from nova import ports
            return ports.get().window_of(words)
        return appctl.target_window()

    def snapshot(self, hwnd: int):
        import appctl
        return appctl.snapshot(hwnd)

    def best(self, controls, query: str, kinds=None):
        import appctl
        return appctl.best(controls, query, kinds)

    def press(self, ctl) -> str:
        import appctl
        return appctl.press(ctl)

    def set_text(self, ctl, text: str) -> str:
        import appctl
        return appctl.set_text(ctl, text)

    def focus(self, hwnd: int) -> None:
        import appctl
        appctl.focus(hwnd)

    def hung(self, hwnd: int) -> bool:
        import ctypes
        return bool(ctypes.windll.user32.IsHungAppWindow(hwnd))

    def sleep(self, s: float) -> None:
        time.sleep(s)


CLICKABLE = {"button", "menuitem", "link", "tab", "listitem", "checkbox", "radio", "treeitem", "splitbutton", "combobox"}
FIELDS = {"edit", "combobox", "document"}


def _els(snap) -> list[Element]:
    return [Element(c.name, c.kind, c.value or "", c.enabled, c.toggled) for c in snap.controls]


def _sig(snap) -> str:
    return hashlib.sha256(repr(snap.signature()).encode("utf-8", "replace")).hexdigest()[:12]


class UIAAdapter(Adapter):
    name, level = "uia", UIA

    def __init__(self, backend=None):
        self.b = backend or RealUIA()

    def supports(self, action, target):
        return not target.path and super().supports(action, target)

    def _open(self, t):
        """(hwnd, snap, stop): окно цели и его снимок, либо причина остановиться."""
        hwnd = self.b.window(t.words())
        if not hwnd:
            return 0, None, no(base.WINDOW_NOT_FOUND, f"Не вижу окна «{t.label()}». Откройте программу и повторите.",
                               via=self.name)
        if self.b.hung(hwnd):
            return hwnd, None, no(base.APP_NOT_RESPONDING, f"«{t.label()}» не отвечает. Подождите или перезапустите её.",
                                  via=self.name, window=hwnd)
        snap = self.b.snapshot(hwnd)
        return hwnd, snap, needs_human(snap.title, _els(snap))

    def _brief(self, snap) -> dict:
        return {"title": snap.title, "exe": snap.exe, "elements": len(snap.controls), "sig": _sig(snap)}

    def do_state(self, t, **_):
        hwnd, snap, stop = self._open(t)
        if stop and stop.error_code not in (base.LOGIN_REQUIRED, base.CAPTCHA, base.MFA):
            return stop
        ev = {**self._brief(snap), "window": hwnd, "via": self.name}
        if stop:
            return ExecutionResult(stop.status, stop.summary, ev, stop.error_code, stop.next_action)
        return ExecutionResult("success", f"Окно «{snap.title}»: элементов {len(snap.controls)}.", ev)

    def do_snapshot(self, t, **_):
        hwnd, snap, stop = self._open(t)
        if snap is None:
            return stop
        return ExecutionResult("success", "снимок окна", {**self._brief(snap), "window": hwnd, "via": self.name})

    def do_elements(self, t, kinds=None, **_):
        hwnd, snap, stop = self._open(t)
        if stop:
            return stop
        els = [e for e in _els(snap) if e.name and (kinds is None or e.kind in kinds)]
        return ExecutionResult("success", f"элементов: {len(els)}", {"elements": [e.short() for e in els[:80]],
                                                                     "title": snap.title, "via": self.name})

    def do_read(self, t, **_):
        hwnd, snap, stop = self._open(t)
        if stop:
            return stop
        lines = [f"{e.name}: {e.value}" if e.value else e.name for e in _els(snap) if e.name or e.value]
        return ExecutionResult("success", untrusted("\n".join(lines), 2000), {"title": snap.title, "via": self.name})

    def do_switch(self, t, **_):
        hwnd = self.b.window(t.words())
        if not hwnd:
            return no(base.WINDOW_NOT_FOUND, f"Окна «{t.label()}» нет.", via=self.name)
        self.b.focus(hwnd)
        return ExecutionResult("success", f"Переключился на «{t.label()}».", {"window": hwnd, "via": self.name})

    def _suggest(self, snap, kinds, query) -> list[str]:
        pool = [c.name for c in snap.controls if c.name and c.enabled and (kinds is None or c.kind in kinds)]
        return list(dict.fromkeys(pool))[:8]

    def do_press(self, t, name: str = "", kinds=None, **_):
        hwnd, snap, stop = self._open(t)
        if stop:
            return stop
        ctl = self.b.best(snap.controls, name, kinds or CLICKABLE)
        if ctl is None:
            return no(base.ELEMENT_NOT_FOUND, f"В «{snap.title}» нет «{name}» — интерфейс другой, чем я ожидал.",
                      via=self.name, available=self._suggest(snap, kinds or CLICKABLE, name), before=self._brief(snap))
        before = self._brief(snap)
        how = self.b.press(ctl)
        self.b.sleep(0.6)
        now = self.b.window(t.words())
        after = self._brief(self.b.snapshot(now)) if now else {"title": "", "sig": "gone"}
        ev = {"before": before, "after": after, "pressed": ctl.name, "how": how, "via": self.name}
        if now != hwnd or after["sig"] != before["sig"]:
            return ExecutionResult("success", f"Нажал «{ctl.name}», окно изменилось.", ev)
        return ExecutionResult("unknown", f"Нажал «{ctl.name}», но в окне ничего не изменилось.", ev, base.NO_VISIBLE_CHANGE)

    def do_type(self, t, text: str = "", field: str = "", **_):
        hwnd, snap, stop = self._open(t)
        if stop:
            return stop
        ctl = self.b.best(snap.controls, field, FIELDS) if field else next(
            (c for c in snap.controls if c.kind in FIELDS and not c.extra.get("readonly")), None)
        if ctl is None:
            return no(base.ELEMENT_NOT_FOUND, f"Не нашёл поле «{field or 'ввода'}» в «{snap.title}».", via=self.name,
                      available=self._suggest(snap, FIELDS, field))
        before = self._brief(snap)
        how = self.b.set_text(ctl, text)
        self.b.sleep(0.3)
        snap2 = self.b.snapshot(hwnd)
        again = next((c for c in snap2.controls if c.kind == ctl.kind and c.name == ctl.name), None)
        got = (again.value if again else "") or ""
        ev = {"before": before, "after": self._brief(snap2), "field": ctl.name, "how": how, "value": got[:80], "via": self.name}
        if got.strip() != text.strip():
            return no(base.VALUE_NOT_SET, f"Поле «{ctl.name or 'ввода'}» не приняло текст.", **ev)
        return ExecutionResult("success", f"Вписал в «{ctl.name or 'поле'}».", ev)


# ==== 4. Зрение =====================================================================================================

class VisionAdapter(Adapter):
    """Только чтение: модель смотрит на снимок окна. Нажимать по картинке не даём — это хрупко и непроверяемо."""
    name, level = "vision", VISION

    def __init__(self, look=None):
        self.look = look

    def supports(self, action, target):
        return action == "read" and not target.path

    def do_read(self, t, question: str = "Что сейчас на экране? Перечисли поля, кнопки и сообщения.", **_):
        look = self.look
        if look is None:
            import vision
            look = vision.look
        text = look(question) or ""
        if not text.strip():
            return no(base.NOT_SUPPORTED, "Снимок экрана ничего не дал.", via=self.name)
        stop = needs_human("", [Element(text, "text")])
        if stop:
            return stop
        return ExecutionResult("unknown", untrusted(text, 2000), {"via": self.name, "check": "vision"})


# ==== 5. Мышь и клавиши ==============================================================================================

class InputAdapter(Adapter):
    """Клавиши и вставка в окно спереди. Ничего не знает об окне, поэтому результат проверяет снимок UIA до и после."""
    name, level = "input", INPUT

    def __init__(self, keys=None, paste=None, probe: UIAAdapter | None = None):
        self._keys, self._paste, self.probe = keys, paste, probe

    def supports(self, action, target):
        return action in ("type", "press") and not target.path

    def _k(self):
        if self._keys is None:
            import winops
            return winops.keys, winops.paste
        return self._keys, self._paste

    def _sig(self, t):
        if not self.probe:
            return ""
        r = self.probe.do_snapshot(t)
        return r.evidence.get("sig", "") if r.status == "success" else ""

    def _done(self, t, before: str, what: str) -> ExecutionResult:
        after = self._sig(t)
        ev = {"before": before, "after": after, "via": self.name}
        if before and after and before != after:
            return ExecutionResult("success", what + ", окно изменилось.", ev)
        return ExecutionResult("unknown", what + ", проверить нечем.", ev, base.NO_VISIBLE_CHANGE)

    def do_type(self, t, text: str = "", **_):
        keys, paste = self._k()
        before = self._sig(t)
        paste(text)
        return self._done(t, before, "Вставил текст клавишами")

    def do_press(self, t, name: str = "", **_):
        import re
        if not re.fullmatch(r"(?:(?:ctrl|alt|shift|win)\+)*[a-z0-9]+|enter|tab|esc|escape|f\d{1,2}", name.lower()):
            return no(base.NOT_SUPPORTED, f"«{name}» — не клавиша.", via=self.name)
        keys, _ = self._k()
        before = self._sig(t)
        keys(name.lower())
        return self._done(t, before, f"Нажал {name}")
