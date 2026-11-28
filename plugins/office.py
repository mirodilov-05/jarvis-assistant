"""Excel and Word by voice, without Office installed: the files are written directly (openpyxl, python-docx).

«Создай таблицу расходы с колонками товар, цена» → Документы\\Джарвис\\расходы.xlsx
«Добавь строку молоко, 120» · «Посчитай сумму колонки цена» · «Прочитай таблицу» · «Открой таблицу»
«Создай документ отчёт» → отчёт.docx · «Напиши в документ …» · «Добавь заголовок …» · «Прочитай документ»
The last table and document are remembered, so the next command goes to them.
"""
from __future__ import annotations

import os
import re
from pathlib import Path

import core
from core import Ctx, skill

HOME = Path(os.environ.get("USERPROFILE", str(Path.home())))


def folder() -> Path:
    d = Path(core.setting("office", "folder", "") or (HOME / "Documents" / "Джарвис"))
    d.mkdir(parents=True, exist_ok=True)
    return d


def _safe(name: str, default: str) -> str:
    name = re.sub(r'[\\/:*?"<>|]', "", (name or "").strip()).strip(" .")
    return name[:60] or default


def current(kind: str) -> Path | None:
    p = core.setting("office", kind, "")
    return Path(p) if p and Path(p).exists() else None


def _value(text: str):
    t = text.strip()
    if re.fullmatch(r"-?\d+", t):
        return int(t)
    if re.fullmatch(r"-?\d+[.,]\d+", t):
        return float(t.replace(",", "."))
    return t


_SEP = re.compile(r"\s*;\s*|,\s+|(?<!\d),(?!\d)|\s+и\s+|\s*\|\s*")
_NUM = re.compile(r"-?\d+(?:[.,]\d+)?")


def _cells(text: str) -> list:
    """«молоко, 120» → ["молоко", 120]; said without commas, «белый хлеб 45 2» → ["белый хлеб", 45, 2]."""
    text = text.strip(" .")
    if _SEP.search(text):
        return [_value(p) for p in _SEP.split(text) if p.strip()]
    out, words = [], []
    for tok in text.split():
        if _NUM.fullmatch(tok):
            if words:
                out.append(" ".join(words))
                words = []
            out.append(_value(tok))
        else:
            words.append(tok)
    if words:
        out.append(" ".join(words))
    return out


def _raw(ctx: Ctx, group: str, after: str) -> str:
    """The group as you said it, with its commas (the normalised text has none)."""
    m = re.search(after + r"\s+(.+)$", ctx.text.strip(), re.I)
    return m.group(1) if m else (ctx.match.group(group) or "")


BUSY = "Файл открыт в другой программе. Закройте его и повторите."


# ------------------------------------------------------------------ Excel

@skill("office.xlsx_new", title={"ru": "Создать таблицу Excel"},
       patterns={"ru": [r"^(?:джарвис )?(?:создай|сделай|новая|новую) (?:excel |эксель |экселевскую )?таблиц\w*(?: excel| эксель)?"
                        r"(?: (?:с названием |под названием )?(?P<n>.+?))?(?: с (?:колонками|столбцами) (?P<h>.+))?$"]},
       examples={"ru": ["Создай таблицу расходы с колонками товар, цена"]}, priority=6)
def xlsx_new(ctx: Ctx) -> str:
    from openpyxl import Workbook
    from openpyxl.styles import Font
    name = _safe(ctx.match.group("n"), "Таблица")
    path = folder() / f"{name}.xlsx"
    if path.exists():
        core.save_setting("office", "xlsx", str(path))
        return f"Таблица «{name}» уже есть, продолжаю в ней. Скажите «добавь строку …»."
    wb = Workbook()
    ws = wb.active
    ws.title = name[:30]
    heads = _cells(_raw(ctx, "h", r"(?:колонками|столбцами)") if ctx.match.group("h") else "")
    if heads:
        ws.append([str(h).capitalize() for h in heads])
        for c in ws[1]:
            c.font = Font(bold=True)
    wb.save(path)
    core.save_setting("office", "xlsx", str(path))
    cols = f" Колонки: {', '.join(map(str, heads))}." if heads else ""
    return f"Создал таблицу «{name}» в папке Документы, Джарвис.{cols} Говорите «добавь строку …»."


@skill("office.xlsx_row", title={"ru": "Добавить строку в таблицу"},
       patterns={"ru": [r"^(?:джарвис )?(?:добавь|запиши|внеси) (?:в таблицу )?(?:строку|строчку|запись) (?P<v>.+)$",
                        r"^(?:джарвис )?(?:добавь|запиши|внеси) в таблицу (?P<v>.+)$"]},
       examples={"ru": ["Добавь строку молоко, 120"]}, priority=6)
def xlsx_row(ctx: Ctx) -> str:
    from openpyxl import load_workbook
    path = current("xlsx")
    if not path:
        return "Сначала создайте таблицу: «создай таблицу расходы»."
    row = _cells(_raw(ctx, "v", r"(?:строку|строчку|запись|в таблицу)"))
    try:
        wb = load_workbook(path)
        wb.active.append(row)
        wb.save(path)
    except PermissionError:
        return BUSY
    return f"Добавил: {', '.join(map(str, row))}. Строк: {wb.active.max_row}."


def _column(ws, spoken: str) -> int | None:
    s = spoken.strip().lower()
    if re.fullmatch(r"[a-z]{1,2}", s):
        from openpyxl.utils import column_index_from_string
        return column_index_from_string(s.upper())
    if re.fullmatch(r"\d+", s):
        return int(s)
    for c in ws[1]:
        if c.value and str(c.value).lower().startswith(s[:max(3, len(s) - 2)]):
            return c.column
    return None


@skill("office.xlsx_sum", title={"ru": "Сумма или среднее по колонке таблицы"},
       patterns={"ru": [r"^(?:джарвис )?(?:посчитай|подсчитай|какая|скажи) (?P<op>сумм\w*|средн\w*|максимум|минимум) (?:в )?(?:колонк\w*|столбц\w*|по колонке|по столбцу) (?P<c>.+)$"]},
       examples={"ru": ["Посчитай сумму колонки цена"]}, priority=6)
def xlsx_sum(ctx: Ctx) -> str:
    from openpyxl import load_workbook
    path = current("xlsx")
    if not path:
        return "Нет открытой таблицы. Скажите «создай таблицу …»."
    ws = load_workbook(path, data_only=True).active
    col = _column(ws, ctx.match.group("c"))
    if not col:
        heads = ", ".join(str(c.value) for c in ws[1] if c.value)
        return f"Не нашёл такую колонку. Есть: {heads or 'колонок нет'}."
    nums = [c.value for c in next(ws.iter_cols(min_col=col, max_col=col, min_row=1)) if isinstance(c.value, (int, float))]
    if not nums:
        return "В этой колонке нет чисел."
    op = ctx.match.group("op")
    val, word = (sum(nums), "Сумма") if op.startswith("сумм") else (sum(nums) / len(nums), "Среднее") if op.startswith("средн") \
        else (max(nums), "Максимум") if op == "максимум" else (min(nums), "Минимум")
    shown = f"{val:.2f}".rstrip("0").rstrip(".").replace(".", ",")
    return f"{word}: {shown} (чисел: {len(nums)})."


@skill("office.xlsx_read", title={"ru": "Прочитать таблицу"},
       patterns={"ru": [r"^(?:джарвис )?(?:прочитай|покажи|что в) (?:мою |последнюю )?таблиц\w*$"]},
       examples={"ru": ["Прочитай таблицу"]}, priority=6)
def xlsx_read(ctx: Ctx) -> str:
    from openpyxl import load_workbook
    path = current("xlsx")
    if not path:
        return "Таблиц пока нет."
    ws = load_workbook(path, data_only=True).active
    rows = [[c for c in r if c is not None] for r in ws.iter_rows(values_only=True)]
    rows = [r for r in rows if r]
    if not rows:
        return f"Таблица «{path.stem}» пустая."
    last = "; ".join(", ".join(map(str, r)) for r in rows[-3:])
    return f"«{path.stem}», строк: {len(rows)}. Последние: {last}."


# ------------------------------------------------------------------ Word

@skill("office.docx_new", title={"ru": "Создать документ Word"},
       patterns={"ru": [r"^(?:джарвис )?(?:создай|сделай|новый) (?:word |ворд |вордовский )?документ(?: word| ворд)?(?: (?:с названием |под названием )?(?P<n>.+))?$"]},
       examples={"ru": ["Создай документ отчёт"]}, priority=6)
def docx_new(ctx: Ctx) -> str:
    from docx import Document
    name = _safe(ctx.match.group("n"), "Документ")
    path = folder() / f"{name}.docx"
    if not path.exists():
        doc = Document()
        doc.add_heading(name[:1].upper() + name[1:], level=1)
        doc.save(path)
        said = f"Создал документ «{name}»."
    else:
        said = f"Документ «{name}» уже есть, продолжаю в нём."
    core.save_setting("office", "docx", str(path))
    return said + " Говорите «напиши в документ …» или «добавь заголовок …»."


def _doc_add(text: str, heading: bool = False) -> str:
    from docx import Document
    path = current("docx")
    if not path:
        return "Сначала создайте документ: «создай документ отчёт»."
    text = text.strip()
    text = text[:1].upper() + text[1:]
    if not heading and not re.search(r"[.!?…]$", text):
        text += "."
    try:
        doc = Document(str(path))
        doc.add_heading(text, level=2) if heading else doc.add_paragraph(text)
        doc.save(path)
    except PermissionError:
        return BUSY
    return ("Заголовок добавлен." if heading else "Записал.") + f" Абзацев: {len(doc.paragraphs)}."


@skill("office.docx_write", title={"ru": "Написать в документ"},
       patterns={"ru": [r"^(?:джарвис )?(?:напиши|запиши|добавь|допиши) в документ (?P<t>.+)$"]},
       examples={"ru": ["Напиши в документ встреча прошла хорошо"]}, priority=6)
def docx_write(ctx: Ctx) -> str:
    return _doc_add(_raw(ctx, "t", r"в документ"))


@skill("office.docx_heading", title={"ru": "Добавить заголовок в документ"},
       patterns={"ru": [r"^(?:джарвис )?(?:добавь|напиши|сделай) (?:в документ )?(?:заголовок|подзаголовок|раздел) (?P<t>.+)$"]},
       examples={"ru": ["Добавь заголовок итоги"]}, priority=6)
def docx_heading(ctx: Ctx) -> str:
    return _doc_add(_raw(ctx, "t", r"(?:заголовок|подзаголовок|раздел)"), heading=True)


@skill("office.docx_read", title={"ru": "Прочитать документ"},
       patterns={"ru": [r"^(?:джарвис )?(?:прочитай|что в|покажи) (?:мой |последний )?документ\w*$"]},
       examples={"ru": ["Прочитай документ"]}, priority=6)
def docx_read(ctx: Ctx) -> str:
    from docx import Document
    path = current("docx")
    if not path:
        return "Документов пока нет."
    paras = [p.text for p in Document(str(path)).paragraphs if p.text.strip()]
    if not paras:
        return f"Документ «{path.stem}» пустой."
    text = " ".join(paras)
    return f"«{path.stem}»: {text[:600]}{'…' if len(text) > 600 else ''}"


@skill("office.open", title={"ru": "Открыть таблицу или документ"},
       patterns={"ru": [r"^(?:джарвис )?открой (?:мою |последнюю |последний |мой )?(?P<k>таблиц\w*|документ\w*)$"]},
       examples={"ru": ["Открой таблицу"]}, priority=6)
def office_open(ctx: Ctx) -> str:
    path = current("xlsx" if ctx.match.group("k").startswith("таблиц") else "docx")
    if not path:
        return "Ещё нечего открывать."
    os.startfile(str(path))
    return f"Открываю «{path.name}»."


core._LONG_OK.update({"office.xlsx_new", "office.xlsx_row", "office.xlsx_sum", "office.docx_write", "office.docx_heading", "office.docx_new"})
