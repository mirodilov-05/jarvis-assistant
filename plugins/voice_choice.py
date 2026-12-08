"""Сменить голос Джарвиса: «Поменяй голос на Руслана», «Смени голос», «Какие есть голоса».

Русская речь идёт через один из двух движков ([voice] tts_engine_ru):
  edge  — облачные голоса Microsoft: Дмитрий, Светлана (edge_voice_ru);
  piper — офлайн-голоса из voices/ru_RU-<имя>-medium.onnx: Руслан, Денис, Ирина (piper_voice_ru).
Выбор сохраняется в настройках и действует со следующей же фразы, без перезапуска.
"""
from __future__ import annotations

import re
from pathlib import Path

import core
from core import Ctx, skill

VOICES_DIR = Path(__file__).resolve().parent.parent / "voices"
# (как звать, кем говорю — творительный, движок, голос)
VOICES = [("дмитри", "Дмитрий", "Дмитрием", "edge", "ru-RU-DmitryNeural"),
          ("светлан", "Светлана", "Светланой", "edge", "ru-RU-SvetlanaNeural"),
          ("руслан", "Руслан", "Русланом", "piper", "ruslan"),
          ("денис", "Денис", "Денисом", "piper", "denis"),
          ("ирин", "Ирина", "Ириной", "piper", "irina")]


def available() -> list[tuple]:
    return [v for v in VOICES if v[3] == "edge" or (VOICES_DIR / f"ru_RU-{v[4]}-medium.onnx").exists()]


def current() -> tuple | None:
    engine = str(core.setting("voice", "tts_engine_ru", "piper"))
    voice = str(core.setting("voice", "edge_voice_ru" if engine == "edge" else "piper_voice_ru",
                             "ru-RU-DmitryNeural" if engine == "edge" else "dmitri"))
    return next((v for v in VOICES if v[3] == engine and v[4] == voice), None)


@skill("voice.set", title={"ru": "Сменить голос Джарвиса (Дмитрий, Светлана, Руслан, Денис, Ирина)"},
       patterns={"ru": [r"^(?:джарвис )?(?:поменяй|смени|измени|сменить|поменять|изменить|переключи)(?: свой| мне| твой| себе)? голос(?: на)?\s*(.*)$",
                        r"^(?:джарвис )?(?:говори|разговаривай) (?:голосом|как) (.+)$",
                        r"^(?:джарвис )?(?:какие (?:у тебя )?(?:есть )?голоса|какой (?:у тебя )?голос)(.*)$"]},
       examples={"ru": ["Поменяй голос на Руслана", "Смени голос", "Какие есть голоса"]}, priority=6)
def set_voice(ctx: Ctx) -> str:
    have, now = available(), current()
    names = ", ".join(v[1] for v in have)
    if re.match(r"^(?:джарвис )?какие|^(?:джарвис )?какой", ctx.norm):
        who = f"Сейчас говорю голосом {now[2]}. " if now else ""
        return f"{who}Есть: {names}. Скажите, например, «поменяй голос на Руслана»."
    want = (ctx.group(1) or "").strip()
    named = sorted((want.find(v[0]), i) for i, v in enumerate(have) if v[0] in want)
    pick = have[named[0][1]] if named else None              # «на Руслан Дмитрий» — первый названный
    if want and not pick:
        return f"Такого голоса нет. Есть: {names}."
    if not pick:                                          # «смени голос» — следующий по кругу
        pick = have[(have.index(now) + 1) % len(have)] if now in have else have[0]
    if pick == now:
        return f"Я и так говорю голосом {pick[2]}, сэр."
    core.save_setting("voice", "tts_engine_ru", pick[3])
    core.save_setting("voice", "edge_voice_ru" if pick[3] == "edge" else "piper_voice_ru", pick[4])
    tail = " Этот голос облачный: без интернета буду говорить офлайн-голосом." if pick[3] == "edge" else ""
    return f"Готово, теперь говорю голосом {pick[2]}.{tail}"


core._LONG_OK.add("voice.set")       # «измени свой голос на Руслан Дмитрий» — длинная, но та же команда
