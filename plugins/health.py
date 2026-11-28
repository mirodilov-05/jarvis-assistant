"""«Проверь ошибки»: what went wrong in the last 24 hours, grouped, with what to do about each.

Reads data/assistant.log (only on this computer). Repeated lines are counted once; known problems get plain advice.
"""
from __future__ import annotations

import datetime as dt
import re
from collections import Counter

import core
from core import Ctx, skill

LOG = core.DATA / "assistant.log"
ADVICE = [
    (re.compile(r"Telegram bot (?:stopped|can't start).*(?:токен не принят|Unauthorized)", re.I),
     "Telegram-бот: токен не принят. Возьмите новый у @BotFather и вставьте в Настройки → Мессенджеры."),
    (re.compile(r"Telegram account session is no longer authorised", re.I),
     "Telegram-аккаунт: вход устарел. Войдите заново в Настройки → Мессенджеры → Telegram."),
    (re.compile(r"Calendar could not be read|Calendar fetch failed", re.I),
     "Календарь: ссылка ведёт не на календарь. Вставьте «Секретный адрес в формате iCal» в Настройки → Календарь."),
    (re.compile(r"has no attribute '_client'", re.I),
     "Старая ошибка «Избранного» Telegram: уже исправлена, после перезапуска Джарвиса больше не появляется."),
    (re.compile(r"edge-tts attempt \w+ failed", re.I),
     "Голос Microsoft не ответил вовремя (интернет). Короткие фразы теперь берутся из кэша; без интернета говорит Piper."),
    (re.compile(r"No voice for (?:ja|en)", re.I),
     "Английский или японский голос не прозвучал: голосам Microsoft нужен интернет."),
    (re.compile(r"read timed out|ConnectionError|NameResolution|Max retries", re.I),
     "Сеть: внешний сервис не ответил вовремя. Если повторяется часто, проверьте интернет."),
    (re.compile(r"_ProactorBasePipeTransport|connection_lost", re.I),
     "Окно закрылось посреди обмена данными. Это не ошибка Джарвиса, ничего делать не нужно."),
]


def scan(hours: int = 24, path=None) -> list[dict]:
    """[{kind, count, last, advice}] for the WARNING and ERROR lines of the last hours, most frequent first."""
    p = path or LOG
    since = dt.datetime.now() - dt.timedelta(hours=hours)
    counts: Counter = Counter()
    last: dict = {}
    try:
        with open(p, encoding="utf-8", errors="replace") as f:
            for line in f:
                m = re.match(r"(\d{4}-\d\d-\d\d \d\d:\d\d:\d\d),\d+ (WARNING|ERROR) (.+)", line)
                if not m:
                    continue
                try:
                    when = dt.datetime.strptime(m.group(1), "%Y-%m-%d %H:%M:%S")
                except ValueError:
                    continue
                if when < since:
                    continue
                kind = re.sub(r"\d+", "N", m.group(3))[:110]
                kind = re.sub(r"<!DOCTYPE.*", "<страница>", kind)
                counts[(m.group(2), kind)] += 1
                last[(m.group(2), kind)] = m.group(1)[11:16]
    except OSError:
        return []
    out = []
    for (level, kind), n in counts.most_common():
        advice = next((a for rx, a in ADVICE if rx.search(kind)), "")
        out.append({"level": level, "kind": kind, "count": n, "last": last[(level, kind)], "advice": advice})
    return out


def report(rows: list[dict]) -> str:
    if not rows:
        return "За сутки ошибок нет. Всё работает."
    errors = sum(r["count"] for r in rows if r["level"] == "ERROR")
    warns = sum(r["count"] for r in rows if r["level"] == "WARNING")
    tips = []
    for r in rows:
        if r["advice"] and r["advice"] not in tips:
            tips.append(r["advice"])
    head = f"За сутки: ошибок {errors}, предупреждений {warns}."
    return head + (" Что сделать: " + " ".join(tips[:4]) if tips else " Известных причин нет, подробности в журнале.")


@skill(
    "health.check",
    title={"ru": "Проверить ошибки за сутки и сказать, что исправить"},
    patterns={"ru": [r"^(?:джарвис )?(?:проверь|найди|покажи|есть ли)(?: у тебя| у себя)? ошибк\w*$",
                     r"^(?:джарвис )?(?:тест|проверка) (?:на )?ошибк\w*$", r"^(?:джарвис )?почему (?:ты )?(?:тормозишь|лагаешь|глючишь)$"]},
    examples={"ru": ["Проверь ошибки"]},
    priority=6,
)
def check(ctx: Ctx) -> str:
    return report(scan())
