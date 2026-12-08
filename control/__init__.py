"""Слой управления программами и сайтами (Jarvis 2.0, этап 4).

Лестница способов — от надёжного к хрупкому: 1 API/интеграция (openpyxl), 2 DOM браузера, 3 Windows UI Automation
(appctl) и программы через Nova, 4 зрение (только чтение), 5 мышь/клавиши (только с разрешения).
Единый вход: control.ladder.get().do(action, Target(...), **kw) → execution.ExecutionResult с evidence
(какие способы пробовали, снимок до и после). Сценарий приёмки 3 — control.sheet.add_row_and_check.
"""
from control.base import Target  # noqa: F401
