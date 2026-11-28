"""Two claps: Jarvis listens (or runs your command). Off until you say «включи хлопки».

The detector looks only at the loudness peak of each 80 ms frame of the microphone that is already open: a clap is a
sharp peak out of quiet that is gone in the next frame; two of them 0.2–0.9 s apart are a double clap. Speech and music
rise and stay loud, so they are not taken for claps. Nothing is detected while Jarvis himself is talking.
"""
from __future__ import annotations

import threading
import time

import numpy as np

import core
from core import Ctx, skill

STATE = {"prev_mean": 0.0, "candidate": 0.0, "first": 0.0, "fired": 0.0}
SENS = {"низк": 22000, "средн": 14000, "высок": 9000}


def threshold() -> float:
    return float(core.setting("clap", "threshold", 14000))


def frame(indata) -> None:
    """Called for every 80 ms frame in the microphone thread. Cheap: one max and one mean."""
    if not core.setting("clap", "enabled", False):
        return
    x = np.abs(indata)
    peak, mean = float(x.max()), float(x.mean())
    now = time.monotonic()
    prev, STATE["prev_mean"] = STATE["prev_mean"], mean
    cand = STATE["candidate"]
    if cand:                                    # the frame after a peak: a clap is already fading
        STATE["candidate"] = 0.0
        if mean < max(400.0, STATE.get("cand_mean", 0) * 0.6):
            on_clap(cand)
        return
    if peak > threshold() and prev < 700 and peak > 8 * max(prev, 60):
        STATE["candidate"], STATE["cand_mean"] = now, mean


def on_clap(t: float) -> None:
    if core.speaking() or t - STATE["fired"] < 1.5:
        return
    gap = t - STATE["first"]
    if 0.2 <= gap <= 0.9:
        STATE["first"], STATE["fired"] = 0.0, t
        threading.Thread(target=fire, daemon=True, name="clap").start()
    else:
        STATE["first"] = t


def fire() -> None:
    action = core.setting("clap", "action", "") or ""
    core.log.info("Double clap -> %s", action or "listen")
    if action:
        reply = core.process(action, "ru", "хлопок")
        if reply:
            core.speak(reply, "ru")
    else:
        core.wake_listening()


core.FRAME_HOOKS.append(frame)


@skill("clap.toggle", title={"ru": "Хлопки: включить или выключить"},
       patterns={"ru": [r"^(?:джарвис )?(?P<on>включи|выключи|отключи) (?:реакцию на |режим )?хлоп\w*$"]},
       examples={"ru": ["Включи хлопки", "Выключи хлопки"]}, priority=4)
def clap_toggle(ctx: Ctx) -> str:
    on = ctx.match.group("on") == "включи"
    core.save_setting("clap", "enabled", on)
    if not on:
        return "Хлопки выключены."
    action = core.setting("clap", "action", "")
    what = f"выполню «{action}»" if action else "начну слушать команду"
    return f"Хлопки включены: хлопните два раза, и я {what}. Чувствительность меняется: «чувствительность хлопков высокая»."


@skill("clap.action", title={"ru": "Что делать по хлопку"},
       patterns={"ru": [r"^(?:джарвис )?(?:по (?:двойному )?хлопку|когда я хлопаю|на хлопок) (?:делай |выполняй |включай |запускай )?(?P<a>.+)$"]},
       examples={"ru": ["По хлопку включай режим игры"]}, priority=4)
def clap_action(ctx: Ctx) -> str:
    a = ctx.match.group("a").strip()
    if a in ("слушай", "слушать", "слушай меня", "ничего", "по умолчанию"):
        a = ""
    elif not a.startswith(("включи", "открой", "запусти", "режим", "выключи", "поставь")):
        a = "включи " + a
    core.save_setting("clap", "action", a)
    core.save_setting("clap", "enabled", True)
    return f"Хорошо: по двойному хлопку {('выполню «' + a + '»') if a else 'слушаю команду'}."


@skill("clap.sens", title={"ru": "Чувствительность хлопков"},
       patterns={"ru": [r"^(?:джарвис )?чувствительность хлопк\w* (?P<s>низк\w*|средн\w*|высок\w*)$"]},
       examples={"ru": ["Чувствительность хлопков высокая"]}, priority=4)
def clap_sens(ctx: Ctx) -> str:
    s = ctx.match.group("s")
    val = next(v for k, v in SENS.items() if s.startswith(k))
    core.save_setting("clap", "threshold", val)
    return f"Чувствительность хлопков: {s}."


core._LONG_OK.update({"clap.action"})
