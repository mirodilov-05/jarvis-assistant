"""Общий реестр повседневных инструментов: одна фабрика для Prime OS и SSE-сервера сферы.

Раньше реестр инструментов дублировался: prime/main.py собирал свой, а
events_server.py — свой (срезанный). Теперь один и тот же build_daily_registry()
даёт и окну Джарвиса, и 3D-сфере одинаковый набор: дела, цели, заметки, расходы,
таймеры, калькулятор, погода, сводка дня, интернет, перевод, курсы и обучение
командам. Что добавилось для повседневной работы:

  finish_task_text  «сделал купить хлеб» — голосом, без номера
  timers            «таймер на 10 минут», «напомни через 20 минут размяться» —
                    настоящие таймеры с событием timer.fired в шину
  calculate         «посчитай 15% от 4500» — без eval(), белый список AST
  weather           «погода в Ташкенте» — wttr.in, без ключей
  expenses_summary  «сколько я потратил за неделю»
  day_summary       «сводка дня» — дела + расходы + история за сегодня
  capabilities      «что ты умеешь» — каталог из nlu.CATALOG
  save_alias        «запомни команду вечер = …» — свои команды, раз и навсегда
  save_unknown      непонятая фраза не пропадает: копится для «школы команд»

Сетевые инструменты честно говорят, когда интернета нет, — и подсказывают,
что работает офлайн.
"""
from __future__ import annotations

import asyncio
import datetime as dt
import json
import logging
import urllib.parse
import urllib.request
from typing import Any

from prime.core.fallback import catalog_text
from prime.core.nlu import CATALOG, parse
from prime.core.orchestrator import Registry, Tool
from prime.core.security_guard import Level

log = logging.getLogger("prime.daily")

DEFAULT_CITY = "Ташкент"
_SITES = {
    "ютуб": "https://youtube.com", "ютюб": "https://youtube.com", "youtube": "https://youtube.com",
    "гугл": "https://google.com", "google": "https://google.com",
    "телеграм": "https://web.telegram.org", "телеграмм": "https://web.telegram.org",
    "инстаграм": "https://instagram.com", "instagram": "https://instagram.com",
    "википедия": "https://ru.wikipedia.org", "википедии": "https://ru.wikipedia.org",
    "гитхаб": "https://github.com", "github": "https://github.com",
}

# ---------------------------------------------------------------------------
# Таймеры процесса: событие timer.fired уходит в шину (сфера его показывает)
# ---------------------------------------------------------------------------
_TIMERS: list[asyncio.Task] = []


def build_daily_registry(mem, bus, router=None, root=None) -> tuple[Registry, dict]:
    """(registry, helpers). helpers: {'resolve_aliases': async fn(text) -> text}."""
    registry = Registry()

    # ---- память: дела, цели, заметки, расходы --------------------------------
    async def add_task(text: str, due: str | None = None) -> str:
        tid = await mem.add_task(text, due)
        await bus.publish("task.added", id=tid, text=text)
        return f"Записал дело: {text}." + (f" Срок: {due}." if due else "")

    async def list_tasks() -> str:
        tasks = await mem.open_tasks()
        return ("Главное: " + "; ".join(t["text"] for t in tasks[:3]) + ".") if tasks else "Открытых дел нет."

    async def finish_task(task_id: int) -> str:
        tasks = await mem.open_tasks()
        if not (1 <= int(task_id) <= len(tasks)):
            return f"Дела с номером {task_id} нет. Скажите «мои дела» — я назову номера."
        await mem.finish_task(tasks[int(task_id) - 1]["id"])
        await bus.publish("task.done", id=tasks[int(task_id) - 1]["id"])
        return f"Готово: «{tasks[int(task_id) - 1]['text']}» — выполнено."

    async def finish_task_text(text: str) -> str:
        tasks = await mem.open_tasks()
        words = {w[:4] for w in text.lower().split()}
        best, score = None, 0
        for t in tasks:
            s = len(words & {w[:4] for w in t["text"].lower().split()})
            if s > score:
                best, score = t, s
        if not best or score < 1:
            return "Похожего дела не нашёл. Скажите «мои дела» — и номер, я отмечу."
        await mem.finish_task(best["id"])
        await bus.publish("task.done", id=best["id"])
        return f"Готово: «{best['text']}» — выполнено."

    async def add_goal(title: str) -> str:
        gid = await mem.add_goal(title)
        return f"Записал цель: {title}. Номер {gid}."

    async def goals_progress() -> str:
        goals = await mem.goals()
        return ("; ".join(g["title"] for g in goals) + ".") if goals else "Целей пока нет."

    async def add_note(text: str) -> str:
        await mem.add_note(text)
        return "Записал заметку."

    async def list_notes(today_only: bool = False) -> str:
        notes = await mem.notes(limit=10, today_only=today_only)
        if not notes:
            return "Заметок нет." if not today_only else "За сегодня заметок нет."
        return "; ".join(f"{i}. {n['text'][:80]}" for i, n in enumerate(notes, 1)) + "."

    async def search_notes(query: str) -> str:
        notes = await mem.search_notes(query)
        if not notes:
            return f"В заметках нет ничего про «{query}»."
        return "; ".join(f"{i}. {n['text'][:80]}" for i, n in enumerate(notes, 1)) + "."

    async def delete_note(note_id: int = 0) -> str:
        n = await mem.delete_note(int(note_id))
        return f"Удалил заметку: «{n['text'][:60]}»." if n else "Такой заметки нет."

    async def add_expense(amount: float, category: str) -> str:
        await mem.add_expense(float(amount), category)
        return f"Записал расход: {amount:g} ({category})."

    async def expenses_summary(period: str = "today") -> str:
        now = dt.datetime.now()
        if period == "week":
            start = (now - dt.timedelta(days=now.weekday())).replace(hour=0, minute=0, second=0)
            title = "За неделю"
        elif period == "month":
            start = now.replace(day=1, hour=0, minute=0, second=0)
            title = "В этом месяце"
        else:
            start = now.replace(hour=0, minute=0, second=0)
            title = "Сегодня"
        rows = await mem.expenses_between(start.isoformat(timespec="seconds"), "9999")
        if not rows:
            return f"{title} расходов нет."
        total = sum(r["amount"] for r in rows)
        by_cat: dict[str, float] = {}
        for r in rows:
            by_cat[r["category"]] = by_cat.get(r["category"], 0) + r["amount"]
        top = sorted(by_cat.items(), key=lambda kv: -kv[1])[:4]
        return f"{title}: {total:g} — " + ", ".join(f"{c} {v:g}" for c, v in top) + "."

    # ---- таймеры и будильники ------------------------------------------------
    async def set_timer(minutes: float, text: str = "таймер") -> str:
        mins = max(0.05, min(24 * 60, float(minutes or 0)))
        label = text or "таймер"

        async def fire():
            await asyncio.sleep(mins * 60)
            await bus.publish("timer.fired", text=label, minutes=mins)
            await mem.log_turn("jarvis", f"Таймер: {label}")

        t = asyncio.create_task(fire())
        _TIMERS.append(t)
        t.add_done_callback(lambda _t: _TIMERS.remove(t) if t in _TIMERS else None)
        if mins < 1:
            human = f"{round(mins * 60)} секунд"
        elif mins < 60:
            human = f"{mins:g} " + ("минуту" if mins == 1 else "минуты" if mins % 1 == 0 and 1 < mins < 5 else "минут")
        else:
            h, m = divmod(mins, 60)
            human = f"{h:g} ч" + (f" {m:g} мин" if m else "")
        return f"Таймер на {human}: {label}." if label != "таймер" else f"Таймер на {human} пошёл."

    async def set_alarm(time: str) -> str:
        h, m = (int(x) for x in time.split(":")[:2])
        now = dt.datetime.now()
        when = now.replace(hour=h, minute=m, second=0, microsecond=0)
        if when <= now:
            when += dt.timedelta(days=1)
        mins = (when - now).total_seconds() / 60
        await set_timer(mins, f"будильник на {time}")
        return f"Будильник на {time} (через {mins / 60:.1f} ч)."

    async def timers_status() -> str:
        live = [t for t in _TIMERS if not t.done()]
        return f"Активных таймеров: {len(live)}." if live else "Таймеров нет."

    async def cancel_timers() -> str:
        live = [t for t in _TIMERS if not t.done()]
        for t in live:
            t.cancel()
        return f"Отменил таймеров: {len(live)}."

    # ---- информация ----------------------------------------------------------
    async def now_datetime() -> str:
        now = dt.datetime.now()
        return f"Сейчас {now:%H:%M}, {now:%d.%m.%Y}, {_WD[now.weekday()]}."

    async def calculate(expression: str) -> str:
        from prime.core.nlu import _arith
        try:
            value = _arith(expression)
        except Exception:  # noqa: BLE001 — не арифметика
            return f"Не понял пример «{expression}»."
        if isinstance(value, float):
            value = round(value, 6)
            value = int(value) if value.is_integer() else value
        return f"Получается {value}."

    async def day_summary() -> str:
        today = dt.date.today().isoformat()
        tasks = await mem.open_tasks()
        rows = await mem.expenses_between(f"{today}T00:00:00", "9999")
        notes = await mem.notes(limit=5, today_only=True)
        spent = sum(r["amount"] for r in rows)
        parts = [f"дел открыто: {len(tasks)}", f"потрачено: {spent:g}"]
        if notes:
            parts.append(f"заметок за день: {len(notes)}")
        return "Итог дня: " + ", ".join(parts) + "."

    async def capabilities() -> str:
        await bus.publish("capabilities.show")
        return catalog_text()

    # ---- интернет (честно: нет сети — так и скажем) ---------------------------
    async def _get(url: str, timeout: float = 6.0) -> dict | str:
        def call():
            with urllib.request.urlopen(url, timeout=timeout) as r:
                return json.loads(r.read())
        return await asyncio.to_thread(call)

    async def weather(city: str = "") -> str:
        c = (city or DEFAULT_CITY).strip()
        try:
            data = await _get(f"https://wttr.in/{urllib.parse.quote(c)}?format=j1")
            cur = data["current_condition"][0]
            desc = next((l.get("value", "") for l in cur.get("lang_ru", [])[:1]), "")
            return (f"{c.capitalize()}: {cur['temp_C']}°, ощущается как {cur['FeelsLikeC']}°, "
                    f"{desc or cur['weatherDesc'][0]['value'].lower()}, ветер {cur['windspeedKmph']} км/ч.")
        except Exception as e:  # noqa: BLE001 — нет интернета так нет
            log.info("weather failed: %s", type(e).__name__)
            return "Погоду не достал: интернета нет. Зато офлайн работают: дела, таймеры, заметки, расчёты."

    async def rates(what: str = "") -> str:
        try:
            data = await _get("https://open.er-api.com/v6/latest/USD")
            r, s = data["rates"]["RUB"], data["rates"]["UZS"]
            return f"Доллар: {r:.2f} рублей, {s:.0f} сумов. Крипту и подробности — «найди в интернете курс биткоина»."
        except Exception:  # noqa: BLE001
            return "Курсы не достал: интернета нет. Офлайн работают: дела, таймеры, заметки, расчёты."

    async def convert_currency(amount: float, frm: str, to: str) -> str:
        codes = {"доллар": "USD", "евро": "EUR", "рубл": "RUB", "сум": "UZS", "тенге": "KZT"}
        f = next((v for k, v in codes.items() if k in frm.lower()), "")
        t = next((v for k, v in codes.items() if k in to.lower()), "")
        if not f or not t:
            return f"Валюту не понял: {frm} в {to}. Пример: «100 долларов в сумах»."
        try:
            data = await _get(f"https://open.er-api.com/v6/latest/{f}")
            got = float(amount) * data["rates"][t]
            return f"{amount:g} {f} = {got:,.2f} {t}."
        except Exception:  # noqa: BLE001
            return "Курс не достал: интернета нет. Офлайн работают: дела, таймеры, заметки, расчёты."

    async def web_search(query: str) -> str:
        q = (query or "").strip()
        if not q:
            return "Что искать? Скажите: «найди в интернете …»."
        try:
            import webbrowser
            webbrowser.open("https://duckduckgo.com/?q=" + urllib.parse.quote(q))
            return f"Открыл поиск: {q}. Полный ответ дам при подключённом мозге."
        except Exception:  # noqa: BLE001
            return "Браузер не открылся, но вот что работает офлайн: дела, таймеры, заметки, расчёты."

    async def open_url(site: str) -> str:
        url = _SITES.get(site.strip().lower())
        if not url:
            return "Такой сайт не знаю. Открываю: ютуб, гугл, телеграм, инстаграм, википедия, гитхаб."
        try:
            import webbrowser
            webbrowser.open(url)
            return f"Открыл: {site}."
        except Exception:  # noqa: BLE001
            return "Браузер не открылся."

    async def translate(text: str, language: str) -> str:
        if router is None:
            return ("Переводу нужен мозг (Gemini или локальная модель), а он не подключён. "
                    "Офлайн работают: дела, таймеры, заметки, расчёты.")
        reply, engine = await router.complete(
            f"Ты переводчик. Переведи фразу на {language}. Ответь только переводом.",
            text)
        return reply

    async def ask_brain(question: str) -> str:
        if router is None:
            from prime.core.fallback import help_reply
            return help_reply(question)
        reply, engine = await router.complete(
            "Ты — Джарвис, краткий и точный помощник. Отвечай по-русски одной фразой.", question, need_cloud=True)
        if engine == "offline":
            # Мозга нет — но не «не умею»: рабочие примеры команд вместо отказа
            from prime.core.fallback import help_reply
            return help_reply(question)
        return reply

    # ---- обучение командам и «школа» непонятных фраз ---------------------------
    async def save_alias(phrase: str, means: str) -> str:
        if not phrase or not means:
            return "Формат: «запомни команду вечер = выключи телевизор и добавь дело лечь спать»."
        await mem.save_alias(phrase, means)
        return f"Запомнил команду: «{phrase}» значит «{means}»."

    async def resolve_aliases(text: str) -> str:
        """«вечер» -> то, чему пользователь научил («выключи телевизор и …»)."""
        from prime.core.nlu import norm as _norm
        alias = await mem.get_alias(_norm(text))
        return alias["means"] if alias else text

    async def save_unknown(phrase: str) -> None:
        try:
            await mem.save_unknown(phrase)
        except Exception:  # noqa: BLE001 — школа команд не должна ронять ответ
            log.debug("unknown phrase not saved")

    # ---- регистрация -----------------------------------------------------------
    tools = (
        Tool("add_task", Level.SAFE_WRITE, "Добавить дело", add_task),
        Tool("list_tasks", Level.READ_ONLY, "Главные дела", list_tasks),
        Tool("finish_task", Level.SAFE_WRITE, "Отметить дело выполненным", finish_task),
        Tool("finish_task_text", Level.SAFE_WRITE, "Отметить дело по словам", finish_task_text),
        Tool("add_goal", Level.SAFE_WRITE, "Добавить цель", add_goal),
        Tool("goals_progress", Level.READ_ONLY, "Прогресс по целям", goals_progress),
        Tool("add_note", Level.SAFE_WRITE, "Записать заметку", add_note),
        Tool("list_notes", Level.READ_ONLY, "Последние заметки", list_notes),
        Tool("search_notes", Level.READ_ONLY, "Найти в заметках", search_notes),
        Tool("delete_note", Level.SAFE_WRITE, "Удалить заметку", delete_note),
        Tool("add_expense", Level.SAFE_WRITE, "Записать расход", add_expense),
        Tool("expenses_summary", Level.READ_ONLY, "Расходы за день/неделю/месяц", expenses_summary),
        Tool("set_timer", Level.SAFE_WRITE, "Поставить таймер", set_timer),
        Tool("set_alarm", Level.SAFE_WRITE, "Будильник", set_alarm),
        Tool("timers_status", Level.READ_ONLY, "Активные таймеры", timers_status),
        Tool("cancel_timers", Level.SAFE_WRITE, "Отменить таймеры", cancel_timers),
        Tool("calculate", Level.READ_ONLY, "Посчитать", calculate),
        Tool("now_datetime", Level.READ_ONLY, "Время и дата", now_datetime),
        Tool("day_summary", Level.READ_ONLY, "Сводка дня", day_summary),
        Tool("capabilities", Level.READ_ONLY, "Что я умею", capabilities),
        Tool("weather", Level.READ_ONLY, "Погода (нужен интернет)", weather, timeout_s=10),
        Tool("rates", Level.READ_ONLY, "Курс валют (нужен интернет)", rates, timeout_s=10),
        Tool("convert_currency", Level.READ_ONLY, "Перевести валюту (нужен интернет)", convert_currency, timeout_s=10),
        Tool("web_search", Level.SAFE_WRITE, "Поиск в интернете", web_search),
        Tool("open_url", Level.SAFE_WRITE, "Открыть сайт", open_url),
        Tool("translate", Level.READ_ONLY, "Перевести фразу (нужен мозг)", translate, timeout_s=45),
        Tool("save_alias", Level.SAFE_WRITE, "Запомнить свою команду", save_alias),
    )
    for t in tools:
        registry.add(t)
    if router is not None:
        registry.add(Tool("ask_brain", Level.READ_ONLY, "Вопрос мозгу (Gemini или локальная модель)",
                          ask_brain, timeout_s=45))
    return registry, {"resolve_aliases": resolve_aliases, "save_unknown": save_unknown, "parse": parse}


def catalog_payload() -> list[dict[str, Any]]:
    """Каталог для /api/capabilities и страницы сферы."""
    return [{"category": title, "examples": exs} for title, exs in CATALOG]


_WD = ["понедельник", "вторник", "среда", "четверг", "пятница", "суббота", "воскресенье"]
