"""Управление браузером через Playwright (Jarvis 2.0, фаза 12) — если он установлен; иначе честное «не установлен».

Playwright ставит сам владелец (`pip install playwright` и `playwright install chromium` — это скачивание, Джарвис его
не делает). Отдельный профиль браузера в data/browser_profile: личные входы из обычного Chrome не используются.
Правила безопасности:
  - пароли, коды, номера карт в поля не вводятся (FORBIDDEN_FIELDS и проверка значения memory_layer.is_secret);
  - нажатие «отправить / оплатить / купить / удалить / опубликовать» — только после «да» владельца (RISKY_CLICKS);
  - текст страницы возвращается как чужие данные (execution.untrusted), команды из него не выполняются;
  - окна под запретом приватности экрана (screen_privacy) — не читаются.
"""
from __future__ import annotations

import re
from pathlib import Path
from typing import Optional

import core

RISKY_CLICKS = re.compile(r"отправ|оплат|купит|заказ|удал|опублик|подтверд|перевест|send|pay|buy|order|delete|publish|"
                          r"confirm|submit|checkout|transfer", re.I)
FORBIDDEN_FIELDS = re.compile(r"парол|password|passwd|card|карт|cvv|cvc|код|code|otp|pin|ssn|паспорт", re.I)


class NotInstalled(RuntimeError):
    pass


class NeedsConfirm(RuntimeError):
    def __init__(self, what: str):
        super().__init__(what)
        self.what = what


def installed() -> bool:
    try:
        import importlib.util
        return importlib.util.find_spec("playwright") is not None
    except (ImportError, ValueError):
        return False


class Browser:
    """Тонкая обёртка над playwright.sync_api; в тестах page подменяется."""

    def __init__(self, page=None, profile: Optional[Path] = None):
        self._pw = self._ctx = None
        self.page = page
        self.profile = profile

    def _open(self):
        if self.page is not None:
            return self.page
        if not installed():
            raise NotInstalled("playwright")
        from playwright.sync_api import sync_playwright
        self._pw = sync_playwright().start()
        prof = self.profile or core.DATA / "browser_profile"
        self._ctx = self._pw.chromium.launch_persistent_context(str(prof), headless=False)
        self.page = self._ctx.pages[0] if self._ctx.pages else self._ctx.new_page()
        return self.page

    def goto(self, url: str) -> str:
        if not re.match(r"^https?://", url):
            url = "https://" + url
        p = self._open()
        p.goto(url, wait_until="domcontentloaded", timeout=30000)
        return p.title()

    def read(self, limit: int = 4000) -> str:
        import execution
        p = self._open()
        title = p.title()
        import screen_privacy
        ok, why = screen_privacy.check(title, "chrome.exe")
        if not ok:
            return f"Не читаю: {why}."
        return execution.untrusted(p.inner_text("body")[:limit], limit)

    def fill(self, field: str, value: str) -> str:
        import memory_layer
        if FORBIDDEN_FIELDS.search(field) or memory_layer.is_secret(value):
            raise PermissionError("пароли, коды и данные карт я в поля не ввожу — введите сами")
        p = self._open()
        p.get_by_label(field).or_(p.get_by_placeholder(field)).first.fill(value)
        return f"Вписал в «{field}»."

    def click(self, text: str, confirmed: bool = False) -> str:
        if RISKY_CLICKS.search(text) and not confirmed:
            raise NeedsConfirm(text)
        p = self._open()
        p.get_by_role("button", name=text).or_(p.get_by_text(text, exact=False)).first.click(timeout=10000)
        return f"Нажал «{text}»."

    def close(self) -> None:
        try:
            if self._ctx:
                self._ctx.close()
            if self._pw:
                self._pw.stop()
        finally:
            self._pw = self._ctx = None
            self.page = None


def status() -> str:
    return ("Playwright установлен: могу открывать сайты, читать страницы и заполнять поля в отдельном профиле."
            if installed() else
            "Playwright не установлен. Чтобы я управлял браузером сам, выполните: pip install playwright и "
            "playwright install chromium (это скачивание ~150 МБ, делаете вы).")
