"""Любая программа голосом: кнопки, меню, вкладки, ссылки, поля и галочки — по их настоящим именам.

  «Нажми кнопку Сохранить», «Кликни на Настройки», «Нажми семь» (калькулятор), «Открой вкладку Вид»,
  «Открой меню Файл», «Перейди на вкладку Загрузки»
  «Что можно нажать?», «Какие кнопки есть?», «Что умеет эта программа?»
  «Найди здесь котики» / «Поищи в программе отчёт» — поле поиска этой программы + Enter
  «Впиши в поле Имя Алекс», «Введи в поле Сумма 500»
  «Включи галочку Автозапуск», «Сними галочку …»
Работает с окном программы, которое сейчас спереди (окно самого Джарвиса пропускается). Каждое действие
проверяется: Джарвис смотрит на окно до и после и честно говорит, если ничего не изменилось.
"""
from __future__ import annotations

import re

import appctl
import core
from core import Ctx, skill

KIND_WORDS = {"кнопк": {"button", "splitbutton"}, "вкладк": {"tab", "listitem", "treeitem"}, "меню": {"menuitem"},
              "пункт": {"menuitem", "listitem", "treeitem"}, "ссылк": {"link"}, "галочк": {"checkbox"},
              "флажок": {"checkbox"}, "раздел": {"listitem", "treeitem", "tab", "link"}}
SEARCH_NAMES = re.compile(r"поиск|search|найти|искать|query|адресн", re.I)
KIND_RU = {"button": "кнопки", "splitbutton": "кнопки", "menuitem": "меню", "tab": "вкладки", "link": "ссылки",
           "listitem": "пункты", "treeitem": "пункты", "checkbox": "галочки", "radio": "переключатели",
           "edit": "поля", "combobox": "поля"}
NO_WINDOW = "Не вижу окна программы спереди, сэр. Откройте её и повторите."
CAPTION = re.compile(r"^(?:Свернуть|Развернуть|Восстановить|Закрыть|Minimize|Maximize|Restore|Close|Система)(?:\s|$)", re.I)


def _short(title: str) -> str:
    t = re.split(r" [—–-] ", title)[-1] if " — " in title or " - " in title else title
    return (t or title)[:40]


def _window():
    hwnd = appctl.target_window()
    return (hwnd, appctl.snapshot(hwnd)) if hwnd else (0, None)


def _changed(before: appctl.Snap, hwnd: int) -> bool:
    appctl.sleep(0.6)
    if appctl.target_window() != hwnd:
        return True                                     # открылось новое окно/диалог поверх
    return appctl.snapshot(hwnd).signature() != before.signature()


def _suggest(snap: appctl.Snap, kinds: set[str] | None, query: str) -> str:
    pool = [c for c in snap.controls if c.name and c.enabled and (kinds is None or c.kind in kinds) and len(c.name) <= 40]
    pool.sort(key=lambda c: -appctl.score(c.name, query))
    names = []
    for c in pool:
        if c.name not in names:
            names.append(c.name)
        if len(names) >= 6:
            break
    return (" Есть: " + ", ".join(f"«{n}»" for n in names) + ".") if names else ""


def press_named(query: str, kinds: set[str] | None = None) -> str:
    query = query.strip(" .!?«»\"")
    hwnd, snap = _window()
    if not hwnd:
        return NO_WINDOW
    pool = kinds or appctl.CLICKABLE
    c = appctl.best(snap.controls, query, pool) or (appctl.best(snap.controls, query, appctl.CLICKABLE) if kinds else None)
    where = _short(snap.title)
    if not c:
        return f"В окне «{where}» не нашёл «{query}».{_suggest(snap, pool, query)}"
    before_state = c.toggled
    try:
        appctl.press(c)
    except Exception as e:  # noqa: BLE001
        core.log.warning("ui press failed: %s", e)
        return f"«{c.name}» нашёл, но нажать не получилось: программа не дала."
    if c.kind == "checkbox":
        after = next((x for x in appctl.snapshot(hwnd).controls if x.name == c.name and x.kind == c.kind), None)
        if after and after.toggled is not None and after.toggled != before_state:
            return f"Галочка «{c.name}» {'включена' if after.toggled else 'снята'}."
    if _changed(snap, hwnd):
        return f"Нажал «{c.name}»."
    return f"Нажал «{c.name}», но в окне ничего не изменилось."


_TARGET = r"(?:(?:на |по )?(?P<k>кнопк\w*|вкладк\w*|меню|пункт\w*|ссылк\w*|раздел\w*) )?(?P<n>.+)"


@skill("app.press", title={"ru": "Нажать кнопку, меню, вкладку или ссылку в любой программе"},
       patterns={"ru": [rf"^(?:джарвис )?(?:нажми|нажать|жми|кликни|тыкни|щёлкни|щелкни)(?: на| по)? {_TARGET}$",
                        r"^(?:джарвис )?(?:открой|перейди на|перейди в|переключись на) (?P<k>вкладк\w*|меню|раздел\w*) (?P<n>.+)$"]},
       examples={"ru": ["Нажми кнопку Сохранить", "Открой вкладку Вид", "Кликни на Настройки"]}, priority=7)
def press_skill(ctx: Ctx):
    k, n = (ctx.match.group("k") or ""), ctx.match.group("n")
    if k == "меню" and re.fullmatch(r"пуск|start", n.strip()):
        return None                                     # «открой меню пуск» — это Windows, не окно программы
    kinds = next((v for w, v in KIND_WORDS.items() if k.startswith(w)), None)
    if k.startswith("вкладк"):
        # «Открой вкладку Github в Яндексе»: такой открытой вкладки нет — открыть сайт новой вкладкой
        site = re.sub(r"\s+(?:в|на)\s+(?:яндекс\w*|браузер\w*|хром\w*|chrome|edge)$", "", n.strip(), flags=re.I).strip()
        reply = press_named(_as_said(ctx, site), kinds)
        if reply.startswith(("В окне", "Не вижу окна")):
            url = _site_url(site)
            if url:
                import os
                os.startfile(url)
                return f"Открываю {site} в новой вкладке."
        return reply
    return press_named(_as_said(ctx, n), kinds)


def _site_url(name: str) -> str:
    """Адрес сайта по названию: из списка сайтов Джарвиса или «github» → github.com."""
    import sys
    apps = sys.modules.get("jarvis_plugin_apps")
    low = name.lower().strip()
    if apps and low in apps.SITES:
        return apps.SITES[low]
    if re.fullmatch(r"[a-z0-9-]+(?:\.[a-z]{2,})+", low):
        return "https://" + low
    if re.fullmatch(r"[a-z0-9-]{3,}", low):
        return f"https://{low}.com"
    return ""


def _as_said(ctx: Ctx, part: str) -> str:
    """Кусок фразы с регистром, как его написали/распознали («Экспорт», а не «экспорт»)."""
    m = re.search(re.escape(part), ctx.text, re.I)
    return m.group(0) if m else part


@skill("app.list", title={"ru": "Что можно нажать в программе (кнопки, меню, вкладки, поля)"},
       patterns={"ru": [r"^(?:джарвис )?(?:что (?:тут |здесь )?можно нажать|какие (?:тут |здесь )?(?:есть )?кнопки(?: есть| тут| здесь)?|"
                        r"что (?:есть )?(?:в этом окне|в этой программе|на экране можно нажать)|что умеет эта программа|"
                        r"какие (?:тут |здесь )?(?:есть )?(?:вкладки|пункты меню|функции)(?: в этой программе)?)$"]},
       examples={"ru": ["Что можно нажать?", "Какие кнопки есть?", "Что умеет эта программа"]}, priority=5)
def list_skill(ctx: Ctx) -> str:
    hwnd, snap = _window()
    if not hwnd:
        return NO_WINDOW
    groups: dict[str, list[str]] = {}
    for c in snap.controls:
        label = KIND_RU.get(c.kind)
        if not label or not c.enabled or not c.name or len(c.name) > 40 or CAPTION.match(c.name):
            continue                                    # «Свернуть/Закрыть окно» есть у всех — не функции программы
        lst = groups.setdefault(label, [])
        if c.name not in lst and len(lst) < 10:
            lst.append(c.name)
    if not groups:
        return f"В окне «{_short(snap.title)}» не вижу кнопок с именами: программа их не показывает Windows."
    order = ["меню", "вкладки", "кнопки", "поля", "галочки", "пункты", "ссылки", "переключатели"]
    parts = [f"{g}: " + ", ".join(groups[g]) for g in order if g in groups]
    return f"В «{_short(snap.title)}» — " + "; ".join(parts) + ". Скажите «нажми …»."


def fill(field_query: str | None, text: str, submit: bool) -> str:
    hwnd, snap = _window()
    if not hwnd:
        return NO_WINDOW
    fields = [c for c in snap.controls if c.kind in ("edit", "combobox") and c.enabled]
    if field_query:
        c = appctl.best(fields, field_query)
    else:
        c = next((f for f in fields if SEARCH_NAMES.search(f.name)), None)
    where = _short(snap.title)
    if not c:
        what = f"поле «{field_query}»" if field_query else "поле поиска"
        names = [f"«{f.name}»" for f in fields if f.name][:5]
        return f"В окне «{where}» не нашёл {what}." + (f" Есть поля: {', '.join(names)}." if names else "")
    try:
        appctl.focus(hwnd)
        appctl.set_text(c, text)
    except Exception as e:  # noqa: BLE001
        core.log.warning("ui fill failed: %s", e)
        return f"Поле «{c.name or 'ввода'}» нашёл, но вписать не получилось."
    got = appctl.read_value(c)
    if text.lower() not in (got or "").lower():
        return f"Вписал в «{c.name or 'поле'}», но проверка не видит текста в поле."
    if submit:
        appctl.send_enter()
        return f"Ищу «{text}» в «{where}»."
    return f"Вписал «{text}» в поле «{c.name or 'ввода'}»."


@skill("app.fill", title={"ru": "Вписать текст в поле любой программы или искать в ней"},
       patterns={"ru": [r"^(?:джарвис )?(?P<v>найди|поищи|ищи) (?:здесь|тут|в (?:этой )?программе|"
                        r"в (?:поле |строке )?поиск\w*(?: здесь| тут)?) (?P<t>.+)$",
                        r"^(?:джарвис )?(?:введи|впиши|напиши|вставь) в поле (?P<f>.+)$"]},
       examples={"ru": ["Найди здесь котики", "Впиши в поле Имя Алекс"]}, priority=3)
def fill_skill(ctx: Ctx) -> str:
    g = ctx.match.groupdict()
    raw = re.search(r"(?:здесь|тут|программе|поиск\w*(?: здесь| тут)?|в поле)\s+(.+)$", ctx.text, re.I)   # текст как сказан
    if g.get("t") is not None:
        text = (raw.group(1) if raw else g["t"]).strip(" .!?«»\"")
        return fill(None, text, submit=g.get("v") in ("найди", "поищи", "ищи"))
    rest = (raw.group(1) if raw else g["f"]).strip(" .!?")
    words = rest.split()
    if len(words) < 2:
        return "Скажите, в какое поле и что вписать: «впиши в поле Имя Алекс»."
    # граница «имя поля | текст»: самое длинное начало, которое похоже на имя поля в окне
    hwnd = appctl.target_window()
    if not hwnd:
        return NO_WINDOW
    fields = [c for c in appctl.snapshot(hwnd).controls if c.kind in ("edit", "combobox") and c.name]
    split = 1
    for i in range(min(4, len(words) - 1), 0, -1):
        if any(appctl.score(f.name, " ".join(words[:i])) >= 0.75 for f in fields):
            split = i
            break
    return fill(" ".join(words[:split]), " ".join(words[split:]).strip("«»\""), submit=False)


@skill("app.toggle", title={"ru": "Включить или снять галочку в программе"},
       patterns={"ru": [r"^(?:джарвис )?(?P<a>включи|выключи|отметь|сними|поставь|убери) (?:галочку|флажок|переключатель|опцию)(?: у| на)? (?P<n>.+)$"]},
       examples={"ru": ["Включи галочку Автозапуск", "Сними галочку Уведомления"]}, priority=4)
def toggle_skill(ctx: Ctx) -> str:
    want_on = ctx.match.group("a") in ("включи", "отметь", "поставь")
    hwnd, snap = _window()
    if not hwnd:
        return NO_WINDOW
    n = ctx.match.group("n").strip(" .!?«»\"")
    c = appctl.best(snap.controls, n, {"checkbox", "button", "radio", "listitem"})
    if not c:
        return f"В окне «{_short(snap.title)}» не нашёл галочку «{n}».{_suggest(snap, {'checkbox'}, n)}"
    if c.toggled is not None and c.toggled == want_on:
        return f"«{c.name}» и так {'включено' if want_on else 'выключено'}."
    try:
        appctl.press(c)
    except Exception:  # noqa: BLE001
        return f"«{c.name}» нашёл, но переключить не получилось."
    after = next((x for x in appctl.snapshot(hwnd).controls if x.name == c.name and x.kind == c.kind), None)
    if after is None or after.toggled is None:
        return f"Нажал «{c.name}», но состояние проверить не могу."
    if after.toggled == want_on:
        return f"«{c.name}» {'включено' if want_on else 'выключено'}."
    return f"Нажал «{c.name}», но оно осталось {'выключенным' if want_on else 'включённым'}."


core._LONG_OK.update({"app.press", "app.fill", "app.toggle", "app.list"})
