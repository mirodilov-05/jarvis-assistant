"""Архив несделанного голосом: «Покажи архив ошибок», «Что ты не сделал?», «Gemini слушает первым — выключи».

Сам архив пишет interpreter.py (data/failed_commands.jsonl); здесь — прочитать его и открыть таблицей в Блокноте.
"""
from __future__ import annotations

import os

import core
import interpreter
from core import Ctx, skill


@skill("archive.errors", title={"ru": "Архив ошибок: какие команды я не понял или не сделал"},
       patterns={"ru": [r"^(?:джарвис )?(?:покажи|открой|прочитай|что в)(?: мне)? архив\w* (?:ошиб\w*|несделанн\w*|команд)",
                        r"^(?:джарвис )?что ты (?:не сделал|не понял|не выполнил)",
                        r"^(?:джарвис )?какие (?:команды )?ты не (?:понял|сделал|выполнил)"]},
       examples={"ru": ["Покажи архив ошибок", "Что ты не сделал?"]}, priority=6)
def show(ctx: Ctx) -> str:
    rows = interpreter.read(200)
    if not rows:
        return "Архив ошибок пуст: все голосовые команды выполнены."
    path = interpreter.write_markdown()
    if "открой" in ctx.norm or "покажи" in ctx.norm:
        try:
            os.startfile(path)
        except OSError:
            pass
    last = rows[-3:][::-1]
    told = ". ".join(f"«{r.get('heard', '')[:60]}» — {r.get('reason', '')[:80]}" for r in last)
    n = len(rows)
    return f"В архиве {n} {core.plural_ru(n, 'команда', 'команды', 'команд')}. Последние: {told}. Вся таблица — в файле «Архив ошибок»."
