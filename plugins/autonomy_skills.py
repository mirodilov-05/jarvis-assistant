"""Голос к autonomy.py (фаза 13): долгие процессы с планом, одобрением рискованных шагов и отчётом.

«Новый процесс переезд: напомни завтра в 9 позвонить в банк; добавь дело собрать документы; запиши заметку адрес»,
«Спланируй процесс подготовка к собеседованию» (план от оркестратора, сохраняется после «да»),
«Запусти процесс переезд» / «Продолжи процесс переезд», «В процессе переезд шаг сделан», «Пропусти шаг в процессе переезд»,
«Останови процесс переезд», «Статус процессов».
"""
import autonomy as au
import goal_tools  # noqa: F401 — регистрирует исполнители шагов «сайт» и «код»
import core
from core import Ctx, skill


def _go(ctx: Ctx, wf: dict, approved: bool = False) -> str:
    text = au.tick(wf, approved=approved)
    wf = next((w for w in au.load() if w["id"] == wf["id"]), wf)
    if wf["status"] == "waiting_approval":
        return core.ask_confirm(ctx, text, lambda: _go(ctx, wf, approved=True))
    return text


def _wf(ctx: Ctx):
    wf = au.find(ctx.group("n"))
    return wf, (None if wf else f"Процесса «{ctx.group('n')}» нет. Скажите «статус процессов».")


@skill("autonomy.create", title={"ru": "Новый процесс из шагов"},
       patterns={"ru": [r"^(?:джарвис )?(?:новый|создай) процесс (?P<n>[^:]+?)[:,] (?P<s>.+)$"]},
       examples={"ru": ["Новый процесс переезд: добавь дело собрать документы; запиши заметку новый адрес"]}, priority=3)
def create(ctx: Ctx) -> str:
    steps = au.split_steps(ctx.text.split(":", 1)[1] if ":" in ctx.text else ctx.group("s"))
    if not steps:
        return "Не понял шаги. Перечислите их через точку с запятой."
    wf = au.create(ctx.group("n"), steps)
    return f"Процесс «{wf['title']}»: {len(steps)} шагов. Запустить — «запусти процесс {wf['title']}»."


@skill("autonomy.plan", title={"ru": "Спланировать процесс с помощью ИИ (сохранит после «да»)"},
       patterns={"ru": [r"^(?:джарвис )?(?:спланируй|составь план) процесс\w* (?P<n>.+)$"]},
       examples={"ru": ["Спланируй процесс подготовка к собеседованию"]}, priority=3)
def plan(ctx: Ctx) -> str:
    steps = au.plan(ctx.group("n"))
    if not steps:
        return "Составить план не смог: ни одна ИИ-модель не ответила. Можно задать шаги самому: «новый процесс …: шаг; шаг»."
    listed = "; ".join(f"{i}. {s}" for i, s in enumerate(steps, 1))
    return core.ask_confirm(ctx, f"План: {listed}. Сохранить процесс? Да или нет.",
                            lambda: f"Сохранил процесс «{au.create(ctx.group('n'), steps)['title']}». Запустить — «запусти процесс …».")


# «Сделай сам: …» — мозг-агент (agent.do), «Цель: …» — список целей (goals.add): их не трогаем
GOAL_RX = (r"^(?:джарвис[,]? )?(?:(?:у меня (?:есть )?(?:задача|цель)|сам разберись(?: и (?:сделай|выполни))?|разберись сам)"
           r"[:,.!]?|(?:вот )?(?:моя )?задача[:]) (?P<g>.{6,})$")
core._LONG_OK.add("autonomy.goal")             # цель обычно длинная фраза — её не отдавать сразу мозгу


@skill("autonomy.goal", title={"ru": "Цель своими словами: Джарвис сам составит план, проверит его и выполнит"},
       patterns={"ru": [GOAL_RX, r"^(?:джарвис[,]? )?(?P<g>.{6,}?)[,.]? (?:сам разберись|разберись сам)(?: и (?:сделай|выполни))?$"]},
       examples={"ru": ["У меня задача: подготовиться к экзамену по физике в пятницу",
                        "Сам разберись: разобрать почту и составить план дня"]}, priority=3)
def goal(ctx: Ctx) -> str:
    g = (ctx.group("g") or "").strip(" .,!")
    steps = au.plan(g)
    if not steps:
        return ("Составить план не смог: ни одна ИИ-модель сейчас не ответила (нет ключа или лимит). "
                "Можно задать шаги самому: «новый процесс …: шаг; шаг».")
    plan_ = au.feasibility(steps)
    if not plan_:
        return "Все шаги плана оказались запрещёнными действиями — выполнять не буду."
    mine = sum(1 for _, who, _ in plan_ if who.startswith("я"))
    listed = "; ".join(f"{i}. {s} ({who})" for i, (s, who, _) in enumerate(plan_, 1))
    if not mine:
        return f"План: {listed}. Сам я здесь ничего сделать не могу — все шаги ваши. Сохранить как список дел — «новый процесс …»."

    def go() -> str:
        wf, text = au.start_goal(g, [step for _, _, step in plan_])
        return _after(ctx, wf, text)
    return core.ask_confirm(ctx, f"План ({mine} из {len(plan_)} шагов сделаю сам): {listed}. Начинать? Да или нет.", go)


def _after(ctx: Ctx, wf: dict, text: str) -> str:
    """После прогона: рискованный шаг — спросить «да»; иначе честный отчёт с проверкой."""
    if wf["status"] == "waiting_approval":
        return core.ask_confirm(ctx, text, lambda: _after(ctx, *_continue(wf)))
    return text if wf["status"] != "done" else au.full_report(wf)


def _continue(wf: dict) -> tuple[dict, str]:
    text = au.tick(wf, approved=True, budget=len(wf["steps"]))
    return next((w for w in au.load() if w["id"] == wf["id"]), wf), text


@skill("autonomy.run", title={"ru": "Запустить или продолжить процесс"},
       patterns={"ru": [r"^(?:джарвис )?(?:запусти|продолжи|возобнови) процесс (?P<n>.+)$"]},
       examples={"ru": ["Запусти процесс переезд"]}, priority=3)
def run(ctx: Ctx) -> str:
    wf, err = _wf(ctx)
    if err:
        return err
    au.resume(wf)                                  # «продолжи» снимает паузу
    return _go(ctx, wf)


@skill("autonomy.pause", title={"ru": "Поставить процесс на паузу"},
       patterns={"ru": [r"^(?:джарвис )?(?:поставь (?:на паузу )?процесс (?P<n>.+?)(?: на паузу)?|приостанови процесс (?P<n2>.+))$"]},
       examples={"ru": ["Приостанови процесс переезд"]}, priority=3)
def pause(ctx: Ctx) -> str:
    name = ctx.group("n") or ctx.group("n2")
    wf = au.find(name)
    if not wf:
        return f"Процесса «{name}» нет."
    au.pause(wf)
    return f"Процесс «{wf['title']}» на паузе. Продолжить — «продолжи процесс {wf['title']}»."


@skill("autonomy.pause_all", title={"ru": "Пауза всех процессов (экстренная остановка фоновой работы)"},
       patterns={"ru": [r"^(?:джарвис )?(?:останови|приостанови|поставь на паузу) (?:все|всю) (?:процессы|фоновую работу|автономную работу)$"]},
       examples={"ru": ["Останови все процессы"]}, priority=3)
def pause_all(ctx: Ctx) -> str:
    n = 0
    for wf in au.load():
        if wf["status"] not in ("done", "stopped", "paused"):
            au.pause(wf)
            n += 1
    return f"Поставил на паузу процессов: {n}. Ничего не откатываю; продолжить — «продолжи процесс …»."


@skill("autonomy.report", title={"ru": "Подробный отчёт процесса: цель, план, ошибки, одобрения, проверка, результаты"},
       patterns={"ru": [r"^(?:джарвис )?(?:отчёт|отчет|подробности) (?:по )?процесс\w* (?P<n>.+)$"]},
       examples={"ru": ["Отчёт по процессу переезд"]}, priority=3)
def report(ctx: Ctx) -> str:
    wf, err = _wf(ctx)
    return err or au.full_report(wf)


@skill("autonomy.done_step", title={"ru": "Отметить, что шаг процесса сделан владельцем"},
       patterns={"ru": [r"^(?:джарвис )?в процессе (?P<n>.+?) шаг (?:сделан|выполнен|готов)$"]},
       examples={"ru": ["В процессе переезд шаг сделан"]}, priority=3)
def done_step(ctx: Ctx) -> str:
    wf, err = _wf(ctx)
    if err:
        return err
    st = au.mark_waiting(wf, "done")
    return (f"Отметил «{st}». " + _go(ctx, wf)) if st else "Ожидающего шага нет."


@skill("autonomy.skip_step", title={"ru": "Пропустить шаг процесса"},
       patterns={"ru": [r"^(?:джарвис )?пропусти шаг в процессе (?P<n>.+)$"]},
       examples={"ru": ["Пропусти шаг в процессе переезд"]}, priority=3)
def skip_step(ctx: Ctx) -> str:
    wf, err = _wf(ctx)
    if err:
        return err
    st = au.mark_waiting(wf, "skipped")
    return (f"Пропустил «{st}». " + _go(ctx, wf)) if st else "Пропускать нечего."


@skill("autonomy.stop", title={"ru": "Остановить процесс"},
       patterns={"ru": [r"^(?:джарвис )?(?:останови|отмени|прекрати) процесс (?P<n>.+)$"]},
       examples={"ru": ["Останови процесс переезд"]}, priority=3)
def stop(ctx: Ctx) -> str:
    wf, err = _wf(ctx)
    if err:
        return err
    au.stop(wf)
    return f"Процесс «{wf['title']}» остановлен. Сделанное не откатываю."


@skill("autonomy.status", title={"ru": "Статус процессов"},
       patterns={"ru": [r"^(?:джарвис )?(?:статус|мои|какие) процесс\w*\??$"]},
       examples={"ru": ["Статус процессов"]}, priority=3)
def status(ctx: Ctx) -> str:
    wfs = [w for w in au.load() if w["status"] != "stopped"]
    if not wfs:
        return "Процессов нет."
    names = {"ready": "готов к запуску", "running": "идёт", "waiting_approval": "ждёт вашего «да»",
             "waiting_user": "ждёт вашего шага", "review": "нужен пересмотр", "done": "завершён", "paused": "на паузе",
             "blocked": "ждёт другой шаг"}
    return "Процессы: " + "; ".join(
        f"«{w['title']}» — {names.get(w['status'], w['status'])}, "
        f"{sum(1 for s in w['steps'] if s['status'] in ('done', 'skipped'))}/{len(w['steps'])}" for w in wfs) + "."


core._LONG_OK.update({"autonomy.create", "autonomy.plan", "autonomy.run", "autonomy.done_step", "autonomy.skip_step",
                      "autonomy.stop", "autonomy.pause", "autonomy.pause_all", "autonomy.report"})


def _runner():
    """Фон: раз в 5 минут двигает процессы с auto=True (только безопасные шаги)."""
    import time
    while True:
        time.sleep(300)
        try:
            au.run_due()
        except Exception:  # noqa: BLE001
            core.log.exception("workflow runner")


try:
    if au.recover():
        core.log.info("workflows recovered after restart")
except Exception:  # noqa: BLE001
    core.log.exception("workflow recover")
if not core.setting("autonomy", "background_off", False):
    import threading
    threading.Thread(target=_runner, daemon=True, name="workflow-runner").start()
