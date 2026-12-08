"""Сценарий приёмки 3: «Открой Excel, добавь строку молоко, 120 и проверь итоговую сумму».

Строка пишется в текущую таблицу (та же, что у «создай таблицу …» / «добавь строку …»), файл перечитывается с диска,
итог по колонке сверяется с «было + добавлено». Не сошлось — таблица возвращается из резервной копии.
Результат — execution.ExecutionResult в LAST (и вердикт для core.LAST_ACTION, его видит Gemini-агент).
"""
from __future__ import annotations

import os
import re

import core
from core import Ctx, skill
from control import sheet

LAST = None                       # последний ExecutionResult — для агента и тестов
OPEN = os.startfile if hasattr(os, "startfile") else None      # тесты подменяют

_VERB = r"(?:проверь|сверь|посчитай|пересчитай|подсчитай)"
_RAW = re.compile(r"(?:строку|строчку|запись)\s+(?P<v>.+?)[\s,]+(?:и\s+)?" + _VERB + r"\b", re.I)
_COL = re.compile(r"(?:колонк\w*|столбц\w*)\s+(?P<c>[^,.!?]+?)\s*[.!?]*$", re.I)
_VERDICT = {"success": "verified", "partial": "pending", "failed": "failed", "needs_user": "asked", "unknown": "unchecked"}


@skill("office.xlsx_row_check", title={"ru": "Добавить строку в таблицу и проверить итог"},
       patterns={"ru": [r"^(?:джарвис )?(?:(?:открой|запусти) (?:excel|эксель|ексель|таблицу)(?: и)? )?"
                        r"(?:добавь|запиши|внеси) (?:в таблицу )?(?:строку|строчку|запись) (?P<v>.+?) (?:и )?" + _VERB +
                        r" (?:итог\w*|сумм\w*|итоговую сумму|итоговую)(?: сумму)?(?: (?:по |в )?(?:колонк\w*|столбц\w*) (?P<c>.+))?$"]},
       examples={"ru": ["Открой Excel, добавь строку молоко, 120 и проверь итоговую сумму",
                        "Добавь строку хлеб 45 и проверь сумму по колонке цена"]}, priority=5)
def row_check(ctx: Ctx) -> str:
    global LAST
    office = __import__("sys").modules.get("jarvis_plugin_office")
    path = office.current("xlsx") if office else None
    m = _RAW.search(ctx.text)
    raw = m.group("v") if m else ctx.match.group("v")
    row = office._cells(raw) if office else [raw]
    cm = _COL.search(ctx.text)
    column = cm.group("c") if cm and ctx.match.group("c") else None
    res = sheet.add_row_and_check(path or "", row, column)
    LAST = res
    core.LAST_ACTION.update(verdict=_VERDICT[res.status], failed=res.status == "failed")
    reply = res.summary
    if res.status == "success" and re.match(r"^(?:джарвис )?(?:открой|запусти)", ctx.norm or ctx.text.lower()) and OPEN:
        try:
            OPEN(res.evidence["path"])
            reply += " Открываю таблицу."
        except OSError as e:
            reply += f" Открыть таблицу не вышло: {e}."
    return reply


core._LONG_OK.add("office.xlsx_row_check")
