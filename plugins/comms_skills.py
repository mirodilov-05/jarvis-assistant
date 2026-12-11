"""Голос к comms_sync.py (фаза 7): «Синхронизируй почту», «Что из почты нужно сделать»,
«Добавь задачи из почты в дела» (спросит «да»), «Убери задачи из почты», «Какие ящики подключены».
"""
import datetime as dt
import sys

import comms_sync as cs
import core
import executive
from core import Ctx, skill


def _mail_awaiting():
    if not any(ok for _, ok in cs.status()):
        return None
    return cs.awaiting_reply()


if _mail_awaiting not in executive.MESSAGE_SOURCES:
    executive.MESSAGE_SOURCES.append(_mail_awaiting)
cs.start()                                               # только если владелец включил [comms] auto_sync


@skill("comms.sync", title={"ru": "Забрать новые письма (только чтение) и найти в них задачи"},
       patterns={"ru": [r"^(?:джарвис )?(?:синхронизируй|обнови|подтяни) почту$", r"^(?:джарвис )?проверь почту на (?:задачи|сроки|дедлайны)$"]},
       examples={"ru": ["Синхронизируй почту"]}, priority=3)
def sync(ctx: Ctx) -> str:
    res = cs.sync()
    if not res or all(v.startswith("не подключено") for v in res.values()):
        return ("Почта не подключена. Gmail или Outlook — через OAuth-доступ только для чтения (данные кладёте сами в "
                "Диспетчер учётных данных), любой ящик — паролем приложения во вкладке «Подключения».")
    parts = [f"{k}: {v}" for k, v in res.items() if not v.startswith("не подключено")]
    n = len(cs.suggestions())
    return "Почта: " + "; ".join(parts) + (f". Похоже на задачи: {n} — скажите «что из почты нужно сделать»." if n else ". Задач в письмах не нашёл.")


@skill("comms.suggestions", title={"ru": "Задачи и сроки, найденные в письмах"},
       patterns={"ru": [r"^(?:джарвис )?что (?:из почты|в почте|по почте|из писем) (?:нужно |надо )?(?:сделать|сделать по срокам)\??$",
                        r"^(?:джарвис )?(?:задачи|сроки|дедлайны) из (?:почты|писем)$"]},
       examples={"ru": ["Что из почты нужно сделать"]}, priority=3)
def show(ctx: Ctx) -> str:
    s = cs.suggestions()
    if not s:
        return "Новых задач из писем нет."
    rows = [f"{i}. «{x['text']}» от {x['sender']}" + (f", срок {x['due']}" if x["due"] else "") for i, x in enumerate(s[:7], 1)]
    return "Из писем (это предложения, сам ничего не добавлял): " + "; ".join(rows) + ". Добавить в дела — скажите «добавь задачи из почты в дела»."


@skill("comms.accept", title={"ru": "Перенести задачи из писем в дела (спросит «да»)"},
       patterns={"ru": [r"^(?:джарвис )?(?:добавь|перенеси) задачи из (?:почты|писем) в (?:дела|список дел)$"]},
       examples={"ru": ["Добавь задачи из почты в дела"]}, priority=3)
def accept(ctx: Ctx) -> str:
    s = cs.suggestions()
    if not s:
        return "Новых задач из писем нет."

    def go() -> str:
        tasks = sys.modules.get("jarvis_plugin_tasks")
        if tasks is None:
            return "Список дел недоступен."
        for x in s:
            due = dt.datetime.fromisoformat(x["due"] + "T09:00") if x["due"] else None
            tasks.add_task(f"{x['text']} (письмо от {x['sender']})", due)
        cs.resolve([x["key"] for x in s], "accepted")
        return f"Добавил в дела: {len(s)}."
    return core.ask_confirm(ctx, f"Добавить в дела {len(s)} задач из писем? Да или нет.", go)


@skill("comms.dismiss", title={"ru": "Убрать найденные в письмах задачи"},
       patterns={"ru": [r"^(?:джарвис )?(?:убери|отклони|забудь) задачи из (?:почты|писем)$"]},
       examples={"ru": ["Убери задачи из почты"]}, priority=3)
def dismiss(ctx: Ctx) -> str:
    s = cs.suggestions()
    cs.resolve([x["key"] for x in s], "dismissed")
    return f"Убрал {len(s)}." if s else "Убирать нечего."


@skill("comms.status", title={"ru": "Какие почтовые ящики подключены"},
       patterns={"ru": [r"^(?:джарвис )?какие (?:почтовые )?ящики подключены\??$", r"^(?:джарвис )?какая почта подключена\??$"]},
       examples={"ru": ["Какие ящики подключены"]}, priority=3)
def status(ctx: Ctx) -> str:
    st = cs.status()
    on = [n for n, ok in st if ok]
    off = [n for n, ok in st if not ok]
    return ("Подключено: " + (", ".join(on) if on else "ничего")) + (f". Не подключено: {', '.join(off)}." if off else ".")


core._LONG_OK.update({"comms.sync", "comms.suggestions", "comms.accept"})
