"""Голос к оркестратору нескольких ИИ (orchestrator/): «консилиум: …», «какие модели подключены»,
«отключи модель DeepSeek», «сколько потратил на модели»."""
import re
import threading

import core
import orchestrator as orch
from core import Ctx, skill

NAMES = {"клод": "anthropic", "claude": "anthropic", "антропик": "anthropic", "anthropic": "anthropic",
         "gpt": "openai", "джипити": "openai", "чатгпт": "openai", "чат гпт": "openai", "openai": "openai", "опенай": "openai",
         "gemini": "gemini", "джемини": "gemini", "гемини": "gemini", "deepseek": "deepseek", "дипсик": "deepseek",
         "дип сик": "deepseek", "groq": "groq", "грок": "groq"}
TITLE = {"anthropic": "Claude", "openai": "GPT", "gemini": "Gemini", "deepseek": "DeepSeek", "groq": "Groq"}


def _who(text: str) -> str | None:
    low = text.lower()
    return next((v for k, v in NAMES.items() if k in low), None)


def _answer(task: str, source: str) -> str:
    res = orch.run(task)
    core.LAST_ACTION["orchestrator"] = {"run": res.run, "confidence": res.confidence, "providers": res.providers,
                                        "stopped": res.stopped}
    return res.say()


@skill("orchestrator.ask", title={"ru": "Консилиум ИИ: несколько моделей отвечают независимо, критикуют, итог с уверенностью"},
       patterns={"ru": [r"^(?:джарвис )?(?:консилиум|собери консилиум|спроси (?:все|всех) (?:модели|ии|нейросети)|"
                        r"обсуди с (?:моделями|нейросетями|ии))[,:]? (?P<q>.{5,})$"]},
       examples={"ru": ["Консилиум: какую базу данных выбрать для бота", "Спроси все модели как ускорить сайт"]}, priority=3)
def ask_all(ctx: Ctx) -> str:
    q = ctx.text.split(":", 1)[1].strip() if ":" in ctx.text else ctx.group("q")
    if ctx.source != "голос":
        return _answer(q, ctx.source)

    def go():                                          # голосом не держим микрофон минуту: ответ придёт вслух
        try:
            core.speak(_answer(q, ctx.source).split("\n\n(")[0][:1200], "ru")
        except Exception:  # noqa: BLE001
            core.log.exception("orchestrator voice")
    threading.Thread(target=go, daemon=True, name="orchestrator-voice").start()
    return "Спрашиваю модели независимо и сверяю ответы — скажу итог, когда будет готово."


@skill("orchestrator.status", title={"ru": "Какие ИИ-модели подключены к оркестратору"},
       patterns={"ru": [r"^(?:джарвис )?какие (?:модели|нейросети|ии)(?: у тебя)? (?:подключены|есть|работают)\??$"]},
       examples={"ru": ["Какие модели подключены"]}, priority=3)
def status(ctx: Ctx) -> str:
    parts = []
    for s in orch.status():
        name = TITLE[s["provider"]]
        if s["disabled"]:
            parts.append(f"{name} — выключен")
        elif not s["key"]:
            parts.append(f"{name} — нет API-ключа (взять: {s['where']})")
        elif s["broken"]:
            parts.append(f"{name} — временно недоступен")
        else:
            parts.append(f"{name} — работает ({s['model']})")
    return "Модели: " + "; ".join(parts) + ". Подписка на чат-сервис не даёт API: нужен отдельный ключ, он хранится в Диспетчере учётных данных."


@skill("orchestrator.toggle", title={"ru": "Включить или выключить модель в оркестраторе"},
       patterns={"ru": [r"^(?:джарвис )?(отключи|выключи|включи|подключи обратно) (?:модель |нейросеть )?(?P<m>.+)$"]},
       examples={"ru": ["Отключи модель DeepSeek", "Включи модель Claude"]}, priority=40)
def toggle(ctx: Ctx):
    name = _who(ctx.group("m"))
    if not name or not re.search(r"модел|нейросет|" + "|".join(map(re.escape, NAMES)), ctx.group("m").lower()):
        return None
    off = set(orch.disabled())
    if ctx.group(1) in ("отключи", "выключи"):
        off.add(name)
    else:
        off.discard(name)
    core.save_setting("orchestrator", "disabled", sorted(off))
    return f"{TITLE[name]} {'выключен' if name in off else 'включён'} в оркестраторе."


@skill("orchestrator.spend", title={"ru": "Сколько токенов и денег ушло на ИИ-модели"},
       patterns={"ru": [r"^(?:джарвис )?сколько (?:я )?(?:потратил|ушло|стоил\w*) (?:на )?(?:модели|нейросети|ии|api)(?: за месяц)?\??$"]},
       examples={"ru": ["Сколько потратил на модели"]}, priority=3)
def spend(ctx: Ctx) -> str:
    s = orch.spend(30)
    if not s:
        return "За 30 дней оркестратор моделей не вызывал."
    return "За 30 дней: " + "; ".join(f"{TITLE.get(p, p)} — {v['calls']} вызовов, {v['tokens']} токенов, ${v['dollars']}"
                                     for p, v in s.items()) + ". Где цена не задана, доллары не посчитаны."


core._LONG_OK.update({"orchestrator.ask", "orchestrator.status", "orchestrator.toggle", "orchestrator.spend"})
