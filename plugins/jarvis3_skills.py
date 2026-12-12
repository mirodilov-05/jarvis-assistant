"""Jarvis 3.0: единый вход для целей. Одна фраза запускает цепочку процесс → инструменты → одобрения,
без ручного вызова модулей.

Команды:
- «Разберись с моей почтой (и подготовь всё необходимое)» — процесс «разбор почты»: синхронизация → важность →
  черновики ответов (уходят в одобрения) → задачи. Ничего не отправляется.
- «Сделай домашку <файл / название из Classroom / текст>» — процесс «домашка»: прочитать → выполнить → проверить →
  сохранить → срок. Ничего не сдаётся.
- «Сдай домашку <id>» — превью, куда и что, и одобрение. Автоматическая сдача не подключена — так и скажу.
- «Что требует внимания» — проактивная сводка сейчас. «Отчёт за неделю».
- «Займись целью: …» — план от ИИ, после «да» процесс с фоновым выполнением безопасных шагов.
- «Выключи (включи) уведомления Джарвиса», «Журнал действий», «Выгрузи память».
Голосом долгая работа идёт в фоне: микрофон не держится, итог Джарвис говорит, когда готово.
"""
import re
import threading

import approvals
import autonomy as au
import core
import homework
import mail_assistant
import proactive
from core import Ctx, skill


def _background(ctx: Ctx, work, started: str) -> str:
    if ctx.source != "голос":
        return work()

    def go():
        try:
            core.speak(work()[:1200], "ru")
        except Exception:  # noqa: BLE001
            core.log.exception("jarvis3 background")
    threading.Thread(target=go, daemon=True, name="jarvis3-work").start()
    return started


def _run_wf(wf: dict) -> str:
    au.tick(wf, budget=len(wf["steps"]))
    wf = next((w for w in au.load() if w["id"] == wf["id"]), wf)
    done = [s["result"].rstrip(".") for s in wf["steps"] if s["status"] == "done" and s.get("tool") != "mail.sync"]
    head = {"done": "Готово, проверено.", "review": "Остановился на ошибке."}.get(wf["status"], au.report(wf))
    text = f"{head} " + ". ".join(x[:1].upper() + x[1:] for x in done) + "." if done else head
    if wf["status"] != "done":
        text += " " + au.report(wf)
    return text + ((" " + approvals.summary()) if wf.get("approvals") else "")


@skill("jarvis3.mail", title={"ru": "Разобраться с почтой: важность, черновики ответов, задачи (без отправки)"},
       patterns={"ru": [r"^(?:джарвис )?(?:разберись|разбери|разбер[её]мся) (?:с )?(?:моей |мою |всей |всю )?почт\w*"
                        r"(?: и (?:подготовь|сделай) (?:вс[её] )?(?:необходимое|нужное|что нужно))?$",
                        r"^(?:джарвис )?(?:подготовь|напиши) (?:черновики )?ответы на (?:мои )?письма$"]},
       examples={"ru": ["Разберись с моей почтой и подготовь всё необходимое", "Подготовь ответы на письма"]}, priority=3)
def mail(ctx: Ctx) -> str:
    return _background(ctx, lambda: _run_wf(mail_assistant.mail_workflow()),
                       "Разбираю почту: синхронизирую, расставлю важность и подготовлю черновики. Ничего не отправлю — скажу итог.")


@skill("jarvis3.mail_triage", title={"ru": "Что важного в почте и что ждёт ответа"},
       patterns={"ru": [r"^(?:джарвис )?(?:что (?:важного |срочного )?(?:в|по) почте|какие письма (?:важные|ждут ответа))\??$"]},
       examples={"ru": ["Что важного в почте"]}, priority=3)
def mail_triage(ctx: Ctx) -> str:
    return mail_assistant.say_triage()


@skill("jarvis3.homework", title={"ru": "Сделать домашнее задание: прочитать, выполнить, проверить, сохранить (без сдачи)"},
       patterns={"ru": [r"^(?:джарвис )?(?:сделай|выполни|реши) (?:мне )?(?:домашку|домашнее задание|задание|домашнюю работу)"
                        r"(?: по| из| про)?[ :]+(?P<src>.{3,})$"]},
       examples={"ru": ["Сделай домашку по алгебре", "Выполни домашнее задание: напиши функцию сортировки на Python"]}, priority=3)
def do_homework(ctx: Ctx) -> str:
    src = ctx.text.split(":", 1)[1].strip() if ":" in ctx.text else ctx.group("src")

    def work():
        wf = au.create(f"домашка {src[:40]}", [{"tool": "homework.do", "args": {"source": src}, "text": "выполнить и проверить"}],
                       goal=f"Домашнее задание: {src[:200]}", kind="homework")
        au.tick(wf, budget=1)
        wf = next(w for w in au.load() if w["id"] == wf["id"])
        return wf["steps"][0]["result"] + ("" if wf["status"] == "done" else " Процесс остановлен на проверке — посмотрите файлы.")
    return _background(ctx, work, "Делаю домашку: прочитаю задание, выполню и проверю. Сдавать не буду — скажу, когда готово.")


@skill("jarvis3.homework_submit", title={"ru": "Сдать домашку — только через одобрение"},
       patterns={"ru": [r"^(?:джарвис )?(?:сдай|отправь|загрузи) (?:домашку|домашнее задание|работу) (?P<id>[0-9a-f]{6})$"]},
       examples={"ru": ["Сдай домашку 1a2b3c"]}, priority=3)
def submit(ctx: Ctx) -> str:
    a = homework.request_submit(ctx.group("id"))
    if not a:
        return f"Домашки {ctx.group('id')} нет."
    return approvals.show(a["n"])


@skill("jarvis3.attention", title={"ru": "Что сейчас требует внимания: сроки, проекты, почта, процессы, компьютер"},
       patterns={"ru": [r"^(?:джарвис )?(?:что (?:сейчас )?требует (?:моего )?внимания|что мне (?:нужно|надо) знать|"
                        r"проверь вс[её]|есть (?:ли )?проблемы)\??$"]},
       examples={"ru": ["Что требует внимания"]}, priority=3)
def attention(ctx: Ctx) -> str:
    return proactive.say_now()


@skill("jarvis3.weekly", title={"ru": "Отчёт за неделю"},
       patterns={"ru": [r"^(?:джарвис )?(?:отч[её]т|итоги|сводка) (?:за|по) недел\w*$"]},
       examples={"ru": ["Отчёт за неделю"]}, priority=3)
def weekly(ctx: Ctx) -> str:
    return proactive.weekly()


@skill("jarvis3.notify_toggle", title={"ru": "Включить или выключить проактивные уведомления"},
       patterns={"ru": [r"^(?:джарвис )?(включи|выключи|отключи) (?:проактивные )?уведомления (?:джарвиса|о важном)$",
                        r"^(?:джарвис )?(включи|выключи|отключи) проактивность$"]},
       examples={"ru": ["Выключи уведомления Джарвиса"]}, priority=3)
def notify_toggle(ctx: Ctx) -> str:
    on = ctx.group(1) == "включи"
    core.save_setting("proactive", "muted", not on)
    return "Буду сам сообщать о важном." if on else "Молчу о важном, пока не попросите. Сводка — «что требует внимания»."


GOAL_BUDGET = re.compile(r",?\s*(?:лимит|не дороже|бюджет)\s*\$?\s*(\d+(?:[.,]\d+)?)\s*(?:\$|долл\w*|бакс\w*)?", re.I)
GOAL_REPEAT = re.compile(r",?\s*(каждый день|ежедневно|каждую неделю|еженедельно|каждый час)", re.I)
GOAL_AT = re.compile(r",?\s*(?:(завтра|сегодня)\s+)?в\s+(\d{1,2})(?:[:.](\d{2}))?(?:\s*час\w*)?(?=$|[,.;\s])", re.I)


def goal_options(text: str) -> tuple[str, dict]:
    """«…, лимит 2 доллара, каждый день в 9» → (цель без условий, {budget_usd, repeat_h, start_at})."""
    import datetime as dt
    opts: dict = {}
    m = GOAL_BUDGET.search(text)
    if m:
        opts["budget_usd"] = float(m.group(1).replace(",", "."))
        text = text[:m.start()] + text[m.end():]
    m = GOAL_REPEAT.search(text)
    if m:
        w = m.group(1).lower()
        opts["repeat_h"] = 1 if "час" in w else 168 if "недел" in w else 24
        text = text[:m.start()] + text[m.end():]
    m = GOAL_AT.search(text)
    if m:
        now = core.now()
        at = now.replace(hour=int(m.group(2)) % 24, minute=int(m.group(3) or 0), second=0, microsecond=0)
        if (m.group(1) or "").lower() == "завтра" or (not m.group(1) and at <= now):
            at += dt.timedelta(days=1)
        opts["start_at"] = at.isoformat(timespec="minutes")
        text = text[:m.start()] + text[m.end():]
    return text.strip(" ,.;"), opts


@skill("jarvis3.goal", title={"ru": "Взять цель: план от ИИ и процесс с фоновым выполнением безопасных шагов"},
       patterns={"ru": [r"^(?:джарвис )?(?:займись|возьмись за|работай над) (?:целью|задачей)[,:]? (?P<g>.{5,})$"]},
       examples={"ru": ["Займись целью: подготовиться к собеседованию в пятницу",
                        "Займись целью: следить за ценами на ноутбук, каждый день в 9, лимит 1 доллар"]}, priority=3)
def goal(ctx: Ctx) -> str:
    raw = ctx.text.split(":", 1)[1].strip() if ":" in ctx.text else ctx.group("g")
    g, opts = goal_options(raw)
    steps = au.plan(g)
    if not steps:
        return "Составить план не смог: ни одна ИИ-модель не ответила. Можно задать шаги самому: «новый процесс …: шаг; шаг»."
    listed = "; ".join(f"{i}. {s}" for i, s in enumerate(steps, 1))
    extra = []
    if "budget_usd" in opts:
        extra.append(f"лимит на ИИ ${opts['budget_usd']:g}")
    if opts.get("start_at"):
        extra.append(f"начну {opts['start_at'][8:10]}.{opts['start_at'][5:7]} в {opts['start_at'][11:16]}")
    if opts.get("repeat_h"):
        extra.append({1: "повтор каждый час", 24: "повтор каждый день", 168: "повтор каждую неделю"}[opts["repeat_h"]])

    def save() -> str:
        wf = au.create(g[:60], steps, goal=g, auto=True, **opts)
        if opts.get("start_at"):
            return f"Взял цель «{g[:60]}». Начну {opts['start_at'].replace('T', ' в ')}; безопасные шаги — сам, рискованные — спрошу."
        return f"Взял цель. {au.tick(wf)} Дальше безопасные шаги делаю сам в фоне, рискованные — спрошу."
    return core.ask_confirm(ctx, f"План: {listed}." + (f" Условия: {', '.join(extra)}." if extra else "")
                            + " Взять в работу? Да или нет.", save)


@skill("jarvis3.attach", title={"ru": "Приложить файл или готовую домашку к письму из одобрений"},
       patterns={"ru": [r"^(?:джарвис )?(?:приложи|прикрепи|добавь) (?:домашку|домашнее задание) (?P<hid>[0-9a-f]{6}) к (?:письму|одобрению) (?:номер |№ ?)?(?P<n>\d+)$",
                        r"^(?:джарвис )?(?:приложи|прикрепи) (?:файл )?(?P<path>[a-z]:.+?) к (?:письму|одобрению) (?:номер )?(?P<n>\d+)$"]},
       examples={"ru": ["Приложи домашку 1a2b3c к письму 4", "Приложи файл D:\\отчёт.pdf к письму 4"]}, priority=3)
def attach(ctx: Ctx) -> str:
    hid = ctx.group("hid")
    if hid:
        rec = homework.get(hid)
        if not rec:
            return f"Домашки {hid} нет."
        path = next((f for f in rec["files"] if f.endswith(".docx")), rec["files"][0])
    else:                                   # шаблон видит текст без знаков препинания — путь берём из исходной фразы
        m = re.search(r"([a-zA-Z]:[\\/].+?)\s+к\s+(?:письму|одобрению)", ctx.text, re.I)
        path = m.group(1).strip(' "«»') if m else ctx.group("path")
    return mail_assistant.attach(int(ctx.group("n")), path)[1]


@skill("jarvis3.audit", title={"ru": "Журнал действий: одобрения, отказы, выполнение"},
       patterns={"ru": [r"^(?:джарвис )?(?:журнал|история) (?:действий|одобрений)$"]},
       examples={"ru": ["Журнал действий"]}, priority=3)
def audit(ctx: Ctx) -> str:
    rows = approvals.audit_tail(8)
    if not rows:
        return "Журнал действий пуст."
    return "Последние действия: " + "; ".join(f"{r['at'][5:16].replace('T', ' ')} {r['event']}"
                                              + (f" ({r.get('kind', '')})" if r.get("kind") else "") for r in rows) + "."


@skill("jarvis3.memory_export", title={"ru": "Выгрузить всю память в файл для просмотра"},
       patterns={"ru": [r"^(?:джарвис )?(?:выгрузи|экспортируй|сохрани в файл) (?:всю |мою )?память$"]},
       examples={"ru": ["Выгрузи память"]}, priority=3)
def memory_export(ctx: Ctx) -> str:
    import memory_layer
    path = memory_layer.export()
    return f"Выгрузил память: {path}. Пароли и ключи в файл не попадают."


core._LONG_OK.update({"jarvis3.attach", "jarvis3.mail", "jarvis3.mail_triage", "jarvis3.homework", "jarvis3.homework_submit",
                      "jarvis3.attention", "jarvis3.weekly", "jarvis3.notify_toggle", "jarvis3.goal", "jarvis3.audit",
                      "jarvis3.memory_export"})

try:
    proactive.start()
except Exception:  # noqa: BLE001
    core.log.exception("proactive start")
