"""Голос и Telegram к центральному движку одобрений (approvals.py).

Команды:
- «Что ждёт одобрения» — список;
- «Покажи одобрение 3» — полное превью: кому, что, весь текст, вложения, аккаунт;
- «Одобри 3» — выполнить ровно это действие, только после показа превью;
- «Отклони 3».
Те же фразы работают из Telegram: бот передаёт текст в core.process.
"""
import approvals
import core
from core import Ctx, skill


@skill("approvals.list", title={"ru": "Что ждёт моего одобрения"},
       patterns={"ru": [r"^(?:джарвис )?(?:что|какие действия) жд[её]т (?:моего )?одобрени\w*\??$",
                        r"^(?:джарвис )?(?:мои |все )?одобрения\??$"]},
       examples={"ru": ["Что ждёт одобрения"]}, priority=3)
def list_(ctx: Ctx) -> str:
    return approvals.summary()


@skill("approvals.show", title={"ru": "Показать одобрение целиком"},
       patterns={"ru": [r"^(?:джарвис )?(?:покажи|прочитай|открой) одобрени\w* (?:номер |№ ?)?(?P<n>\d+)$"]},
       examples={"ru": ["Покажи одобрение 3"]}, priority=3)
def show(ctx: Ctx) -> str:
    return approvals.show(ctx.group("n")) or f"Одобрения №{ctx.group('n')} нет."


def _machine(ctx: Ctx) -> bool:
    """Фраза пришла не от владельца, а от самого Джарвиса: шаг процесса или шаг Gemini-агента."""
    ga = __import__("sys").modules.get("gemini_agent")
    return ctx.source in ("процесс", "агент") or bool(ga is not None and ga.INSIDE.get("on"))


@skill("approvals.approve", title={"ru": "Одобрить и выполнить одно действие"},
       patterns={"ru": [r"^(?:джарвис )?(?:одобри|одобряю|подтверждаю|разрешаю) (?:одобрение )?(?:номер |№ ?)?(?P<n>\d+)$"]},
       examples={"ru": ["Одобри 3"]}, priority=3)
def approve(ctx: Ctx) -> str:
    if _machine(ctx):
        approvals.audit("self_approval_refused", ref=ctx.group("n"), source=ctx.source)
        core.LAST_ACTION["failed"] = True
        return "Одобрять может только владелец — сам себе я действия не одобряю."
    ok, text = approvals.approve(ctx.group("n"), by=f"владелец ({ctx.source})")
    if not ok:
        core.LAST_ACTION["failed"] = True
    return text


@skill("approvals.reject", title={"ru": "Отклонить одобрение"},
       patterns={"ru": [r"^(?:джарвис )?(?:отклони|откажи|не одобряю) (?:одобрение )?(?:номер |№ ?)?(?P<n>\d+)$"]},
       examples={"ru": ["Отклони 3"]}, priority=3)
def reject(ctx: Ctx) -> str:
    if _machine(ctx):
        return "Решение об одобрении принимает только владелец."
    return approvals.reject(ctx.group("n"), by=f"владелец ({ctx.source})")[1]


core._LONG_OK.update({"approvals.list", "approvals.show", "approvals.approve", "approvals.reject"})
