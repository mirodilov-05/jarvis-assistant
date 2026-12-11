"""Голос к screen_privacy.py (фаза 8): что Джарвису можно смотреть на экране и куда отправлять.

«Не смотри программу Steam», «Можно смотреть Steam», «Не смотри окна со словом зарплата»,
«Запрети отправлять экран в облако» / «Разреши …», «Запрети смотреть экран» / «Разреши смотреть экран»,
«Настройки приватности экрана», «Что ты смотрел на экране», «Удали историю экрана» (спросит «да»).
"""
import core
import screen_privacy as sp
from core import Ctx, skill


@skill("privacy.deny_app", title={"ru": "Никогда не смотреть программу на экране"},
       patterns={"ru": [r"^(?:джарвис )?(?:не смотри|никогда не смотри|не показывай себе) (?:программу|приложение) (?P<a>.+)$"]},
       examples={"ru": ["Не смотри программу Steam"]}, priority=3)
def deny_app(ctx: Ctx) -> str:
    s = sp.add_to("deny_apps", ctx.group("a"))
    return f"Хорошо, {s['deny_apps'][-1]} больше не смотрю."


@skill("privacy.allow_app", title={"ru": "Снова разрешить смотреть программу"},
       patterns={"ru": [r"^(?:джарвис )?(?:можно смотреть|разреши смотреть) (?:программу |приложение )?(?P<a>(?!экран$).+)$"]},
       examples={"ru": ["Можно смотреть Steam"]}, priority=3)
def allow_app(ctx: Ctx) -> str:
    sp.remove_from("deny_apps", ctx.group("a"))
    return f"Хорошо, {sp._exe(ctx.group('a'))} снова можно смотреть, когда попросите."


@skill("privacy.deny_word", title={"ru": "Не смотреть окна с этим словом в заголовке"},
       patterns={"ru": [r"^(?:джарвис )?не смотри окна (?:со словом|где есть|с) (?P<w>.+)$"]},
       examples={"ru": ["Не смотри окна со словом зарплата"]}, priority=3)
def deny_word(ctx: Ctx) -> str:
    sp.add_to("deny_words", ctx.group("w"))
    return f"Окна, где в заголовке «{ctx.group('w')}», смотреть не буду."


@skill("privacy.cloud", title={"ru": "Разрешить или запретить отправлять снимок экрана в облако"},
       patterns={"ru": [r"^(?:джарвис )?(запрети|разреши) отправлять экран в облако$"]},
       examples={"ru": ["Запрети отправлять экран в облако"]}, priority=3)
def cloud(ctx: Ctx) -> str:
    on = ctx.group(1) == "разреши"
    sp.update(cloud=on)
    return "Снимки экрана можно отправлять облачной модели." if on else "Экран в облако больше не отправляю — только локальная модель."


@skill("privacy.mode", title={"ru": "Включить или выключить просмотр экрана совсем"},
       patterns={"ru": [r"^(?:джарвис )?(запрети|разреши) смотреть (?:на )?(?:мой )?экран$"]},
       examples={"ru": ["Запрети смотреть экран"]}, priority=3)
def mode(ctx: Ctx) -> str:
    on = ctx.group(1) == "разреши"
    sp.update(mode="on_request" if on else "off")
    return "Смотрю экран только когда попросите." if on else "Экран не смотрю совсем, пока не разрешите."


@skill("privacy.show", title={"ru": "Настройки приватности экрана"},
       patterns={"ru": [r"^(?:джарвис )?(?:настройки|правила) приватности(?: экрана)?$"]},
       examples={"ru": ["Настройки приватности экрана"]}, priority=3)
def show(ctx: Ctx) -> str:
    s = sp.settings()
    allow = f" Смотрю только: {', '.join(s['allow_apps'])}." if s["allow_apps"] else ""
    return (("Экран смотрю только по просьбе." if s["mode"] == "on_request" else "Просмотр экрана выключен.")
            + f" Не смотрю программы: {', '.join(s['deny_apps'])}. Не смотрю окна со словами: {', '.join(s['deny_words'][:8])}"
            + ("…" if len(s["deny_words"]) > 8 else "") + "." + allow
            + (" В облако отправлять можно." if s["cloud"] else " В облако не отправляю.")
            + (" Журнал обращений веду, картинки не храню." if s["history"] else " Журнал не веду."))


@skill("privacy.history", title={"ru": "Когда и что Джарвис смотрел на экране"},
       patterns={"ru": [r"^(?:джарвис )?(?:что ты смотрел на экране|история (?:просмотра )?экрана)\??$"]},
       examples={"ru": ["Что ты смотрел на экране"]}, priority=3)
def history(ctx: Ctx) -> str:
    h = sp.history(5)
    if not h:
        return "Журнал пуст."
    rows = [f"{r['at'][5:16].replace('T', ' ')} {r['app'] or r['title'] or 'окно'}"
            + (f" → {r['where']}" if r["allowed"] else " — отказал") for r in h]
    return "Последние обращения к экрану: " + "; ".join(rows) + ". Снимки не сохранялись."


@skill("privacy.clear", title={"ru": "Удалить историю обращений к экрану (спросит «да»)"},
       patterns={"ru": [r"^(?:джарвис )?(?:удали|очисти|сотри) историю (?:просмотра )?экрана$"]},
       examples={"ru": ["Удали историю экрана"]}, priority=3)
def clear(ctx: Ctx) -> str:
    n = len(sp.history(10 ** 6))
    if not n:
        return "Журнал и так пуст."
    return core.ask_confirm(ctx, f"Удалить журнал обращений к экрану ({n} записей)? Да или нет.",
                            lambda: f"Удалил {sp.clear_history()} записей.")


core._LONG_OK.update({"privacy.deny_app", "privacy.deny_word", "privacy.cloud"})


@skill("browser.automation_status", title={"ru": "Могу ли я сам управлять браузером (Playwright)"},
       patterns={"ru": [r"^(?:джарвис )?(?:можешь|умеешь) (?:сам )?управлять браузером\??$"]},
       examples={"ru": ["Можешь управлять браузером"]}, priority=3)
def browser_status(ctx: Ctx) -> str:
    import browser_automation
    return browser_automation.status()
