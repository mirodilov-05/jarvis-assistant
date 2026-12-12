"""Финансовые расчёты без ИИ (Jarvis 3.0, раздел 13 ТЗ): точные формулы, а не догадки модели.

- «Посчитай окупаемость: вложение 500 тысяч, прибыль 40 тысяч в месяц»
- «Посчитай ROI: вложил 100 тысяч, получил 150 тысяч»
- «Сложный процент: 100 тысяч под 12% на 5 лет» (по желанию «пополнение 5 тысяч в месяц»)
- «Кредит 1 млн под 20% на 3 года» — платёж в месяц и переплата (аннуитет)
Это расчёт, не финансовый совет: ставки, налоги и риски Джарвис не знает — он считает то, что вы назвали.
"""
from __future__ import annotations

import re

import core
from core import Ctx, skill

NUM = r"(\d[\d\s]*(?:[.,]\d+)?)\s*(тыс\w*|т\.|к|млн|миллион\w*|млрд|миллиард\w*)?"
MULT = {"тыс": 1e3, "т.": 1e3, "к": 1e3, "млн": 1e6, "миллион": 1e6, "млрд": 1e9, "миллиард": 1e9}


def num(value: str, unit: str | None) -> float:
    v = float(re.sub(r"\s", "", value).replace(",", "."))
    for k, m in MULT.items():
        if unit and unit.lower().startswith(k):
            return v * m
    return v


def money(x: float) -> str:
    s = f"{x:,.0f}".replace(",", " ")
    return s if abs(x) >= 100 else f"{x:.2f}".rstrip("0").rstrip(".")


def _find(text: str, words: str) -> float | None:
    m = re.search(rf"(?:{words})\D{{0,12}}?{NUM}", text, re.I)
    return num(m.group(1), m.group(2)) if m else None


def _rate(text: str) -> float | None:
    m = re.search(r"(\d+(?:[.,]\d+)?)\s*(?:%|процент)", text, re.I)
    return float(m.group(1).replace(",", ".")) / 100 if m else None


def _years(text: str) -> float | None:
    m = re.search(r"на (\d+(?:[.,]\d+)?)\s*(год|лет|года|месяц\w*|мес)", text, re.I)
    if not m:
        return None
    v = float(m.group(1).replace(",", "."))
    return v / 12 if m.group(2).startswith("мес") else v


def payback(invest: float, profit: float, per_year: bool = False) -> float:
    """Месяцев до окупаемости."""
    monthly = profit / 12 if per_year else profit
    if monthly <= 0:
        raise ValueError("прибыль должна быть больше нуля")
    return invest / monthly


def roi(invest: float, got: float) -> float:
    if invest <= 0:
        raise ValueError("вложение должно быть больше нуля")
    return (got - invest) / invest


def compound(start: float, rate: float, years: float, monthly_add: float = 0.0) -> float:
    """Ежемесячная капитализация, пополнение в конце месяца."""
    r, n = rate / 12, round(years * 12)
    total = start * (1 + r) ** n
    if monthly_add:
        total += monthly_add * (((1 + r) ** n - 1) / r if r else n)
    return total


def annuity(principal: float, rate: float, years: float) -> float:
    r, n = rate / 12, round(years * 12)
    if n <= 0:
        raise ValueError("срок должен быть больше нуля")
    return principal / n if r == 0 else principal * r / (1 - (1 + r) ** -n)


NOTE = " Это расчёт по вашим цифрам, не финансовый совет."


@skill("finance.payback", title={"ru": "Окупаемость вложений"},
       patterns={"ru": [r"(?:посчитай |рассчитай )?окупаемост\w*"]},
       examples={"ru": ["Посчитай окупаемость: вложение 500 тысяч, прибыль 40 тысяч в месяц"]}, priority=4)
def s_payback(ctx: Ctx) -> str:
    t = ctx.text
    inv = _find(t, r"вложени\w*|вложу|влож\w*|инвестици\w*|стоит|затрат\w*|стоимост\w*")
    prof = _find(t, r"прибыл\w*|доход\w*|зарабатыва\w*|приносит")
    if inv is None or prof is None:
        return "Скажите обе цифры: «вложение 500 тысяч, прибыль 40 тысяч в месяц»."
    per_year = bool(re.search(r"в год|годов", t, re.I))
    m = payback(inv, prof, per_year)
    return (f"Окупится примерно за {m:.1f} мес. ({m / 12:.1f} г.): {money(inv)} ÷ {money(prof / 12 if per_year else prof)} в месяц. "
            "Без учёта налогов, инфляции и роста расходов." + NOTE)


@skill("finance.roi", title={"ru": "Доходность вложения (ROI)"},
       patterns={"ru": [r"\b(?:roi|рои)\b", r"доходност\w* вложени\w*"]},
       examples={"ru": ["Посчитай ROI: вложил 100 тысяч, получил 150 тысяч"]}, priority=4)
def s_roi(ctx: Ctx) -> str:
    t = ctx.text
    inv = _find(t, r"вложил\w*|вложени\w*|потратил\w*|затрат\w*")
    got = _find(t, r"получил\w*|вернул\w*|выручк\w*|стало")
    if inv is None or got is None:
        return "Скажите: «вложил 100 тысяч, получил 150 тысяч»."
    r = roi(inv, got)
    return f"ROI {r:.1%}: прибыль {money(got - inv)} на вложенные {money(inv)}." + NOTE


@skill("finance.compound", title={"ru": "Сложный процент, накопления"},
       patterns={"ru": [r"сложн\w* процент", r"(?:сколько|что) (?:будет|накопится|накоплю) .*(?:под|%)"]},
       examples={"ru": ["Сложный процент: 100 тысяч под 12% на 5 лет, пополнение 5 тысяч в месяц"]}, priority=4)
def s_compound(ctx: Ctx) -> str:
    t = ctx.text
    m = re.search(NUM + r"\s*(?:рубл\w*|сум\w*|доллар\w*|\$)?\s*под", t, re.I)
    start = num(m.group(1), m.group(2)) if m else _find(t, r"сумм\w*|вклад\w*|начальн\w*|положу|положить")
    rate, years = _rate(t), _years(t)
    add = _find(t, r"пополнени\w*|докладыва\w*|добавля\w*") or 0.0
    if start is None or rate is None or years is None:
        return "Скажите сумму, ставку и срок: «100 тысяч под 12% на 5 лет»."
    total = compound(start, rate, years, add)
    put = start + add * round(years * 12)
    return (f"Через {years:g} г. будет около {money(total)}: вложено {money(put)}, проценты {money(total - put)}. "
            "Капитализация ежемесячная, без налогов." + NOTE)


@skill("finance.loan", title={"ru": "Кредит: платёж в месяц и переплата"},
       patterns={"ru": [r"(?:кредит|ипотек\w*|займ|заём)\D{0,20}\d.*(?:под|%)"]},
       examples={"ru": ["Кредит 1 млн под 20% на 3 года"]}, priority=4)
def s_loan(ctx: Ctx) -> str:
    t = ctx.text
    p = _find(t, r"кредит\w*|ипотек\w*|займ\w*|заём")
    rate, years = _rate(t), _years(t)
    if p is None or rate is None or years is None:
        return "Скажите сумму, ставку и срок: «кредит 1 млн под 20% на 3 года»."
    pay = annuity(p, rate, years)
    n = round(years * 12)
    return (f"Платёж около {money(pay)} в месяц, {n} платежей. Всего отдадите {money(pay * n)}, переплата {money(pay * n - p)}. "
            "Аннуитет, без страховок и комиссий." + NOTE)


core._LONG_OK.update({"finance.payback", "finance.roi", "finance.compound", "finance.loan"})
