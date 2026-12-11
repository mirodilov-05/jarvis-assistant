"""Рабочие пространства «Работа» и «Учёба» голосом (логика — workspaces.py в корне).

«Что у меня по работе / по учёбе», «текущий проект …», «текущий урок …», «добавь материал по учёбе …»,
«найди письмо от университета и добавь дедлайн в план», «найди документ по проекту и подготовь краткий отчёт»,
«подготовь письмо преподавателю …, но не отправляй», «отправь черновик» (только после «да»).
"""
import re

import core
import workspaces as ws
from core import Ctx, skill

_SPACE = {"работ": "work", "проект": "work", "учеб": "study", "учёб": "study", "урок": "study", "предмет": "study"}


def _space(word: str) -> str:
    w = (word or "").lower()
    return next((v for k, v in _SPACE.items() if w.startswith(k)), "work")


@skill(
    "workspace.overview",
    title={"ru": "Что у меня по работе или по учёбе (сроки с источником, черновики, материалы)"},
    patterns={"ru": [r"^(?:джарвис )?(?:что|чего) (?:у меня )?(?:сейчас |сегодня )?(?:есть )?по (работе|учебе|учёбе|проекту|урокам|учебным делам)\??$",
                     r"^(?:джарвис )?(?:покажи|открой) (?:мо[её] )?(?:рабочее|учебное) (?:пространство|место)$"]},
    examples={"ru": ["Что у меня по работе?", "Что у меня по учёбе?"]},
    priority=3,
)
def overview(ctx: Ctx) -> str:
    word = ctx.match.group(1) if ctx.match.groups() and ctx.match.group(1) else ("учеб" if "учебн" in ctx.norm else "работ")
    return ws.overview(_space(word))


@skill(
    "workspace.focus",
    title={"ru": "Задать текущий проект или урок"},
    patterns={"ru": [r"^(?:джарвис )?(?:текущий|мой|сейчас) (проект|урок|предмет)(?: сейчас)?(?: это| —| -|:)? (.+)$",
                     r"^(?:джарвис )?(?:я )?(?:работаю над|занимаюсь) проектом (.+)$"]},
    examples={"ru": ["Текущий проект сайт магазина", "Текущий урок линейная алгебра"]},
    priority=3,
)
def focus(ctx: Ctx) -> str:
    g = ctx.match.groups()
    if len(g) == 1:
        return ws.set_focus("work", g[0])
    return ws.set_focus(_space(g[0]), g[1])


@skill(
    "workspace.material",
    title={"ru": "Добавить материал в рабочее пространство"},
    patterns={"ru": [r"^(?:джарвис )?(?:добавь|запиши|сохрани) материал (?:по|для|в) (работ\w*|учеб\w*|учёб\w*|проект\w*|урок\w*)\s*:?\s*(.+)$"]},
    examples={"ru": ["Добавь материал по учёбе лекция 5 про матрицы"]},
    priority=3,
)
def material(ctx: Ctx) -> str:
    return ws.add_material(_space(ctx.match.group(1)), ctx.match.group(2))


MAIL_DEADLINE = re.compile(
    r"^(?:джарвис )?(?:открой (?:браузер|почту)\w*[, ]+)?(?:найди|поищи|проверь) (?:письмо|письма|почту) от (.+?)"
    r"(?:[, ]+(?:и )?(?:проверь|посмотри|узнай|найди) (?:срок|дедлайн|дату)\w*)?"
    r"(?:[, ]+(?:и )?(?:добавь|запиши|внеси|поставь) (?:(?:этот |его )?(?:дедлайн|срок|дело|задачу)\w* )?(?:в )?(?:мой |мои )?(?:план|дела|список дел|задачи|календарь)\w*)$")


@skill(
    "workspace.mail_deadline",
    title={"ru": "Найти письмо (от университета), достать срок с источником и добавить дедлайн в план"},
    patterns={"ru": [MAIL_DEADLINE.pattern,
                     r"^(?:джарвис )?(?:добавь|запиши) (?:в план )?(?:дедлайн|срок) из письма от (.+?)(?: в (?:мой )?план)?$"]},
    examples={"ru": ["Найди письмо от университета, проверь срок и добавь дедлайн в мой план"]},
    priority=3,
)
def mail_deadline(ctx: Ctx) -> str:
    who = ctx.match.group(1).strip(" ,.")
    return _say(ws.deadline_from_mail(who, "study" if re.search(r"универ|вуз|институт|кафедр|деканат|преподав", who) else
                                      (ws.current_space() or "study")), ctx)


DOC_REPORT = re.compile(
    r"^(?:джарвис )?(?:открой (?:гугл докс|google docs|гугл документы|документы)\w*[, ]+)?(?:найди|поищи) документ\w* (?:по|про|о) (.+?)"
    r"[, ]+(?:и )?(?:подготовь|сделай|составь|напиши) (?:краткий |короткий )?(?:отчет|отчёт|сводку)\w*$")


@skill(
    "workspace.report",
    title={"ru": "Найти документ по проекту и подготовить черновик краткого отчёта (без додумывания)"},
    patterns={"ru": [DOC_REPORT.pattern,
                     r"^(?:джарвис )?(?:подготовь|сделай|составь) (?:краткий |короткий )?(?:отчет|отчёт) (?:по|про) (.+)$"]},
    examples={"ru": ["Найди документ по проекту и подготовь краткий отчёт", "Подготовь краткий отчёт по проекту"]},
    priority=3,
)
def report(ctx: Ctx) -> str:
    q = ctx.match.group(1).strip(" ,.")
    if re.fullmatch(r"(?:моему |текущему |этому )?проекту", q):
        q = ""                                        # «по проекту» = текущий проект пространства «Работа»
    return _say(ws.project_report(re.sub(r"^проекту?\s+", "", q), "work"), ctx)


@skill(
    "workspace.draft_email",
    title={"ru": "Подготовить черновик письма (не отправлять)"},
    # «Подготовь письмо …» — всегда черновик; «напиши/составь письмо …» — только с «черновик» или «не отправляй»,
    # иначе это просьба написать текст (assist.write).
    patterns={"ru": [r"^(?:джарвис )?(?:подготовь (?:черновик )?|(?:напиши|составь|сделай) черновик )(?:письм[оа]|имейл|email) (?:для )?(.+?)"
                     r"(?:[,]? (?:о|об|про|по поводу|насчет|насчёт|с вопросом о|с вопросом про) (.+?))?"
                     r"(?:[,]? (?:но |и )?(?:не отправляй|без отправки|пока не отправляй|только черновик))?$",
                     r"^(?:джарвис )?(?:напиши|составь|сделай) (?:письм[оа]|имейл|email) (?:для )?(.+?)"
                     r"(?:[,]? (?:о|об|про|по поводу|насчет|насчёт|с вопросом о|с вопросом про) (.+?))?"
                     r"[,]? (?:но |и )?(?:не отправляй|без отправки|пока не отправляй|только черновик)$"]},
    examples={"ru": ["Подготовь письмо преподавателю, но не отправляй",
                     "Напиши письмо преподавателю про перенос сдачи курсовой, но не отправляй"]},
    priority=3,
)
def draft_email(ctx: Ctx) -> str:
    who = ctx.match.group(1).strip(" ,.")
    about = (ctx.match.group(2) or "").strip(" ,.")
    if re.search(r"\bне отправляй\b", who):
        who = re.split(r"[,]? (?:но |и )?(?:не отправляй|пока не отправляй)", who)[0]
    space = "study" if ws.TEACHER_RX.search(who) else (ws.current_space() or "work")
    addr = ws._address(ctx.text)                         # адрес прямо в команде («… на ivanov@uni.edu»)
    if forbidden_request(ctx.text):
        from cognition.intent_engine import FORBIDDEN_REPLY
        return FORBIDDEN_REPLY
    return _say(ws.draft_email(f"{who} {addr}".strip() if addr else who, about, space), ctx)


def forbidden_request(text: str) -> bool:
    return ws.forbidden(text)


@skill(
    "workspace.recipient",
    title={"ru": "Указать адрес в черновике письма"},
    patterns={"ru": [r"^(?:джарвис )?(?:адрес|почта) (?:преподавателя|получателя|для письма)\s*:?\s*(.+)$"]},
    examples={"ru": ["Адрес преподавателя teacher@uni.example"]},
    priority=3,
)
def recipient(ctx: Ctx):
    addr = ws._address(ctx.text)                         # в norm «@» и точки уже стёрты — адрес берём из исходной фразы
    return ws.set_recipient(addr) if addr else None


@skill(
    "workspace.send_draft",
    title={"ru": "Отправить готовый черновик письма (только после «да»)"},
    patterns={"ru": [r"^(?:джарвис )?(?:отправь|отошли|пошли) (?:мой |последний |этот )?черновик(?: письма)?$",
                     r"^(?:джарвис )?(?:отправь|отошли) (?:это |подготовленное )?письмо преподавателю$"]},
    examples={"ru": ["Отправь черновик"]},
    priority=3,
)
def send_draft(ctx: Ctx) -> str:
    return ws.send_draft(ctx)


def _say(res, ctx: Ctx) -> str:
    core.LAST_ACTION["workspace"] = res.to_dict()          # доказательство для агента / журнала: статус и evidence
    if res.status == "failed":
        core.LAST_ACTION["failed"] = True
    return res.summary


# Сценарии 1 и 2 — одна просьба из нескольких глаголов («найди …, проверь … и добавь …»). Цепочка core.route разрезала бы
# её на независимые шаги, поэтому эти две формы перехватываются целиком до разрезания (core.INTERCEPTS).
def _whole_request(text: str, lang: str, source: str):
    norm = core.normalize(text, "ru").strip(" .!?")
    for rx, fn in ((MAIL_DEADLINE, mail_deadline), (DOC_REPORT, report)):
        m = rx.search(norm)
        if m:
            ctx = Ctx(text=text, lang=lang, source=source, config=core.CONFIG, match=m, norm=norm)
            core.LAST_ACTION.update(skill=f"workspace.{'mail_deadline' if fn is mail_deadline else 'report'}", tools="")
            return fn(ctx)
    return None


core.INTERCEPTS[:] = [h for h in core.INTERCEPTS if getattr(h, "__name__", "") != "_whole_request"]
core.INTERCEPTS.append(_whole_request)
# Длинные фразы (больше 5 слов) доходят только до навыков из _LONG_OK — сценарии 1, 2, 6 и «добавь материал» длинные.
core._LONG_OK.update({"workspace.draft_email", "workspace.material", "workspace.report", "workspace.mail_deadline",
                      "workspace.recipient", "workspace.focus"})
