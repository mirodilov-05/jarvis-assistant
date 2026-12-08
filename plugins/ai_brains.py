"""Which cloud brain answers: «отвечай через DeepSeek», «вернись на бесплатный мозг», «какой у тебя мозг».

The brains with your own key are in cloud.EXTRA; their keys go into Настройки → Ключи и облако.
"""
from __future__ import annotations

import cloud
import core
from core import Ctx, skill

SPOKEN = {"gemini": r"гемини|джемини|гемени|джеминай|gemini|гугл\w*",
          "openrouter": r"опен ?роутер\w*|openrouter", "mistral": r"мистрал\w*|mistral", "deepseek": r"дип ?сик\w*|deepseek",
          "openai": r"опен ?аи|openai|чат ?гпт|chatgpt|гпт|gpt", "xai": r"грок\w*|grok|xai", "anthropic": r"клод\w*|claude|антропик\w*"}
TITLE = {"gemini": "Gemini", "openrouter": "OpenRouter", "mistral": "Mistral", "deepseek": "DeepSeek", "openai": "OpenAI", "xai": "Grok", "anthropic": "Claude"}


def _which(text: str) -> str | None:
    import re
    return next((n for n, rx in SPOKEN.items() if re.search(rx, text)), None)


@skill("brain.prefer", title={"ru": "Отвечать через выбранный ИИ (DeepSeek, ChatGPT, Claude…)"},
       patterns={"ru": [r"^(?:джарвис )?(?:отвечай|думай|работай) (?:через|на|с помощью) (?P<b>.+)$",
                        r"^(?:джарвис )?(?:переключись|перейди) на (?:мозг |модель |ии )?(?P<b>.+)$",
                        r"^(?:джарвис )?(?:вернись|верни) (?:на |к )?(?P<b>(?:бесплатн|обычн)\w* (?:мозг\w*|ии|модел\w*))$"]},
       examples={"ru": ["Отвечай через DeepSeek"]}, priority=6)
def prefer(ctx: Ctx):
    words = ctx.match.group("b")
    if any(w in words for w in ("бесплатн", "обычн", "groq", "грок по умолчанию")):
        core.save_setting("cloud", "prefer", "")
        return "Вернулся на бесплатный мозг: Groq, запасной — Gemini."
    name = _which(words)
    if not name:
        return None
    if not cloud.has(name):
        return f"Ключа {TITLE[name]} нет. Добавьте его: Настройки, Ключи и облако, «Другие мозги»."
    core.save_setting("cloud", "prefer", name)
    if name == "gemini":
        return "Теперь понимаю и отвечаю через Gemini. Если у него кончится бесплатный лимит, подхватит Groq."
    return f"Теперь отвечаю через {TITLE[name]}. Если он не ответит, подхватят бесплатные."


@skill("brain.which", title={"ru": "Какой ИИ сейчас отвечает"},
       patterns={"ru": [r"^(?:джарвис )?(?:какой|каким) (?:у тебя )?(?:мозг\w*|ии|моделью|модель)(?: сейчас)?(?: думаешь| работаешь)?$",
                        r"^(?:джарвис )?через что ты (?:отвечаешь|думаешь)$"]},
       examples={"ru": ["Какой у тебя мозг"]}, priority=6)
def which(ctx: Ctx) -> str:
    have = [TITLE[n] for n in cloud.EXTRA if cloud.has(n)]
    pref = core.setting("cloud", "prefer", "")
    last = cloud.STATS.get("model") or "ещё не отвечал"
    main = f"{TITLE[pref]}, запасной Groq" if pref == "gemini" else TITLE.get(pref, "Groq (бесплатно), запасной Gemini")
    extra = f" Ключи есть ещё для: {', '.join(have)}." if have else ""
    return f"Сейчас первым отвечает {main}. Последний ответ дал: {last}.{extra}"


core._LONG_OK.update({"brain.prefer"})
