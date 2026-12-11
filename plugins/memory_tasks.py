"""Память и дела одним взглядом (Jarvis 2.0, этап 7): навыки поверх memory_layer.py и task_layer.py.

Память:  «Покажи мою память», «Откуда ты знаешь про работу», «Есть ли противоречия в памяти»,
         «Исправь факт 3 на я работаю тимлидом», «Забудь факт 3» (спросит «да»).
Дела:    «Что у меня горит», «Что делать первым», «Все мои сроки», «Откуда срок по математике».
Каждый ответ называет источник: «из Google Classroom», «сказал владелец», «проверенное правило».
"""
from __future__ import annotations

import core
from core import Ctx, skill

core._LONG_OK.update({"memory.where", "memory.fix", "tasks.source"})   # длинная фраза с хвостом — это команда

_NAMES = {"profile": "профиль", "fact": "факты", "episode": "эпизоды", "procedure": "правила и привычки",
          "lesson": "уроки", "task": "дела"}


@skill("memory.overview", title={"ru": "Вся моя память: факты, правила, уроки, дела — сколько и откуда"},
       patterns={"ru": [r"^(?:джарвис )?(?:покажи|открой) (?:мою |всю )?память$", r"^(?:джарвис )?что у тебя в памяти$"]},
       examples={"ru": ["Покажи мою память"]}, priority=5)
def overview(ctx: Ctx) -> str:
    import memory_layer
    s = memory_layer.summary()
    facts = memory_layer.records(("fact",))[-3:]
    text = "В памяти: " + ", ".join(f"{_NAMES[k]} — {v}" for k, v in s.items() if v) + "."
    if facts:
        text += " Последние факты: " + "; ".join(f"№{f.id.split(':')[1]} {f.text}" for f in facts) + "."
    conflicts = memory_layer.conflicts()
    if conflicts:
        text += f" Есть противоречий: {len(conflicts)} — скажите «есть ли противоречия в памяти»."
    return text if any(s.values()) else "Память пока пустая."


@skill("memory.where", title={"ru": "Откуда ты это знаешь (источник и дата)"},
       patterns={"ru": [r"^(?:джарвис )?откуда ты (?:это )?знаешь(?: (?:про|о|об|что) (?P<q>.+))?\??$"]},
       examples={"ru": ["Откуда ты знаешь про мою работу"]}, priority=5)
def where(ctx: Ctx) -> str:
    import memory_layer
    q = ctx.group("q") or ""
    if not q:
        h = core.read_history(1)
        q = (h[-1].get("reply", "") if h else "")
    found = memory_layer.search(q, ("profile", "fact", "procedure", "lesson", "task"), 3)
    if not found:
        return "Ничего такого в памяти нет — значит, я это не запоминал (мог ответить ИИ по общим знаниям)."
    return "Вот откуда: " + " ".join(memory_layer.describe(r) + "." for r in found)


@skill("memory.conflicts", title={"ru": "Есть ли противоречия в памяти"},
       patterns={"ru": [r"^(?:джарвис )?(?:есть ли |найди )?противоречи\w* в (?:моей )?памяти\??$",
                        r"^(?:джарвис )?проверь (?:мою )?память$"]},
       examples={"ru": ["Есть ли противоречия в памяти"]}, priority=5)
def conflicts(ctx: Ctx) -> str:
    import memory_layer
    pairs = memory_layer.conflicts()
    if not pairs:
        return "Противоречий нет: факты об одном и том же не спорят друг с другом."
    a, b = pairs[0]
    more = f" И ещё {len(pairs) - 1}." if len(pairs) > 1 else ""
    return (f"Спорят: №{a.id.split(':')[1]} «{a.text}» ({a.created[:10]}) и №{b.id.split(':')[1]} «{b.text}» ({b.created[:10]}). "
            f"Какой верный? Скажите «забудь факт N» для неверного.{more}")


@skill("memory.fix", title={"ru": "Исправить факт по номеру"},
       patterns={"ru": [r"^(?:джарвис )?исправь факт (?:номер |№ ?)?(?P<n>\d+) на (?P<t>.+)$"]},
       examples={"ru": ["Исправь факт 3 на я работаю тимлидом"]}, priority=5)
def fix(ctx: Ctx) -> str:
    import memory_layer
    try:
        rec = memory_layer.correct(f"fact:{ctx.group('n')}", ctx.group("t"))
    except ValueError:
        return "Это похоже на пароль, ключ или код — такое я не запоминаю."
    return f"Исправил: теперь «{rec.text}»." if rec else f"Факта №{ctx.group('n')} нет."


@skill("memory.forget_fact", title={"ru": "Забыть факт по номеру (спросит «да»)"},
       patterns={"ru": [r"^(?:джарвис )?забудь факт (?:номер |№ ?)?(?P<n>\d+)$"]},
       examples={"ru": ["Забудь факт 3"]}, priority=5)
def forget_fact(ctx: Ctx) -> str:
    import memory_layer
    n = ctx.group("n")
    rec = next((r for r in memory_layer.records(("fact",)) if r.id == f"fact:{n}"), None)
    if not rec:
        return f"Факта №{n} нет."
    return core.ask_confirm(ctx, f"Забыть факт №{n} «{rec.text}»? Да или нет.",
                            lambda: "Забыл." if memory_layer.forget(rec.id) else "Не получилось забыть.")


@skill("tasks.burning", title={"ru": "Что у меня горит: просрочки, сроки сегодня, пересечения в плане"},
       patterns={"ru": [r"^(?:джарвис )?что (?:у меня )?(?:горит|срочно|срочное)\??$", r"^(?:джарвис )?сводка (?:по )?дел\w*$"]},
       examples={"ru": ["Что у меня горит"]}, priority=5)
def burning(ctx: Ctx) -> str:
    import task_layer
    return task_layer.brief()


@skill("tasks.priority", title={"ru": "Что делать первым (и почему)"},
       patterns={"ru": [r"^(?:джарвис )?что (?:мне )?делать (?:сначала|первым|в первую очередь)\??$",
                        r"^(?:джарвис )?что (?:сейчас )?(?:важнее|приоритетнее)\??$"]},
       examples={"ru": ["Что делать первым"]}, priority=5)
def priority(ctx: Ctx) -> str:
    import task_layer
    top = task_layer.priorities(limit=3)
    if not top:
        return "Открытых дел нет."
    return "По порядку: " + " ".join(f"{i}) {x.text[:60]} — {why}." for i, (x, why) in enumerate(top, 1))


@skill("tasks.all_due", title={"ru": "Все мои сроки из всех списков (дела, домашка, план, напоминания)"},
       patterns={"ru": [r"^(?:джарвис )?(?:все )?мои (?:сроки|дедлайны)$", r"^(?:джарвис )?все (?:мои )?дела и сроки$"]},
       examples={"ru": ["Все мои сроки"]}, priority=5)
def all_due(ctx: Ctx) -> str:
    import task_layer
    items = task_layer.upcoming(14)
    if not items:
        return "На две недели вперёд сроков нет."
    return f"Сроки на две недели ({len(items)}): " + "; ".join(
        f"{x.text[:50]} — {x.due[:16].replace('T', ' ')} ({x.source})" for x in items[:8]) + "."


@skill("tasks.source", title={"ru": "Откуда этот срок или дело"},
       patterns={"ru": [r"^(?:джарвис )?откуда (?:этот |взялся |взялось )?(?:срок|дедлайн|дело|задание)(?: (?:по|про|для) (?P<q>.+))?\??$"]},
       examples={"ru": ["Откуда срок по математике"]}, priority=5)
def source(ctx: Ctx) -> str:
    import task_layer
    q = ctx.group("q") or ""
    found = task_layer.find(q) if q else task_layer.priorities(limit=1) and [task_layer.priorities(limit=1)[0][0]]
    if not found:
        return f"Не нашёл дела про «{q}»."
    return " ".join(task_layer.provenance(x) for x in found[:2])


# ---- Jarvis 2.0, фазы 4–5: забыть по теме, убрать повторы, срок хранения --------------------------------------------
@skill("memory.forget_about", title={"ru": "Забыть всё про тему (покажет, что именно, и спросит «да»)"},
       patterns={"ru": [r"^(?:джарвис )?(?:забудь|удали из памяти|сотри из памяти) (?:всё|все) (?:про|о|об|что связано с) (?P<q>.+)$"]},
       examples={"ru": ["Забудь всё про машину"]}, priority=5)
def forget_about(ctx: Ctx) -> str:
    import memory_layer
    found = memory_layer.find(ctx.group("q"))
    if not found:
        return f"Про «{ctx.group('q')}» в памяти ничего нет."
    listed = "; ".join(f"«{r.text[:80]}»" for r in found[:5]) + (f" и ещё {len(found) - 5}" if len(found) > 5 else "")

    def go() -> str:
        done = sum(1 for r in found if memory_layer.forget(r.id))
        return f"Забыл {done} из {len(found)}."
    return core.ask_confirm(ctx, f"Нашёл {len(found)}: {listed}. Забыть это? Да или нет.", go)


@skill("memory.dedup", title={"ru": "Убрать повторы в памяти (спросит «да»)"},
       patterns={"ru": [r"^(?:джарвис )?(?:убери|почисти|удали) (?:повтор\w*|дубл\w*) (?:в|из) памят\w*$"]},
       examples={"ru": ["Убери повторы в памяти"]}, priority=5)
def dedup(ctx: Ctx) -> str:
    import memory_layer
    pairs = memory_layer.duplicates()
    if not pairs:
        return "Повторов в памяти нет."
    return core.ask_confirm(ctx, f"Повторов: {len(pairs)} (например «{pairs[0][1].text[:60]}»). Убрать лишние копии? Да или нет.",
                            lambda: f"Убрал {sum(1 for _, extra in pairs if memory_layer.forget(extra.id))} повторов.")


@skill("memory.retention", title={"ru": "Почистить старые эпизоды по сроку хранения (спросит «да»)"},
       patterns={"ru": [r"^(?:джарвис )?(?:почисти|очисти) старую (?:память|историю)(?: старше (?P<d>\d+) дн\w*)?$"]},
       examples={"ru": ["Почисти старую память"]}, priority=5)
def retention(ctx: Ctx) -> str:
    import memory_layer
    days = int(ctx.group("d") or core.setting("memory", "episode_days", 180))
    ids = memory_layer.old_episodes(days)
    if not ids:
        return f"Эпизодов старше {days} дней нет."
    return core.ask_confirm(ctx, f"Эпизодов старше {days} дней: {len(ids)}. Факты, правила и дела не трогаю. Удалить эпизоды? Да или нет.",
                            lambda: f"Удалил {memory_layer.drop_episodes(ids)} старых эпизодов.")


core._LONG_OK.update({"memory.forget_about"})
