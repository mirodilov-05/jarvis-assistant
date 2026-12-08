"""Облачный мозг Джарвиса: отвечает сам, когда ноутбук выключен.

Порядок разбора фразы (как у Джарвиса на ноутбуке — сначала свои правила, ИИ только когда нужно):
  1. запрещённое (деньги, пароли, экзамены) — отказ сразу;
  2. понятные команды правилами, без ИИ: заметки, дела, напоминания, «что ты знаешь обо мне», время, статус ноутбука;
  3. команды для компьютера (открой, громкость, выключи…) — в очередь ноутбуку; выключен — выполнятся, когда включится;
  4. всё остальное — ИИ (Groq/Gemini через LLMRelay) одним вызовом: он и отвечает, и решает, не нужно ли что-то
     сохранить (заметку, дело, напоминание, факт) или передать ноутбуку. В подсказке — факты о хозяине, открытые
     дела, ближайшие напоминания и последние реплики, поэтому Джарвис помнит контекст разговора.
"""

from __future__ import annotations

import datetime as dt
import json
import re
import time
from typing import Any, Callable, Optional

try:
    from zoneinfo import ZoneInfo
except ImportError:  # pragma: no cover
    ZoneInfo = None  # type: ignore

NUM = {"одну": 1, "одна": 1, "один": 1, "полчаса": 30, "две": 2, "два": 2, "три": 3, "четыре": 4, "пять": 5, "шесть": 6,
       "семь": 7, "восемь": 8, "девять": 9, "десять": 10, "пятнадцать": 15, "двадцать": 20, "тридцать": 30, "сорок": 40,
       "пятьдесят": 50, "пару": 2, "полтора": 1.5}
UNIT = {"сек": 1, "мин": 60, "час": 3600, "ден": 86400, "дня": 86400, "дне": 86400, "недел": 604800}

# команды, которые делает только компьютер: их не изображаем в облаке, а отдаём ноутбуку
PC = re.compile(
    r"^(?:джарвис[,\s]+)?(?:открой|запусти|закрой|сверни|разверни|включи|выключи|перезагрузи|громче|тише|громкость|звук|"
    r"сделай (?:громче|тише|скриншот)|скриншот|поставь на паузу|пауза|следующ\w+ (?:трек|песн)|переключи|"
    r"заблокируй|блокировка|режим|найди файл|покажи файл|напечатай|вставь|скопируй|отправь|напиши .{0,40} (?:в телеграм|в ватсап))",
    re.I)
# «включи/выключи» про сам бот или напоминание — не про ПК
NOT_PC = re.compile(r"напомина|уведомлен", re.I)


def _norm(t: str) -> str:
    return re.sub(r"\s+", " ", (t or "").replace("ё", "е")).strip()


class Clock:
    """Время хозяина (USER_TZ, по умолчанию Ташкент): «в 9 утра» — это его 9 утра, а не сервера."""

    def __init__(self, tz: str = "Asia/Tashkent", now: Callable[[], float] = time.time):
        self.now = now
        try:
            self.tz = ZoneInfo(tz) if ZoneInfo else dt.timezone(dt.timedelta(hours=5))
        except Exception:  # noqa: BLE001 — нет базы зон: фиксированное +5
            self.tz = dt.timezone(dt.timedelta(hours=5))

    def local(self, ts: Optional[float] = None) -> dt.datetime:
        return dt.datetime.fromtimestamp(self.now() if ts is None else ts, self.tz)

    def human(self, ts: float) -> str:
        d, today = self.local(ts), self.local().date()
        day = "сегодня" if d.date() == today else "завтра" if d.date() == today + dt.timedelta(days=1) else d.strftime("%d.%m")
        return f"{day} в {d:%H:%M}"

    def parse_when(self, text: str) -> tuple[Optional[float], str]:
        """Ищет в фразе время и возвращает (метка времени, фраза без него). Понимает «через 10 минут», «через час»,
        «в 18:30», «в 9 утра», «завтра в 8», «послезавтра», «в понедельник» не понимает — это решит ИИ."""
        o = _norm(text)                  # оригинал: регистр имён («Алишеру») сохраняем
        t = o.lower()
        now = self.local()
        m = re.search(r"через\s+(?:(\d+(?:[.,]\d+)?|[а-я]+)\s+)?(сек\w*|мин\w*|час\w*|ден\w*|дня|дней|недел\w*)", t)
        if m:
            n_raw = m.group(1)
            n = 1.0 if not n_raw else float(n_raw.replace(",", ".")) if n_raw[0].isdigit() else NUM.get(n_raw)
            if n_raw == "полчаса" or "полчаса" in t[m.start():m.end() + 1]:
                n, unit = 30, 60
            else:
                unit = next((v for k, v in UNIT.items() if m.group(2).startswith(k)), 60)
            if n:
                return self.now() + float(n) * unit, _norm(o[:m.start()] + o[m.end():])
        if re.search(r"через полчаса", t):
            i = t.index("через полчаса")
            return self.now() + 1800, _norm(o[:i] + o[i + 13:])
        day = 0
        dm = re.search(r"\b(послезавтра|завтра|сегодня)\b", t)
        if dm:
            day = {"сегодня": 0, "завтра": 1, "послезавтра": 2}[dm.group(1)]
        m = re.search(r"\bв\s+(\d{1,2})(?:[:.](\d{2})|\s*час\w*)?(?:\s+(утра|дня|вечера|ночи))?", t)
        if m and int(m.group(1)) < 24:
            h, mi = int(m.group(1)), int(m.group(2) or 0)
            part = m.group(3)
            if part in ("дня", "вечера") and h < 12:
                h += 12
            if part == "ночи" and h == 12:
                h = 0
            target = now.replace(hour=h, minute=mi, second=0, microsecond=0) + dt.timedelta(days=day)
            if not dm and target <= now:
                target += dt.timedelta(days=1)
            cut = sorted([(m.start(), m.end())] + ([(dm.start(1), dm.end(1))] if dm else []), reverse=True)
            rest = o
            for a, b in cut:
                rest = rest[:a] + rest[b:]
            return target.timestamp(), _norm(rest)
        if dm and day:
            target = now.replace(hour=9, minute=0, second=0, microsecond=0) + dt.timedelta(days=day)
            return target.timestamp(), _norm(o[:dm.start(1)] + o[dm.end(1):])
        return None, o

    def parse_iso(self, s: str) -> Optional[float]:
        try:
            d = dt.datetime.fromisoformat(str(s).strip().replace(" ", "T"))
        except ValueError:
            return None
        if d.tzinfo is None:
            d = d.replace(tzinfo=self.tz)
        return d.timestamp()


def _clean_tail(s: str) -> str:
    s = re.sub(r"^(?:мне|что|о том,? что|о том|про|об|о|чтобы)\s+", "", _norm(s), flags=re.I)
    return s.strip(" ,.:;—-")


def _cap(s: str) -> str:
    return s[:1].upper() + s[1:] if s else s


def _list(items: list[dict], fmt: Callable[[dict], str], empty: str, title: str) -> str:
    if not items:
        return empty
    return title + "\n" + "\n".join(f"{i}. {fmt(r)}" for i, r in enumerate(items, 1))


class Brain:
    def __init__(self, memory, store=None, llm=None, clock: Optional[Clock] = None, name: str = "Джарвис"):
        self.m, self.store, self.llm, self.clock, self.name = memory, store, llm, clock or Clock(), name

    # ------------------------------------------------------------------ вход
    async def handle(self, text: str, source: str = "telegram", chat: str = "", idem: str = "") -> dict:
        text = _norm(text)
        if not text:
            return {"text": "Я вас не расслышал.", "who": "jarvis"}
        self.m.say("user", text, source)
        out = await self._route(text, source, chat, idem)
        self.m.say("jarvis", out["text"], source, out.get("who", "jarvis"))
        return out

    async def _route(self, text: str, source: str, chat: str, idem: str = "") -> dict:
        raw = re.sub(r"^(?:джарвис|jarvis)[,\s]+", "", text, flags=re.I).rstrip(".!?")
        low = raw.lower()              # те же позиции, что в raw: из raw берём текст с исходным регистром
        from .server import classify  # одна защита на всё облако
        if classify(low) == "forbidden":
            return {"text": "Запрещено: деньги, пароли, коды и сдачу экзаменов я не делаю — только вы сами.", "who": "jarvis"}
        for rule in (self._notes, self._todos, self._reminders, self._facts, self._misc):
            r = rule(low, raw)
            if r:
                return {"text": r, "who": "jarvis"}
        if PC.search(low) and not NOT_PC.search(low):
            return self._to_laptop(text, source, chat, idem)
        return await self._ai(text, source, chat)

    # ------------------------------------------------------------- правила
    def _notes(self, low: str, raw: str) -> Optional[str]:
        if re.fullmatch(r"(?:покажи |открой |прочитай )?(?:мои |все )?заметки|что я (?:записал|записывал)|список заметок", low):
            return _list(self.m.list("notes", 20), lambda r: r["text"], "Заметок пока нет. Скажите «запиши …».", "Ваши заметки:")
        m = re.match(r"(?:удали|сотри|убери) заметк\w*\s+(?:про |о |об )?(.+)", low)
        if m:
            hits = self.m.find("notes", m.group(1))
            if not hits:
                return f"Не нашёл заметку про «{m.group(1)}»."
            if len(hits) > 1:
                return _list(hits[:8], lambda r: r["text"], "", "Нашёл несколько, уточните:")
            self.m.delete("notes", hits[0]["uid"])
            return f"Удалил заметку: «{hits[0]['text']}»."
        m = re.match(r"(?:запиши|заметка|сделай заметку|добавь заметку|создай заметку|запомни)[:,]?\s+(?:что\s+)?(.+)", low)
        if m and not re.match(r"(?:запомни)[:,]?\s+(?:что\s+)?(?:я|меня|мне|мой|моя|мое|мои|у меня)\b", low):
            body = raw[m.start(1):m.end(1)]
            n = self.m.add("notes", _cap(body.strip(" .")), "голос")
            return f"Записал: «{n['text']}»."
        return None

    def _todos(self, low: str, raw: str) -> Optional[str]:
        if re.fullmatch(r"(?:покажи |какие |что у меня за )?(?:мои |все )?(?:дела|задачи)(?: на сегодня)?|список дел|что (?:мне )?(?:нужно |надо )?сделать",
                        low):
            items = self.m.list("todos", 30, include_done=False)
            return _list(items, lambda r: r["text"] + (f" (до {self.clock.human(r['due'])})" if r["due"] else ""),
                         "Открытых дел нет.", f"Открытых дел: {len(items)}")
        m = re.match(r"(?:добавь (?:в )?(?:дело|задачу|в дела|в список дел|в задачи)|новое дело|новая задача|задача|"
                     r"мне нужно|мне надо|не забыть)[:,]?\s+(.+)", low)
        if m:
            due, body = self.clock.parse_when(raw[m.start(1):m.end(1)])
            r = self.m.add("todos", _cap(_clean_tail(body)), "голос", due=due or 0)
            return f"Добавил в дела: «{r['text']}»" + (f", срок {self.clock.human(due)}." if due else ".")
        m = re.match(r"(?:я )?(?:сделал|сделала|выполнил|выполнила|готово|закрой дело|отметь(?: как)? (?:сделанн\w+|выполненн\w+)?)[:,]?\s*(.+)", low)
        if m and m.group(1):
            hits = [h for h in self.m.find("todos", m.group(1)) if not h["done"]]
            if not hits:
                return None if not self.m.list("todos", 1, include_done=False) else f"Не нашёл открытое дело «{m.group(1)}»."
            for h in hits[:1]:
                self.m.update("todos", h["uid"], done=1)
            return f"Отметил сделанным: «{hits[0]['text']}». 👍"
        m = re.match(r"(?:удали|убери) (?:дело|задачу)\s+(.+)", low)
        if m:
            hits = self.m.find("todos", m.group(1))
            if not hits:
                return f"Не нашёл дело «{m.group(1)}»."
            self.m.delete("todos", hits[0]["uid"])
            return f"Удалил дело «{hits[0]['text']}»."
        return None

    def _reminders(self, low: str, raw: str) -> Optional[str]:
        if re.fullmatch(r"(?:покажи |какие )?(?:мои |все )?напоминания|о чем ты (?:мне )?напомнишь", low):
            return _list(self.m.list("reminders", 20), lambda r: f"{self.clock.human(r['at'])} — {r['text']}",
                         "Напоминаний нет.", "Напомню:")
        m = re.match(r"(?:отмени|удали|убери) напоминани\w*\s*(?:про |о |об )?(.*)", low)
        if m:
            hits = self.m.find("reminders", m.group(1)) if m.group(1) else self.m.list("reminders", 1)
            if not hits:
                return "Такого напоминания нет."
            self.m.delete("reminders", hits[0]["uid"])
            return f"Отменил напоминание «{hits[0]['text']}»."
        m = re.match(r"(?:напомни|напоминание|поставь напоминание)[:,]?\s*(.*)", low)
        if not m:
            m2 = re.match(r"(?:поставь )?таймер(?: на)?\s+(.+)", low)
            if m2:
                at, _ = self.clock.parse_when("через " + m2.group(1))
                if at:
                    r = self.m.add("reminders", "Таймер вышел", "голос", at=at)
                    return f"Таймер поставлен: сработает {self.clock.human(r['at'])}."
            return None
        at, rest = self.clock.parse_when(raw[m.start(1):m.end(1)])
        what = _cap(_clean_tail(rest)) or "Вы просили напомнить"
        if not at:
            return None          # время сказано словами, которые правила не знают: разберёт ИИ
        every = 86400 if re.search(r"каждый день|ежедневно", low) else 604800 if "каждую неделю" in low else 0
        what = re.sub(r"\s*(?:каждый день|ежедневно|каждую неделю)\s*", " ", what, flags=re.I).strip() or what
        r = self.m.add("reminders", what, "голос", at=at, repeat_s=every)
        return f"Напомню {self.clock.human(r['at'])}: «{r['text']}»." + (" Каждый день." if every == 86400 else "")

    def _facts(self, low: str, raw: str) -> Optional[str]:
        if re.fullmatch(r"что ты (?:знаешь|помнишь) (?:обо мне|про меня)|что ты обо мне знаешь|кто я", low):
            return _list(self.m.list("facts", 40), lambda r: r["text"], "Пока ничего. Скажите «запомни, что я …».",
                         "Вот что я о вас помню:")
        m = re.match(r"запомни[:,]?\s+(?:что\s+)?((?:я|меня|мне|мой|моя|мое|мои|у меня)\b.+)", low)
        if m:
            f = self.m.add("facts", _cap(raw[m.start(1):m.end(1)].strip(" .")), "голос")
            return f"Запомнил: «{f['text']}»."
        m = re.match(r"забудь(?:,? что)?\s+(.+)", low)
        if m:
            hits = self.m.find("facts", m.group(1))
            if not hits:
                return f"Я и не помнил «{m.group(1)}»."
            self.m.delete("facts", hits[0]["uid"])
            return f"Забыл: «{hits[0]['text']}»."
        return None

    def _misc(self, low: str, raw: str) -> Optional[str]:
        if re.fullmatch(r"(?:который час|сколько (?:сейчас )?времени|время)", low):
            return f"Сейчас {self.clock.local():%H:%M}."
        if re.fullmatch(r"(?:какое )?(?:сегодня )?(?:число|дата|какой сегодня день)(?: сегодня)?", low):
            d = self.clock.local()
            days = ["понедельник", "вторник", "среда", "четверг", "пятница", "суббота", "воскресенье"]
            return f"Сегодня {d:%d.%m.%Y}, {days[d.weekday()]}."
        if re.fullmatch(r"(?:ноутбук|компьютер|пк) (?:на связи|включен|онлайн)\??|статус(?: ноутбука)?|/status", low):
            return "Ноутбук на связи — команды для компьютера выполню сразу." if self.laptop_online() else \
                "Ноутбук сейчас выключен или без сети. Всё остальное я делаю сам, а команды для компьютера выполню, когда он включится."
        return None

    def laptop_online(self) -> bool:
        return bool(self.store and self.store.node_online())

    # --------------------------------------------------------- на ноутбук
    def _to_laptop(self, text: str, source: str, chat: str, idem: str = "") -> dict:
        if not self.store:
            return {"text": "Связи с ноутбуком нет — эту команду может выполнить только компьютер.", "who": "jarvis"}
        t, _ = self.store.add_task(text, source=source[:20] or "telegram", idem=idem, chat=chat)
        if t["status"] == "failed":
            return {"text": t["result"], "who": "jarvis", "task": t["id"]}
        if t["status"] == "awaiting_approval":
            return {"text": "Это действие на компьютере нужно подтвердить — пришлю кнопки «Да / Нет».", "who": "jarvis", "task": t["id"]}
        on = self.laptop_online()
        return {"text": "Передал ноутбуку, сейчас выполнит." if on else
                "Ноутбук сейчас выключен — команда в очереди, выполню, как только он включится, и пришлю результат.",
                "who": "jarvis", "task": t["id"]}

    # ------------------------------------------------------------------ ИИ
    def prompt(self) -> str:
        snap = self.m.snapshot()
        now = self.clock.local()
        facts = "\n".join("- " + f["text"] for f in snap["facts"][:40]) or "- (пока ничего)"
        open_todos = [x for x in snap["todos"] if not x["done"]][:20]
        todos = "\n".join(f"- {t['text']}" + (f" (срок {self.clock.human(t['due'])})" if t["due"] else "") for t in open_todos) or "- (нет)"
        rem = "\n".join(f"- {self.clock.human(r['at'])}: {r['text']}" for r in snap["reminders"][:10]) or "- (нет)"
        notes = "\n".join("- " + n["text"][:160] for n in snap["notes"][:15]) or "- (нет)"
        return f"""Ты — {self.name}, личный голосовой ассистент хозяина (как Джарвис у Тони Старка): вежливый, по делу, с лёгким юмором.
Сейчас ты работаешь в облаке через Telegram. Ноутбук хозяина {'на связи' if self.laptop_online() else 'выключен'}.
Текущее время у хозяина: {now:%Y-%m-%d %H:%M} ({['пн','вт','ср','чт','пт','сб','вс'][now.weekday()]}).
Отвечай на языке вопроса, коротко (1–4 предложения), без markdown-таблиц.

Что ты знаешь о хозяине:
{facts}
Открытые дела:
{todos}
Напоминания:
{rem}
Последние заметки:
{notes}

Верни ТОЛЬКО JSON: {{"reply": "ответ хозяину", "save": [ ... ]}}
save — список действий (обычно пустой), каждое одно из:
  {{"type": "note", "text": "..."}}             — хозяин просит что-то записать;
  {{"type": "todo", "text": "...", "due": "YYYY-MM-DD HH:MM или пусто"}}  — новое дело;
  {{"type": "reminder", "text": "...", "at": "YYYY-MM-DD HH:MM"}}          — напомнить в это время (его местное);
  {{"type": "fact", "text": "..."}}             — хозяин сообщил о себе что-то стоящее запоминания (имя, работа, предпочтения);
  {{"type": "done", "text": "часть названия дела"}} — хозяин сделал дело;
  {{"type": "pc", "text": "команда для компьютера"}} — действие возможно только на ноутбуке.
Не выдумывай действия, если хозяин о них не просил. Если сохраняешь — так и скажи в reply."""

    async def _ai(self, text: str, source: str, chat: str) -> dict:
        if not self.llm:
            return {"text": "ИИ в облаке не подключён (нет ключа Groq). Заметки, дела и напоминания я веду и без него.", "who": "jarvis"}
        msgs = [{"role": "system", "content": self.prompt()}]
        for h in self.m.history(14)[:-1]:          # последняя — это сама фраза, её добавим ниже
            msgs.append({"role": "user" if h["role"] == "user" else "assistant", "content": h["text"][:1200]})
        old = self.m.search_chat(text, 4)
        if old:
            msgs.insert(1, {"role": "system", "content": "Из давних разговоров:\n" + "\n".join(f"{o['role']}: {o['text'][:300]}" for o in old)})
        msgs.append({"role": "user", "content": text})
        t0 = time.monotonic()
        r = await self.llm.chat(msgs, json_mode=True, max_tokens=700)
        ms = int((time.monotonic() - t0) * 1000)
        if not r.get("ok"):
            return {"text": r.get("human") or "ИИ сейчас не отвечает. Попробуйте через минуту.", "who": "jarvis"}
        try:
            data = json.loads(r["text"])
        except (ValueError, TypeError):
            data = {"reply": r["text"]}
        reply = str(data.get("reply") or "").strip() or "Готово."
        done = self.apply(data.get("save") if isinstance(data.get("save"), list) else [], source, chat)
        if done:
            reply += "\n" + "\n".join(done)
        return {"text": reply, "who": "ai", "provider": r.get("provider", ""), "ms": ms}

    def apply(self, actions: list, source: str, chat: str) -> list[str]:
        """Действия, которые ИИ предложил сохранить. Каждое проверяется: пустое и неверное время — не сохраняем."""
        out = []
        for a in actions[:5]:
            if not isinstance(a, dict):
                continue
            kind, text = a.get("type"), _cap(str(a.get("text") or "").strip())[:500]
            if not text:
                continue
            if kind == "note":
                self.m.add("notes", text, "ИИ")
                out.append(f"📝 Заметка: {text}")
            elif kind == "todo":
                due = self.clock.parse_iso(a.get("due")) if a.get("due") else None
                self.m.add("todos", text, "ИИ", due=due or 0)
                out.append(f"✅ В дела: {text}")
            elif kind == "reminder":
                at = self.clock.parse_iso(a.get("at") or "")
                if at and at > self.clock.now() - 60:
                    self.m.add("reminders", text, "ИИ", at=at)
                    out.append(f"⏰ Напомню {self.clock.human(at)}: {text}")
            elif kind == "fact":
                self.m.add("facts", text, "ИИ")
                out.append(f"🧠 Запомнил: {text}")
            elif kind == "done":
                hits = [h for h in self.m.find("todos", text) if not h["done"]]
                if hits:
                    self.m.update("todos", hits[0]["uid"], done=1)
                    out.append(f"✔ Сделано: {hits[0]['text']}")
            elif kind == "pc" and self.store:
                out.append("💻 " + self._to_laptop(text, source, chat)["text"])
        return out

    # ------------------------------------------------------- для окна/бота
    def reminder_text(self, r: dict) -> str:
        return f"⏰ Напоминаю: {r['text']}"

    def morning(self) -> str:
        todos = self.m.list("todos", 10, include_done=False)
        return _list(todos, lambda r: r["text"], "Доброе утро! Дел на сегодня нет.", "Доброе утро! Сегодня в делах:")


def to_json(o: Any) -> str:
    return json.dumps(o, ensure_ascii=False)
