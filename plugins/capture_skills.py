"""Сбор задач из переписки (capture.py) и самопересмотр целей (autonomy.review_goals) — голосом, в окне и в боте.

«Собери задачи из сообщений» — проход сейчас; «Что ты записал из сообщений» — последние записи;
«Выключи сбор задач» / «Включи сбор задач»; «Пересмотри мои цели» — застрявшие цели получат новый план.
Кнопки в боте: «Убрать» / «Записать» / «Не надо» (cap:…), «Принять» / «Оставить как есть» (goal:…).
Фон: сбор каждые [capture] interval_min минут, пересмотр целей — раз в 6 часов.
"""
import threading
import time

import autonomy as au
import capture
import core
from core import Ctx, skill


def _register_buttons() -> None:
    try:
        import remote_bot
        remote_bot.BUTTONS["cap:"] = capture.button
        remote_bot.BUTTONS["goal:"] = lambda data: (au.accept_proposal if data.startswith("goal:accept:") else au.keep_plan)(data.split(":", 2)[2])
    except Exception:  # noqa: BLE001
        core.log.exception("capture buttons")


_register_buttons()


@core.on_start
def _background() -> None:
    capture.start()
    stop = threading.Event()
    time.sleep(300)
    while not stop.is_set():
        try:
            au.review_goals(tell=capture.tell)
        except Exception:  # noqa: BLE001
            core.log.exception("goal review failed")
        stop.wait(6 * 3600)


def _fmt(r: dict) -> str:
    st = {"added": "записано", "suggested": "ждёт ответа", "removed": "убрано", "rejected": "отклонено"}.get(r["status"], r["status"])
    return f"{r['task']} ({st})"


@skill("capture.scan", title={"ru": "Собрать задачи из сообщений и почты сейчас"},
       patterns={"ru": [r"^(?:джарвис )?(?:собери|найди|проверь) (?:задачи|дела|дедлайны|сроки) (?:из|в) (?:сообщени\w*|переписк\w*|почт\w*|чат\w*|телеграм\w*|ватсап\w*)$"]},
       examples={"ru": ["Собери задачи из сообщений"]}, priority=4)
def scan_now(ctx: Ctx) -> str:
    new = capture.scan()
    if not new:
        return "Новых дел в сообщениях, почте и Classroom не нашёл."
    added = [r for r in new if r["status"] == "added"]
    sugg = [r for r in new if r["status"] == "suggested"]
    parts = []
    if added:
        parts.append("Записал: " + "; ".join(r["task"] for r in added[:5]) + ".")
    if sugg:
        parts.append("Похоже на дела (без срока, спрошу в Telegram): " + "; ".join(r["task"] for r in sugg[:5]) + ".")
    return " ".join(parts)


@skill("capture.list", title={"ru": "Что Джарвис записал из сообщений"},
       patterns={"ru": [r"^(?:джарвис )?(?:что|какие дела) ты (?:записал|нашёл|нашел) (?:из|в) (?:сообщени\w*|переписк\w*|почт\w*)\??$"]},
       examples={"ru": ["Что ты записал из сообщений?"]}, priority=4)
def list_captured(ctx: Ctx) -> str:
    log = capture.load()["log"][-8:]
    if not log:
        return "Пока ничего не записывал из сообщений."
    return "Последнее: " + "; ".join(_fmt(r) for r in reversed(log)) + "."


@skill("capture.toggle", title={"ru": "Включить или выключить сбор задач из сообщений"},
       patterns={"ru": [r"^(?:джарвис )?(?P<on>включи|выключи|останови) (?:сбор|запись) (?:задач|дел)(?: из сообщений)?$"]},
       examples={"ru": ["Выключи сбор задач"]}, priority=4)
def toggle(ctx: Ctx) -> str:
    on = ctx.group("on") == "включи"
    core.save_setting("capture", "enabled", on)
    return "Буду сам записывать дела из сообщений и почты." if on else "Больше не записываю дела из сообщений."


@skill("autonomy.review", title={"ru": "Пересмотреть застрявшие цели (новый план — после «Принять»)"},
       patterns={"ru": [r"^(?:джарвис )?(?:пересмотри|перепланируй|обнови план\w*) (?:мои )?(?:цели|задачи|процессы)$"]},
       examples={"ru": ["Пересмотри мои цели"]}, priority=3)
def review(ctx: Ctx) -> str:
    got = au.review_goals(tell=capture.tell)
    if not got:
        return "Застрявших целей нет — все идут по плану или ждут вашего шага меньше суток."
    wf = got[0]
    listed = "; ".join(f"{i}. {t}" for i, t in enumerate(wf["proposal"]["labels"], 1))
    return core.ask_confirm(ctx, f"Цель «{wf['title']}» застряла ({wf['proposal']['why']}). Новый план: {listed}. Принять? Да или нет.",
                            lambda: au.accept_proposal(wf["id"]))
