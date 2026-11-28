"""Recording what you do (clicks, scrolls and keys) and playing it back by voice.

«Запиши мои действия как вход в игру» — then click and type; F9 (or «стоп запись действий») ends it.
«Повтори вход в игру» / «повтори вход в игру 3 раза» — plays it back with the same pauses; Esc stops it at once.
Programs you start (from the Start menu, the desktop, the taskbar) and commands you give Jarvis while recording
(«открой ютуб», «громкость 30») are recorded too, and run again on playback.
Records live only on this computer (data/actions, never in git). Do not type passwords while recording:
the keys are stored as they are.
"""
from __future__ import annotations

import re
import threading
import time

import core
from core import Ctx, skill

FOLDER = core.DATA / "actions"
MAX_EVENTS, MAX_SECONDS, MAX_GAP = 5000, 600, 3.0
REC: dict = {"on": False, "name": "", "events": [], "t0": 0.0, "listeners": [], "playing": False, "stop_play": False}
STOP_KEY = "f9"


def _file(name: str):
    safe = re.sub(r'[\\/:*?"<>|]', "", name).strip()[:50] or "запись"
    return FOLDER / f"{safe}.json"


def saved() -> list[str]:
    return sorted(p.stem for p in FOLDER.glob("*.json")) if FOLDER.exists() else []


def _key_name(k) -> str:
    """pynput key → a string we can press again: 'a', 'Key.enter'."""
    try:
        if getattr(k, "char", None) is not None:
            return k.char
    except Exception:  # noqa: BLE001
        pass
    return str(k)


def start(name: str) -> None:
    from pynput import keyboard, mouse
    REC.update(on=True, name=name, events=[], t0=time.monotonic())

    def add(ev: list) -> None:
        if not REC["on"]:
            return
        t = time.monotonic() - REC["t0"]
        if t > MAX_SECONDS or len(REC["events"]) >= MAX_EVENTS:
            threading.Thread(target=finish, daemon=True).start()
            return
        REC["events"].append([round(t, 3), *ev])

    def on_click(x, y, button, pressed):
        add(["click", int(x), int(y), button.name, bool(pressed)])

    def on_scroll(x, y, dx, dy):
        add(["scroll", int(x), int(y), int(dx), int(dy)])

    def on_press(k):
        if _key_name(k) == f"Key.{STOP_KEY}":
            threading.Thread(target=finish, daemon=True).start()
            return
        add(["key", _key_name(k), True])

    def on_release(k):
        if _key_name(k) != f"Key.{STOP_KEY}":
            add(["key", _key_name(k), False])

    REC["add"] = add
    threading.Thread(target=_watch_programs, daemon=True, name="rec-programs").start()
    ml = mouse.Listener(on_click=on_click, on_scroll=on_scroll)
    kl = keyboard.Listener(on_press=on_press, on_release=on_release)
    ml.start()
    kl.start()
    REC["listeners"] = [ml, kl]


def _user_started(proc) -> bool:
    """Started by you (its parent is Windows' shell), not by another program in the background."""
    try:
        parent = proc.parent()
        return bool(parent and parent.name().lower() == "explorer.exe")
    except Exception:  # noqa: BLE001
        return False


def _watch_programs() -> None:
    import psutil
    seen = set(psutil.pids())
    while REC["on"]:
        time.sleep(1.0)
        now = set(psutil.pids())
        for pid in now - seen:
            try:
                proc = psutil.Process(pid)
                if _user_started(proc):
                    REC["add"](["run", proc.exe()])
            except Exception:  # noqa: BLE001
                continue
        seen = now


def _intercept(text: str, lang: str, source: str):
    """A command given to Jarvis while recording becomes a step (the stop phrase is not one)."""
    if REC["on"] and "add" in REC and not re.search(r"запис\w* действий|^стоп$", core.normalize(text, "ru")):
        REC["add"](["command", text])
    return None


core.INTERCEPTS.append(_intercept)


def finish() -> str:
    if not REC["on"]:
        return ""
    REC["on"] = False
    for lst in REC["listeners"]:
        try:
            lst.stop()
        except Exception:  # noqa: BLE001
            pass
    REC["listeners"] = []
    events = REC["events"]
    # the last click is usually the one on Jarvis / the mic to say «стоп»: drop a trailing lone press
    while events and events[-1][1] == "click" and len(events) >= 1 and events[-1][-1]:
        events.pop()
    if not events:
        msg = "Запись пустая: я не заметил ни кликов, ни клавиш."
    else:
        FOLDER.mkdir(parents=True, exist_ok=True)
        core.save_json(_file(REC["name"]), {"name": REC["name"], "events": events, "made": time.strftime("%Y-%m-%d %H:%M")})
        msg = f"Записал «{REC['name']}»: {len(events)} действий за {events[-1][0]:.0f} с. Скажите «повтори {REC['name']}»."
    core.speak(msg, "ru")
    return msg


def _parse_key(name: str):
    from pynput.keyboard import Key, KeyCode
    if name.startswith("Key."):
        return getattr(Key, name[4:], None)
    if name.startswith("<") and name.endswith(">"):       # a virtual key code like <96>
        return KeyCode.from_vk(int(name[1:-1]))
    return name


def play(name: str, times: int = 1) -> None:
    from pynput import keyboard, mouse
    data = core.load_json(_file(name), {})
    events = data.get("events", [])
    m, k = mouse.Controller(), keyboard.Controller()
    REC.update(playing=True, stop_play=False)

    def esc(key):
        if key == keyboard.Key.esc:
            REC["stop_play"] = True
            return False

    guard = keyboard.Listener(on_press=esc)
    guard.start()
    held_keys, held_buttons = set(), set()
    try:
        for _ in range(times):
            last = 0.0
            for ev in events:
                if REC["stop_play"]:
                    return
                time.sleep(min(MAX_GAP, max(0.0, ev[0] - last)))
                last = ev[0]
                kind = ev[1]
                if kind == "click":
                    _, _, x, y, btn, pressed = ev
                    b = getattr(mouse.Button, btn, mouse.Button.left)
                    m.position = (x, y)
                    (m.press if pressed else m.release)(b)
                    (held_buttons.add if pressed else held_buttons.discard)(b)
                elif kind == "scroll":
                    _, _, x, y, dx, dy = ev
                    m.position = (x, y)
                    m.scroll(dx, dy)
                elif kind == "run":
                    import os
                    try:
                        os.startfile(ev[2])
                    except OSError:
                        core.log.warning("recorded program is gone: %s", ev[2])
                elif kind == "command":
                    reply = core.process(ev[2], "ru", "запись")
                    if reply:
                        core.speak(reply, "ru")
                elif kind == "key":
                    key = _parse_key(ev[2])
                    if key is None:
                        continue
                    (k.press if ev[3] else k.release)(key)
                    (held_keys.add if ev[3] else held_keys.discard)(key)
            time.sleep(0.4)
    finally:
        for key in held_keys:                    # never leave Shift or a mouse button pressed
            k.release(key)
        for b in held_buttons:
            m.release(b)
        guard.stop()
        REC["playing"] = False


@skill("rec.start", title={"ru": "Записать мои действия (клики и клавиши)"},
       patterns={"ru": [r"^(?:джарвис )?(?:запиши|записывай|начни запись|запомни) (?:мои |все )?(?:действия|клики|движения)(?: как| под названием)?(?: (?P<n>.+))?$",
                        r"^(?:джарвис )?начни записывать (?:мои )?действия(?: как (?P<n2>.+))?$"]},
       examples={"ru": ["Запиши мои действия как вход в игру"]}, priority=4)
def rec_start(ctx: Ctx) -> str:
    if REC["on"]:
        return "Уже записываю. Нажмите F9, чтобы закончить."
    name = (ctx.match.groupdict().get("n") or ctx.match.groupdict().get("n2") or "").strip() or f"запись {len(saved()) + 1}"
    start(name)
    return f"Записываю «{name}». Кликайте и печатайте, пароли не вводите. Закончить — F9."


@skill("rec.stop", title={"ru": "Закончить запись действий"},
       patterns={"ru": [r"^(?:джарвис )?(?:стоп|останови|закончи|заверши|хватит)(?: запис\w*)? действий$",
                        r"^(?:джарвис )?(?:стоп|останови|закончи) запись действий$"]},
       examples={"ru": ["Стоп запись действий"]}, priority=3)
def rec_stop(ctx: Ctx):
    if not REC["on"]:
        return "Сейчас ничего не записываю."
    return finish() and ""                         # finish() already says the result


NUMS = {"два": 2, "дважды": 2, "три": 3, "трижды": 3, "четыре": 4, "пять": 5, "десять": 10}


@skill("rec.play", title={"ru": "Повторить записанные действия"},
       patterns={"ru": [r"^(?:джарвис )?(?:повтори|воспроизведи|проиграй|выполни) (?:запись |действия |записанные действия )?(?P<n>.+?)"
                        r"(?: (?P<x>\d+|два|три|четыре|пять|десять) раз\w*| (?P<y>дважды|трижды))?$"]},
       examples={"ru": ["Повтори вход в игру", "Повтори вход в игру 3 раза"]}, priority=4)
def rec_play(ctx: Ctx):
    name = ctx.match.group("n").strip()
    have = {s.lower().replace("ё", "е"): s for s in saved()}
    real = have.get(name.lower().replace("ё", "е"))
    if not real:
        return None                                # not a recording: «повтори» may mean something else
    if REC["playing"]:
        return "Уже повторяю. Esc — остановить."
    w = ctx.match.group("x") or ctx.match.group("y") or "1"
    times = min(20, int(w) if w.isdigit() else NUMS.get(w, 1))
    threading.Thread(target=play, args=(real, times), daemon=True, name="rec-play").start()
    return f"Повторяю «{real}»{f' {times} раза' if times > 1 else ''}. Esc — остановить."


@skill("rec.list", title={"ru": "Какие действия записаны"},
       patterns={"ru": [r"^(?:джарвис )?(?:какие|покажи|список) (?:есть )?(?:записи действий|записанные действия|мои записи действий)$"]},
       examples={"ru": ["Какие записи действий"]}, priority=4)
def rec_list(ctx: Ctx) -> str:
    names = saved()
    return ("Записи действий: " + ", ".join(f"«{n}»" for n in names) + ".") if names else \
        "Записей пока нет. Скажите «запиши мои действия как …»."


@skill("rec.delete", title={"ru": "Удалить запись действий"},
       patterns={"ru": [r"^(?:джарвис )?удали запись (?:действий )?(?P<n>.+)$"]},
       examples={"ru": ["Удали запись вход в игру"]}, priority=4)
def rec_delete(ctx: Ctx):
    name = ctx.match.group("n").strip()
    real = next((s for s in saved() if s.lower().replace("ё", "е") == name.lower().replace("ё", "е")), None)
    if not real:
        return f"Нет записи «{name}»."
    _file(real).unlink(missing_ok=True)
    return f"Запись «{real}» удалена."


core._LONG_OK.update({"rec.start", "rec.play", "rec.delete"})
