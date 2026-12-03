"""Отказ без отказа: подсказки вместо «я это не умею».

Когда ни правила NLU, ни мозг не поняли фразу, Джарвис не говорит «не умею»:
он называет ближайшие рабочие команды из каталога (по общим словам) и честно
запоминает непонятую фразу — она попадёт в «школу команд» (таблица
unknown_commands в базе): повторяются часто — значит, пора добавить правило.
"""
from __future__ import annotations

import re

from prime.core.nlu import CATALOG, ALL_EXAMPLES, norm


def _stems(s: str) -> set[str]:
    return {w[:4] for w in re.findall(r"[а-яa-z]{3,}", s.lower())}


def suggest(text: str, k: int = 3) -> list[str]:
    """Ближайшие примеры команд — то, что точно сработает."""
    words = _stems(norm(text))
    if not words:
        return [ex for _, exs in CATALOG[:3] for ex in exs[:1]][:k]
    scored = sorted((len(words & _stems(ex)), i, ex) for i, ex in enumerate(ALL_EXAMPLES))
    best = [x for x in scored if x[0] > 0][-k:]
    if not best:
        return ["какие дела на сегодня", "таймер на 10 минут", "что ты умеешь"][:k]
    top = best[-1][0]
    return [ex for score, _, ex in reversed(best) if score == top] or [ex for _, _, ex in best]


def help_reply(text: str) -> str:
    """Финальный ответ, когда не понял: рабочие примеры, а не «не умею»."""
    tips = suggest(text)
    body = ", ".join(f"«{t}»" for t in tips)
    return (f"Эту фразу я пока не понял. Зато точно выйдет: {body}. "
            f"Скажите любую — сделаю. Полный список: «что ты умеешь».")


def catalog_text() -> str:
    """«Что ты умеешь»: каталог по группам, коротко, для голоса и сферы."""
    parts = []
    for title, exs in CATALOG:
        parts.append(f"{title}: например, «{exs[0]}»")
    return ("Вот что я делаю без интернета. " + "; ".join(parts) +
            ". Скажите любую фразу — выполню. Не понял — подскажу, как сказать.")
