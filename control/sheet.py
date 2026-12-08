"""Сценарий приёмки 3: «Открой Excel, добавь строку и проверь итоговую сумму».

add_row_and_check(path, row, column):
  1. проверка файла (путь в ваших папках, не только для чтения, не открыт в Excel — иначе needs_user);
  2. снимок «до» с диска: строки, суммы колонок, формулы, хеш;
  3. резервная копия во временную папку;
  4. запись строки через лестницу (ступень 1 — openpyxl; строка «Итого» с SUM остаётся внизу, диапазон растягивается);
  5. файл ПЕРЕЧИТЫВАЕТСЯ с диска: строк стало на одну больше, новая строка на месте, сумма = было + добавленное,
     формулы итога захватывают новую строку;
  6. расхождение → файл возвращается из копии, статус failed (verify_mismatch). Всё сошлось → success с доказательством.
"""
from __future__ import annotations

import math
import shutil
import tempfile
import time
from pathlib import Path

from execution import ExecutionResult

from control import base, ladder
from control.adapters import XLSX, XlsxAdapter, _num
from control.base import Target


def backup_dir() -> Path:
    d = Path(tempfile.gettempdir()) / "jarvis_backups"
    d.mkdir(parents=True, exist_ok=True)
    return d


def _pick_column(headers: list[str], row: list, column: str | None) -> int | None:
    """Индекс колонки (с 0), по которой сверяется итог: названная («цена», «B», «2») или последняя с числом в строке."""
    if column:
        s = column.strip().lower()
        if len(s) <= 2 and s.isalpha() and s.isascii():
            from openpyxl.utils import column_index_from_string
            return column_index_from_string(s.upper()) - 1
        if s.isdigit():
            return int(s) - 1
        for i, h in enumerate(headers):
            if h and h.lower().startswith(s[:max(3, len(s) - 2)]):
                return i
        return None
    nums = [i for i, v in enumerate(row) if _num(v) is not None]
    return nums[-1] if nums else None


def _fmt(x: float) -> str:
    return f"{x:.2f}".rstrip("0").rstrip(".").replace(".", ",")


def _covers(formula: str, letter: str, row_index: int) -> bool:
    import re
    for c1, r1, c2, r2 in re.findall(r"([A-Z]{1,3})(\d+):([A-Z]{1,3})(\d+)", formula.upper()):
        if c1 == letter and c2 == letter and int(r1) <= row_index <= int(r2):
            return True
    return False


def add_row_and_check(path: str | Path, row: list, column: str | None = None,
                      controller: ladder.Controller | None = None) -> ExecutionResult:
    path = str(path)
    bad = base.check_file(path, XLSX, write=True)
    if bad:
        return bad
    xl = XlsxAdapter()
    before = xl.read_table(path)
    ci = _pick_column(before["headers"], row, column)
    if ci is None:
        heads = ", ".join(h for h in before["headers"] if h) or "без заголовков"
        return base.no(base.ELEMENT_NOT_FOUND, f"Не понял, по какой колонке считать итог. Колонки: {heads}.",
                       "назовите колонку: «… и проверь сумму по колонке цена»", headers=before["headers"])
    added = _num(row[ci]) if ci < len(row) else None
    if added is None:
        return base.no(base.ELEMENT_NOT_FOUND, "В новой строке нет числа для колонки итога.", "скажите строку с числом",
                       row=[str(v) for v in row], column=ci + 1)
    from openpyxl.utils import get_column_letter
    letter = get_column_letter(ci + 1)
    key = before["headers"][ci] if before["headers"] and ci < len(before["headers"]) and before["headers"][ci] else f"#{ci + 1}"
    was = before["sums"].get(key, 0.0)

    copy = backup_dir() / f"{Path(path).stem}.{time.strftime('%Y%m%d-%H%M%S')}{Path(path).suffix}"
    shutil.copy2(path, copy)
    res = (controller or ladder.get()).do("append_row", Target(path=path), row=row)
    if res.status != "success":
        return ExecutionResult(res.status, res.summary, {**res.evidence, "backup": str(copy)}, res.error_code, res.next_action)
    at = res.evidence.get("row_index", 0)

    # --- проверка по файлу на диске, а не по тому, что мы «записали» ---
    after = xl.read_table(path)
    ws = xl._load(path).active
    got = [ws.cell(at, i + 1).value for i in range(len(row))]
    now = after["sums"].get(key, 0.0)
    want = round(was + added, 6)
    sums_ok = math.isclose(now, want, rel_tol=0, abs_tol=1e-6)
    sum_formulas = {k: v for k, v in after["formulas"].items() if k.startswith(letter) and "SUM(" in v.upper()}
    checks = {
        "rows_plus_one": after["n_rows"] == before["n_rows"] + 1,
        "row_on_disk": got == list(row),
        "sum_matches": sums_ok,
        "formula_covers_row": all(_covers(f, letter, at) for f in sum_formulas.values()),
    }
    ev = {"path": path, "backup": str(copy), "row_index": at, "column": key, "letter": letter,
          "sum_before": was, "added": added, "sum_after": now, "expected": want, "checks": checks,
          "formulas": sum_formulas, "before": {k: before[k] for k in ("n_rows", "sha")},
          "after": {k: after[k] for k in ("n_rows", "sha")}, "tried": res.evidence.get("tried", []),
          "method": res.evidence.get("method", "")}
    if not all(checks.values()):
        shutil.copy2(copy, path)
        broken = ", ".join(k for k, v in checks.items() if not v)
        return ExecutionResult("failed", f"Записал строку, но проверка не сошлась ({broken}). Вернул таблицу как было.",
                               ev, base.VERIFY_MISMATCH, "проверить таблицу вручную")
    row_txt = ", ".join(str(v) for v in row)
    tail = f" Формула итога {', '.join(sum_formulas)} теперь включает новую строку." if sum_formulas else ""
    return ExecutionResult("success", f"Добавил строку: {row_txt}. Итог по колонке «{key}»: было {_fmt(was)}, "
                                      f"стало {_fmt(now)} — сверил по файлу на диске.{tail}", ev)
