"""Голос к executive.py (фаза 6): проекты под целями, задачи проектов, ежедневный отчёт руководителя из 7 пунктов.

«Новый проект сайт портфолио для цели найти работу», «Добавь в проект сайт задачу сверстать главную до пятницы 15.12»,
«Задача сверстать главную готова», «Задача отправить резюме стоит — жду ответа от Ивана», «Мои проекты»,
«Отчёт руководителя» / «Ежедневный отчёт».
"""
import re

import core
import executive as ex
from core import Ctx, skill


@skill("executive.project_add", title={"ru": "Новый проект (можно под цель)"},
       patterns={"ru": [r"^(?:джарвис )?(?:новый|создай|заведи|добавь) проект[:,]? (?P<t>.+?)(?: (?:для|под|по) цел[иь] (?P<g>.+))?$"]},
       examples={"ru": ["Новый проект сайт портфолио для цели найти работу"]}, priority=4)
def project_add(ctx: Ctx) -> str:
    p, new = ex.add_project(ctx.group("t"), ctx.group("g") or "")
    if not new:
        return f"Проект «{p['title']}» уже есть."
    goal = ""
    if ctx.group("g"):
        goal = f" Привязал к цели «{p['goal']}»." if p["goal"] else f" Цели «{ctx.group('g')}» нет — проект пока без цели."
    return f"Проект «{p['title']}» создан.{goal} Какая первая задача?"


@skill("executive.task_add", title={"ru": "Задача в проект (со сроком)"},
       patterns={"ru": [r"^(?:джарвис )?(?:добавь|запиши|поставь) (?:в проект|к проекту|проекту) (?P<p>.+?) задачу[:,]? (?P<t>.+)$",
                        r"^(?:джарвис )?(?:добавь|запиши|поставь) задачу[:,]? (?P<t>.+?) (?:в проект|к проекту) (?P<p>.+)$"]},
       examples={"ru": ["Добавь в проект сайт задачу сверстать главную до 15.12"]}, priority=4)
def task_add(ctx: Ctx) -> str:
    due = ex.parse_due(ctx.text) or ex.parse_due(ctx.norm)
    cut = r"\s*(?:до|к|на)?\s*(?:послезавтра|завтра|сегодня|\d{1,2}[./ ]\d{1,2}(?:[./ ]\d{2,4})?|через \d+ дн\w*)\s*$"
    text = re.sub(cut, "", ctx.group("t")).strip() or ctx.group("t")
    project = re.sub(cut, "", ctx.group("p")).strip() or ctx.group("p")
    t = ex.add_task(project, text, due)
    if not t:
        return f"Проекта «{ctx.group('p')}» нет. Скажите «новый проект {ctx.group('p')}»."
    return f"Задача «{t['text']}» в проекте «{t['project']}»" + (f", срок {t['due']}." if t["due"] else ", без срока.")


@skill("executive.task_done", title={"ru": "Задача проекта выполнена"},
       patterns={"ru": [r"^(?:джарвис )?задача (?P<t>.+?) (?:готова|сделана|выполнена|закрыта)$"]},
       examples={"ru": ["Задача сверстать главную готова"]}, priority=4)
def task_done(ctx: Ctx) -> str:
    st, t = ex.mark(ctx.group("t"))
    if st == "none":
        return f"Открытой задачи «{ctx.group('t')}» в проектах нет."
    if st == "many":
        return "Подходит несколько задач — скажите точнее."
    p = ex.find_project(t["project"])
    done, total, pct = ex.progress(p)
    return f"Отметил. Проект «{t['project']}»: {done} из {total} ({pct}%)."


@skill("executive.task_block", title={"ru": "Задача проекта стоит (и почему)"},
       patterns={"ru": [r"^(?:джарвис )?задача (?P<t>.+?) (?:стоит|заблокирована|застряла)\s*[,:—-]*\s*(?:потому что |так как )?(?P<w>.+)$"]},
       examples={"ru": ["Задача отправить резюме стоит — жду ответа от Ивана"]}, priority=4)
def task_block(ctx: Ctx) -> str:
    raw = re.search(r"(?:стоит|заблокирована|застряла)\s*[,:—–-]*\s*(?:потому что |так как )?(.+)$", ctx.text, re.I)
    why = raw.group(1).strip(" .") if raw else ctx.group("w")
    st, t = ex.mark(ctx.group("t"), done=False, blocked=why)
    if st != "ok":
        return "Такой открытой задачи нет." if st == "none" else "Подходит несколько задач — скажите точнее."
    return f"Записал: «{t['text']}» стоит — {t['blocked']}. Скажу об этом в отчёте."


@skill("executive.projects", title={"ru": "Мои проекты и прогресс"},
       patterns={"ru": [r"^(?:джарвис )?(?:мои|покажи|какие) проекты(?: и прогресс)?\??$"]},
       examples={"ru": ["Мои проекты"]}, priority=4)
def projects(ctx: Ctx) -> str:
    ps = ex.load()
    if not ps:
        return "Проектов нет. Скажите «новый проект …»."
    out = []
    for p in ps:
        done, total, pct = ex.progress(p)
        nxt = next((t["text"] for t in p["tasks"] if not t["done"] and not t.get("blocked")), "")
        out.append(f"«{p['title']}» — {pct}% ({done}/{total})" + (f", дальше: {nxt}" if nxt else ", следующего шага нет"))
    return "Проекты: " + "; ".join(out) + "."


@skill("executive.report", title={"ru": "Ежедневный отчёт руководителя: 7 пунктов"},
       patterns={"ru": [r"^(?:джарвис )?(?:дай |сделай )?(?:ежедневный |дневной )?отч[её]т руководител\w*$",
                        r"^(?:джарвис )?(?:дай |сделай )?ежедневный отч[её]т$"]},
       examples={"ru": ["Отчёт руководителя", "Ежедневный отчёт"]}, priority=2)
def report(ctx: Ctx) -> str:
    return ex.say_report(short=ctx.source == "голос")


core._LONG_OK.update({"executive.project_add", "executive.task_add", "executive.task_done", "executive.task_block",
                      "executive.report"})
