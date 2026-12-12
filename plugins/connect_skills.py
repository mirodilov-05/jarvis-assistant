"""Голосом: «Проверь подключения» — что из ключей и аккаунтов готово и чего не хватает; «Проверь ключи по-настоящему» —
то же с живым запросом к каждой модели; «Как подключить ключи» — где мастер. Ключи голосом не принимаются никогда:
их вводит владелец в «Подключить ключи и почту.bat» или в «Настройки → Ключи»."""
import threading

import connect_setup as cs
import core
from core import Ctx, skill


@skill("connect.status", title={"ru": "Что подключено: ИИ-ключи, почта, Telegram-бот, облако, браузер"},
       patterns={"ru": [r"^(?:джарвис )?(?:проверь|покажи|какие) (?:все )?(?:подключения|ключи|интеграции)(?: подключены| есть)?\??$",
                        r"^(?:джарвис )?что (?:у тебя )?(?:подключено|не подключено)\??$"]},
       examples={"ru": ["Проверь подключения", "Что подключено"]}, priority=3)
def status(ctx: Ctx) -> str:
    return cs.say_status(live=False)


@skill("connect.live_check", title={"ru": "Проверить ИИ-ключи настоящим запросом к каждой модели"},
       patterns={"ru": [r"^(?:джарвис )?проверь (?:ключи|модели|подключения) (?:по-настоящему|по настоящему|вживую|запросом)$"]},
       examples={"ru": ["Проверь ключи по-настоящему"]}, priority=3)
def live_check(ctx: Ctx) -> str:
    def text() -> str:
        rows = [(cs.TITLE[n], *cs.check_ai(n)) for n in cs.AI]
        return "Ключи: " + "; ".join(f"{t} — {why}" for t, ok, why in rows) + "."
    if ctx.source != "голос":
        return text()
    threading.Thread(target=lambda: core.speak(text(), "ru"), daemon=True, name="connect-check").start()
    return "Проверяю каждую модель коротким запросом, скажу результат."


@skill("connect.howto", title={"ru": "Как подключить API-ключи и почту"},
       patterns={"ru": [r"^(?:джарвис )?(?:как|где) (?:подключить|добавить|ввести) (?:api )?(?:ключи|ключ|почту|апи)\??$"]},
       examples={"ru": ["Как подключить ключи"]}, priority=3)
def howto(ctx: Ctx) -> str:
    return ("Ключи вводите сами, голосом я их не принимаю. Запустите «Подключить ключи и почту.bat» в папке Джарвиса "
            "или откройте «Настройки → Ключи». Каждый ключ я сразу проверю запросом. Пошагово написано в docs/КЛЮЧИ.md.")


core._LONG_OK.update({"connect.status", "connect.live_check", "connect.howto"})
