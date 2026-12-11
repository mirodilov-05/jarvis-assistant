"""Новые способы (Jarvis 2.0, этап 6): «найди способ сделать …», «какие новые способы ты предлагаешь»,
«покажи способ N», «подключи способ N» (только после «да» и песочницы), «откати способ N».
При загрузке подключает уже одобренные способы (capability_discovery.load_installed)."""
import logging

import capability_discovery as cd
import core
from core import Ctx, ask_confirm, skill

log = logging.getLogger("jarvis.capability")

try:
    cd.load_installed()
except Exception:  # noqa: BLE001 — сломанный способ не должен ломать загрузку плагинов
    log.exception("capability: load_installed")


def _run_steps(steps: list) -> str:
    out = []
    for cmd, _name in steps:
        out.append(core.route(cmd, "ru", "текст", core.CONFIG) or "")
    return " ".join(x for x in out if x) or "Сделал."


@skill(
    "capability.find",
    title={"ru": "Найти способ сделать то, для чего нет готовой команды"},
    patterns={"ru": [r"^(?:джарвис )?(?:найди|придумай|поищи|подбери) (?:новый )?(?:способ|как) (?P<goal>.{3,})$"]},
    examples={"ru": ["Найди способ нажать кнопку обновить в блокноте"]},
    priority=3,
)
def find(ctx: Ctx) -> str:
    try:
        res = cd.discover(ctx.text)
    except Exception as e:  # noqa: BLE001
        log.exception("capability discover")
        return f"Не получилось поискать способ: {e.__class__.__name__}."
    if res["kind"] in ("skill", "combo"):
        if res.get("risk") in ("R3", "R4"):
            return res["say"] + " Скажите её сами, если нужно: она уходит наружу."
        return ask_confirm(ctx, res["say"] + " Выполнить? Да или нет.", lambda: _run_steps(res["steps"]))
    if res["kind"] in ("no_draft", "rejected"):
        try:
            import claude_bridge
            claude_bridge.add("task", f"Нет способа: {res.get('goal', ctx.text)}", {"proposal": res.get("n")}, "capability")
        except Exception:  # noqa: BLE001
            log.exception("capability → claude_bridge")
    return res["say"]


@skill(
    "capability.list",
    title={"ru": "Какие новые способы Джарвис предлагает и какие подключены"},
    patterns={"ru": [r"^(?:джарвис )?(?:какие (?:новые )?способы (?:ты )?(?:предлагаешь|нашел|придумал|есть)|"
                     r"(?:покажи |список )?(?:новые|новых|предложенные) способ(?:ы|ов))$"]},
    examples={"ru": ["Какие новые способы ты предлагаешь"]},
    priority=3,
)
def list_all(ctx: Ctx) -> str:
    items = cd.proposals()
    if not items:
        return "Новых способов пока нет. Скажите «найди способ …», если нужной команды не хватает."
    words = {"proposed": "ждёт проверки", "tested": "проверен в песочнице, ждёт «подключи»", "installed": "подключён",
             "failed_test": "не прошёл песочницу", "rejected": "отклонён проверкой кода", "rolled_back": "откачен",
             "no_draft": "без черновика"}
    return "Способы: " + "; ".join(f"№{m['n']} «{m['goal'][:50]}» — {words.get(m['status'], m['status'])}, "
                                   f"риск {m['risk']}" for m in items[-8:]) + "."


@skill(
    "capability.show",
    title={"ru": "Подробно про предложенный способ"},
    patterns={"ru": [r"^(?:джарвис )?(?:покажи|расскажи про|что за) способ (?:номер )?(?P<n>\d+)$"]},
    examples={"ru": ["Покажи способ 1"]},
    priority=3,
)
def show(ctx: Ctx) -> str:
    m = cd.get(int(ctx.group("n")))
    if not m:
        return f"Способа №{ctx.group('n')} нет."
    return cd.say_proposal(m) + f" Критерий успеха: {m['success']}."


@skill(
    "capability.install",
    title={"ru": "Подключить предложенный способ (после «да» и проверки в песочнице)"},
    patterns={"ru": [r"^(?:джарвис )?(?:подключи|включи|установи) способ (?:номер )?(?P<n>\d+)$"]},
    examples={"ru": ["Подключи способ 1"]},
    priority=3,
)
def install(ctx: Ctx) -> str:
    n = int(ctx.group("n"))
    m = cd.get(n)
    if not m:
        return f"Способа №{n} нет."
    if m["status"] in ("rejected", "no_draft"):
        return f"Способ №{n} подключить нельзя: он не прошёл проверку кода."
    if m["status"] == "installed":
        return f"Способ №{n} уже подключён."

    def go() -> str:
        return cd.install(n, owner_said_yes=True)["say"]
    return ask_confirm(ctx, f"Подключить способ №{n} «{m['goal'][:60]}»? Риск {m['risk']} "
                            f"({cd.RISK_WORDS.get(m['risk'], '')}). Перед подключением ещё раз проверю его в песочнице. "
                            f"Да или нет.", go)


@skill(
    "capability.rollback",
    title={"ru": "Откатить подключённый способ"},
    patterns={"ru": [r"^(?:джарвис )?(?:откати|отключи|убери) способ (?:номер )?(?P<n>\d+)$"]},
    examples={"ru": ["Откати способ 1"]},
    priority=3,
)
def rollback(ctx: Ctx) -> str:
    return cd.rollback(int(ctx.group("n")))["say"]

# «Найди способ …» почти всегда длиннее 5 слов: без этого фразу забирает apps.search («Ищу в интернете»).
core._LONG_OK.update({"capability.find", "capability.list"})
