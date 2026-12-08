"""Общие части слоя управления программами (Jarvis 2.0, этап 4): цель, элемент, адаптер, коды ошибок, распознавание
«нужен вход / CAPTCHA / окно не найдено», проверка пути к файлу.

Каждое действие любого адаптера возвращает execution.ExecutionResult. Адаптер, который не умеет действие или не
подходит к цели, отвечает failed с кодом NOT_SUPPORTED — тогда лестница (control.ladder) пробует следующий способ.
"""
from __future__ import annotations

import os
import re
import tempfile
from dataclasses import dataclass, field
from pathlib import Path

from execution import ExecutionResult

# ---- лестница способов: чем меньше номер, тем надёжнее -----------------------------------------------------------
API, DOM, UIA, VISION, INPUT = 1, 2, 3, 4, 5
LEVEL_NAMES = {API: "api", DOM: "dom", UIA: "uia", VISION: "vision", INPUT: "input"}

ACTIONS = ("state", "open", "switch", "close", "elements", "read", "type", "press", "snapshot", "append_row")
WRITES = {"open", "close", "type", "press", "append_row"}          # до и после них снимается состояние

# ---- коды ошибок ---------------------------------------------------------------------------------------------------
NOT_SUPPORTED = "not_supported"           # способ не подходит — лестница идёт дальше
WINDOW_NOT_FOUND = "window_not_found"
APP_NOT_INSTALLED = "app_not_installed"
APP_NOT_RESPONDING = "app_not_responding"
ELEMENT_NOT_FOUND = "element_not_found"   # нужного элемента нет — интерфейс изменился или не тот экран
UI_CHANGED = "ui_changed"
NO_VISIBLE_CHANGE = "no_visible_change"
VALUE_NOT_SET = "value_not_set"
LOGIN_REQUIRED = "login_required"
CAPTCHA = "captcha"
MFA = "mfa"
PATH_DENIED = "path_denied"
FILE_NOT_FOUND = "file_not_found"
FILE_BUSY = "file_busy"
VERIFY_MISMATCH = "verify_mismatch"
NOT_ALLOWED = "input_not_allowed"         # мышь/клавиши выключены для этой задачи

# Ступени, после которых лестница идёт дальше: способ не подошёл или не нашёл элемент. Остальные провалы окончательные
# (окна нет, файл занят, нужен вход) — следующий способ увидит то же самое.
FALL_THROUGH = {NOT_SUPPORTED, ELEMENT_NOT_FOUND, UI_CHANGED}


@dataclass
class Target:
    """О чём речь: программа (по имени), окно (слова заголовка), сайт (url) или файл (path)."""
    app: str = ""
    window: str = ""
    url: str = ""
    path: str = ""

    def words(self) -> list[str]:
        return [w for w in (self.window, self.app) if w]

    def label(self) -> str:
        return self.app or self.window or self.url or (Path(self.path).name if self.path else "") or "программа"


@dataclass
class Element:
    name: str
    kind: str                       # button, edit, tab, link, menuitem, checkbox, cell…
    value: str = ""
    enabled: bool = True
    toggled: bool | None = None

    def short(self) -> str:
        v = f"={self.value[:40]}" if self.value else ""
        return f"{self.kind}:{self.name[:40]}{v}"


def no(code: str, summary: str, next_action: str = "", **evidence) -> ExecutionResult:
    return ExecutionResult("failed", summary, dict(evidence), code, next_action)


def ask_user(code: str, summary: str, next_action: str, **evidence) -> ExecutionResult:
    return ExecutionResult("needs_user", summary, dict(evidence), code, next_action)


def unsupported(adapter: str, action: str) -> ExecutionResult:
    return no(NOT_SUPPORTED, f"{adapter}: «{action}» этим способом не делается", adapter=adapter)


class Adapter:
    """Один способ управлять программой. Подклассы переопределяют только то, что умеют; остальное — NOT_SUPPORTED."""
    name = "base"
    level = INPUT

    def supports(self, action: str, target: Target) -> bool:
        return callable(getattr(self, "do_" + action, None))

    def run(self, action: str, target: Target, **kw) -> ExecutionResult:
        fn = getattr(self, "do_" + action, None)
        if fn is None:
            return unsupported(self.name, action)
        return fn(target, **kw)


# ---- что на экране требует человека -----------------------------------------------------------------------------
CAPTCHA_RX = re.compile(r"captcha|капч|я не робот|not a robot|recaptcha|hcaptcha|подтвердите, что вы человек|"
                        r"verify you are human", re.I)
MFA_RX = re.compile(r"код подтверждения|код из (?:смс|sms)|одноразов\w* код|двухфактор|two[- ]factor|\b2fa\b|"
                    r"verification code|authenticator|введите код|enter (?:the )?code", re.I)
LOGIN_RX = re.compile(r"\bвойти\b|вход в (?:аккаунт|систему)|войдите|sign in|log ?in|авторизац|"
                      r"\bпароль\b|password", re.I)
PASSWORD_FIELD = re.compile(r"пароль|password", re.I)


def needs_human(title: str, elements: list[Element]) -> ExecutionResult | None:
    """CAPTCHA, код или вход на экране → needs_user. Ничего не обходим: человек проходит это сам."""
    texts = " | ".join([title] + [e.name for e in elements[:400]])
    if CAPTCHA_RX.search(texts):
        return ask_user(CAPTCHA, "На экране проверка «я не робот». Пройдите её сами, я подожду.",
                        "владелец сам проходит CAPTCHA", title=title)
    if MFA_RX.search(texts):
        return ask_user(MFA, "Просят код подтверждения. Введите его сами — коды я не ввожу.",
                        "владелец сам вводит код", title=title)
    pw = any(e.kind in ("edit", "field") and PASSWORD_FIELD.search(e.name) for e in elements)
    if pw or (LOGIN_RX.search(title) and any(e.kind in ("edit", "field") for e in elements)):
        return ask_user(LOGIN_REQUIRED, "Нужно войти в аккаунт. Войдите сами, пароли я не ввожу.",
                        "владелец сам входит в аккаунт", title=title)
    return None


# ---- файлы: путь и права ------------------------------------------------------------------------------------------
_SYSTEM = [Path(os.environ.get(k, d)) for k, d in (("SystemRoot", r"C:\Windows"), ("ProgramFiles", r"C:\Program Files"),
                                                  ("ProgramFiles(x86)", r"C:\Program Files (x86)"),
                                                  ("ProgramData", r"C:\ProgramData"))]


def _under(p: Path, root: Path) -> bool:
    try:
        p.relative_to(root.resolve())
        return True
    except (ValueError, OSError):
        return False


def allowed_roots() -> list[Path]:
    """Где Джарвису можно менять файлы: профиль пользователя, папка документов Джарвиса, временная папка."""
    roots = [Path(os.environ.get("USERPROFILE", str(Path.home()))), Path(tempfile.gettempdir())]
    try:
        import core
        f = core.setting("office", "folder", "")
        if f:
            roots.append(Path(f))
    except Exception:  # noqa: BLE001 — без ядра (отдельный запуск) хватает профиля и temp
        pass
    return roots


def check_file(path: str | Path, suffixes: tuple[str, ...], write: bool) -> ExecutionResult | None:
    """None, если с файлом можно работать; иначе понятный провал / просьба к владельцу."""
    if not path:
        return no(FILE_NOT_FOUND, "Не знаю, какой файл. Назовите таблицу или создайте её: «создай таблицу расходы».")
    p = Path(path)
    try:
        p = p.resolve()
    except OSError:
        return no(PATH_DENIED, f"Не могу разобрать путь «{path}».", path=str(path))
    if p.suffix.lower() not in suffixes:
        return no(PATH_DENIED, f"«{p.name}» — не {'/'.join(suffixes)}.", path=str(p))
    if not p.is_file():
        return no(FILE_NOT_FOUND, f"Файла «{p.name}» нет.", path=str(p))
    if write:
        if any(_under(p, s) for s in _SYSTEM) or not any(_under(p, r) for r in allowed_roots()):
            return no(PATH_DENIED, f"«{p}» вне ваших папок — такие файлы я не меняю.", path=str(p))
        if not os.access(p, os.W_OK):
            return no(PATH_DENIED, f"Файл «{p.name}» только для чтения.", path=str(p))
        if any((p.parent / ("~$" + n)).exists() for n in {p.name, p.name[2:]}):   # так Office помечает открытый файл
            return ask_user(FILE_BUSY, f"«{p.name}» открыт в Excel. Сохраните и закройте его, потом повторите.",
                            "владелец закрывает файл в Excel", path=str(p))
    return None
