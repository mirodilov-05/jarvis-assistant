"""Основной браузер Джарвиса: все команды про интернет открываются в нём (по умолчанию — Яндекс Браузер).

  «Открой яндекс»                          — сам Яндекс Браузер (уже открыт — его окно вперёд), а не ya.ru в Edge
  «Найди в интернете …», «открой ютуб», …   — в Яндекс Браузере, новой вкладкой
  «Сделай хром основным браузером», «Открывай ссылки в яндексе», «Какой браузер основной»
Браузер по умолчанию в самой Windows не меняется (это ваша настройка Windows).
"""
from __future__ import annotations

import sys

import core
import webopen
from core import Ctx, skill

WORDS = {"яндекс": "yandex", "yandex": "yandex", "хром": "chrome", "гугл": "chrome", "chrome": "chrome", "эдж": "edge",
         "едж": "edge", "edge": "edge"}
_B = r"(яндекс\w*|yandex|гугл хром\w*|хром\w*|chrome|эдж\w*|едж\w*|edge)"


def apply() -> None:
    """«Открой яндекс» / «яндекс браузер» = программа Яндекс Браузер, если она установлена."""
    apps = sys.modules.get("jarvis_plugin_apps")
    exe = webopen.find_exe("yandex")
    if apps and exe:
        for k in ("яндекс", "yandex", "яндекс браузер", "yandex browser", "браузер яндекс"):
            apps.SITES[k] = exe


@core.on_start
def _install() -> None:
    webopen.install()
    apply()
    core.log.info("Browser for links: %s (%s)", webopen.preferred(), webopen.browser_exe() or "Windows default")


def _code(word: str) -> str:
    return next((v for k, v in WORDS.items() if word.startswith(k)), "yandex")


@skill("browser.set", title={"ru": "Основной браузер Джарвиса (где открывать интернет)"},
       patterns={"ru": [rf"^(?:джарвис )?(?:сделай|поставь|назначь) {_B}(?: браузер\w*)? (?:основным|главным|по умолчанию)(?: браузером)?$",
                        rf"^(?:джарвис )?(?:открывай|откывай|открой) (?:все )?(?:ссылки|интернет|сайты|поиск) (?:в|через) {_B}(?: браузер\w*)?$"]},
       examples={"ru": ["Сделай яндекс основным браузером", "Открывай ссылки в хроме"]}, priority=5)
def set_browser(ctx: Ctx) -> str:
    code = _code(ctx.group(1))
    if not webopen.find_exe(code):
        return f"{webopen.NAMES[code]} не нашёл на этом компьютере, сэр."
    core.save_setting("browser", "preferred", code)
    return f"Готово: интернет теперь открываю {webopen.IN_NAMES[code]}."


@skill("browser.which", title={"ru": "Какой браузер основной у Джарвиса"},
       patterns={"ru": [r"^(?:джарвис )?(?:какой|какой у тебя) (?:сейчас )?(?:основной |главный )?браузер(?: основной| главный)?$",
                        r"^(?:джарвис )?в каком браузере (?:ты )?открываешь(?: ссылки| интернет| сайты)?$"]},
       examples={"ru": ["Какой браузер основной", "В каком браузере ты открываешь ссылки"]}, priority=5)
def which_browser(ctx: Ctx) -> str:
    p = webopen.preferred()
    name = webopen.NAMES.get(p, p)
    if p != "default" and not webopen.browser_exe():
        return f"Выбран {name}, но его нет на компьютере: открываю в браузере Windows."
    return f"Интернет открываю {webopen.IN_NAMES.get(p, name)}." if p != "default" else "Открываю ссылки в браузере Windows по умолчанию."


core._LONG_OK.update({"browser.set", "browser.which"})
