"""Learning from corrections: «проведи ночную рефлексию», «как ты учишься», «что ты выучил»."""
from learning import autolearn, evaluation, reflection
from core import Ctx, skill, on_start


@on_start
def _start_learning():
    reflection.start_scheduler()


@skill(
    "learning.reflect",
    title={"ru": "Ночная рефлексия: разобрать поправки за сегодня"},
    patterns={"ru": [r"^(?:джарвис )?(?:проведи|запусти|сделай) (?:ночную )?рефлексию$"]},
    examples={"ru": ["Проведи ночную рефлексию"]},
    priority=4,
)
def reflect_now(ctx: Ctx) -> str:
    return reflection.reflect()["message"]


@skill(
    "learning.metrics",
    title={"ru": "Учится ли Джарвис на поправках"},
    patterns={"ru": [r"^(?:джарвис )?(?:как ты учишься|учишься ли|что ты выучил|метрики обучения|статистика обучения)$"]},
    examples={"ru": ["Как ты учишься"]},
    priority=4,
)
def metrics_say(ctx: Ctx) -> str:
    m = evaluation.metrics()
    learned = len(autolearn.aliases(500))
    return (f"Поправок и своих ошибок было {m['corrections_detected']}, уроков {m['lessons_learned']}, "
            f"выученных фраз {learned}. Повторных ошибок {m['repeat_mistake_rate']} процентов. Чем ниже, тем лучше.")


@skill(
    "learning.aliases",
    title={"ru": "Какие фразы Джарвис выучил сам"},
    patterns={"ru": [r"^(?:джарвис )?(?:что ты выучил сам|какие фразы ты выучил|что ты запомнил из ошибок)$"]},
    examples={"ru": ["Что ты выучил сам"]},
    priority=4,
)
def aliases_say(ctx: Ctx) -> str:
    rows = autolearn.aliases(5)
    if not rows:
        return ("Пока ничего. Если я не пойму фразу, скажите то же другими словами: "
                "я запомню, что значила первая.")
    return "Я выучил: " + "; ".join(f"«{r['phrase']}» значит «{r['means']}»" for r in rows) + "."


@skill(
    "learning.forget_alias",
    title={"ru": "Забыть последнюю выученную фразу"},
    patterns={"ru": [r"^(?:джарвис )?(?:забудь|отмени) (?:последнее|это) (?:обучение|правило)$",
                     r"^(?:джарвис )?не запоминай (?:это|так)$"]},
    examples={"ru": ["Забудь последнее обучение"]},
    priority=4,
)
def forget_alias(ctx: Ctx) -> str:
    from learning import rules
    rule = rules.rollback_last()                   # проверенное правило — откат с отметкой в истории версий
    if rule:
        return f"Откатил правило №{rule['id']}: «{rule['phrase']}» больше не значит «{rule['means']}»."
    row = autolearn.forget_last()
    return f"Забыл: «{row['phrase']}»." if row else "Выученных фраз нет."


@skill(
    "learning.rules",
    title={"ru": "Какие правила Джарвис выучил и проверил (и что ждёт «да»)"},
    patterns={"ru": [r"^(?:джарвис )?(?:какие|мои) (?:выученные )?правила$", r"^(?:джарвис )?что ты выучил по поправкам$"]},
    examples={"ru": ["Какие правила"]},
    priority=4,
)
def rules_list(ctx: Ctx) -> str:
    from learning import rules
    rows = rules.rules(limit=8)
    if not rows:
        return "Проверенных правил пока нет. Поправьте меня: «ты ошибся, надо было …»."
    names = {"active": "включено", "candidate": "ждёт «да»", "rejected": "отклонено", "rolled_back": "откачено",
             "broken": "сломалось"}
    return "Правила: " + "; ".join(f"№{r['id']} «{r['phrase']}» → «{r['means']}» — {names.get(r['status'], r['status'])}"
                                   + (f" ({r['reason']})" if r['status'] != "active" and r['reason'] else "")
                                   for r in rows) + "."


@skill(
    "learning.approve",
    title={"ru": "Включить правило, которое ждёт «да»"},
    patterns={"ru": [r"^(?:джарвис )?включи правило (?:номер |№ ?)?(?P<n>\d+)$"]},
    examples={"ru": ["Включи правило 3"]},
    priority=4,
)
def rules_approve(ctx: Ctx) -> str:
    from learning import rules
    n = int(ctx.group("n"))
    return f"Правило №{n} включено." if rules.approve(n) else f"Правила №{n}, ждущего «да», нет."


@skill(
    "learning.verify",
    title={"ru": "Перепроверить выученные правила на текущих навыках"},
    patterns={"ru": [r"^(?:джарвис )?(?:проверь|перепроверь) (?:выученные |мои )?правила$"]},
    examples={"ru": ["Проверь выученные правила"]},
    priority=4,
)
def rules_verify(ctx: Ctx) -> str:
    from learning import rules
    broken = rules.verify_all()
    n = len(rules.rules("active", 500))
    if not broken:
        return f"Все включённые правила ({n}) проверены и работают."
    return (f"Выключил {len(broken)} сломанных правил: " + "; ".join(f"«{b['phrase']}» ({b['reason']})" for b in broken[:4])
            + f". Работают: {n}.")
