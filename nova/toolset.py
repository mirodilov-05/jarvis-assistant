"""Nova's actions. Each one is checked against the real state of Windows after it runs.

Signatures: run(x, **args) -> state, verify(x, state, **args) -> Outcome. `x` is the execution context:
x.ports (Windows), x.session (dialog state), x.late(outcome) (a background check reporting its final verdict).
"""
from __future__ import annotations

from nova.ports import BROWSERS, PROTECTED
from nova.tools import Outcome, Risk, Verdict, tool

QUICK = 4.0        # seconds the reply waits for a window
LATE = 20.0        # a slow program gets this long in the background
CLOSE_WAIT = 6.0
POLL = 0.25


# ---- app.open -------------------------------------------------------------------------------------------------------

def _seen(x, t, before: set[int]) -> int:
    """The window that proves the target is open, or 0."""
    p = x.ports
    if t.kind in ("app", "settings"):
        return p.window_of(t.words)
    new = [h for h in p.windows() - before]
    if t.kind == "site":
        hit = next((h for h in new if p.exe_of(h) in BROWSERS), 0)
        return hit or (-1 if p.foreground_exe() in BROWSERS else 0)        # a new tab in a browser already in front
    hit = next((h for h in new if p.exe_of(h) == "explorer.exe"), 0)       # folder
    return hit or (-1 if p.foreground_exe() == "explorer.exe" else 0)


def _open_ok(x, t, hwnd: int) -> Outcome:
    if hwnd > 0:
        x.ports.front(hwnd)
        if t.kind == "app":
            x.session.remember_app(t.label, t.words, x.ports.exe_of(hwnd))
    what = {"site": f"Открыл {t.label} в браузере.", "folder": f"Открыл папку «{t.label}».",
            "settings": "Открыл параметры Windows."}.get(t.kind, f"Открыл {t.label}.")
    return Outcome(Verdict.VERIFIED, what, evidence={"hwnd": hwnd, "kind": t.kind})


def _open_describe(name: str) -> str:
    return f"открыл бы «{name}» и проверил, что появилось его окно"


def _open_run(x, name: str):
    t = x.ports.find_target(name)
    if t is None:
        raise LookupError(f"«{name}» не найден в списке программ")
    before = x.ports.windows()
    t0 = x.ports.clock()
    x.ports.launch(t)
    return {"target": t, "before": before, "t0": t0}


def _open_verify(x, st, name: str) -> Outcome:
    t, before, t0 = st["target"], st["before"], st["t0"]
    p = x.ports
    while True:
        hwnd = _seen(x, t, before)
        if hwnd:
            return _open_ok(x, t, hwnd)
        if p.clock() - t0 >= QUICK:
            break
        p.sleep(POLL)

    def finish():
        while p.clock() - t0 < LATE:
            p.sleep(0.5)
            hwnd = _seen(x, t, before)
            if hwnd:
                x.late(_open_ok(x, t, hwnd))
                return
        x.late(Outcome(Verdict.FAILED, f"Не вижу окна «{t.label}»: возможно, программа открылась в трее или не запустилась.",
                       "window_not_found", {"waited": LATE}))
    x.background(finish)
    return Outcome(Verdict.PENDING, f"Запускаю {t.label}, окно ещё загружается — проверю.", "window_slow")


tool("app.open", title="Открыть программу, сайт или папку", risk=Risk.CHANGE, params={"name": str},
     verify=_open_verify, describe=_open_describe)(_open_run)


# ---- app.close ------------------------------------------------------------------------------------------------------

def _close_run(x, exe: str, label: str):
    if exe in PROTECTED:
        return {"refused": True}
    p = x.ports
    words = [label, exe.rsplit(".", 1)[0]] if exe else [label]
    hwnds = p.windows_for(exe, words) if exe else []
    running = bool(exe) and exe in p.processes()
    if hwnds:
        p.close_windows(hwnds)              # как кнопка ×: окно Store-приложения закрывается только так
    elif running:
        p.close(exe)                        # окна нет (программа в трее): обычное закрытие процесса, без /F
    return {"was": running or bool(hwnds), "hwnds": hwnds, "t0": p.clock()}


def _close_verify(x, st, exe: str, label: str) -> Outcome:
    if st.get("refused"):
        return Outcome(Verdict.FAILED, f"Не закрываю {label}: это часть Windows или сам Джарвис.", "protected")
    if not st["was"]:
        return Outcome(Verdict.VERIFIED, f"{label} и так не запущен.", evidence={"running": False})
    p = x.ports
    while True:
        left = [h for h in st["hwnds"] if p.window_alive(h)]
        if not st["hwnds"] and p.visible_window_of_exe(exe):
            left = [p.visible_window_of_exe(exe)]
        gone = exe not in p.processes()
        waited = p.clock() - st["t0"]
        if not left and gone:
            return Outcome(Verdict.VERIFIED, f"Закрыл {label}.", evidence={"running": False, "windows": 0})
        if not left and waited >= 1.5:
            return Outcome(Verdict.VERIFIED, f"Закрыл {label}; программа осталась работать в фоне.",
                           evidence={"running": True, "windows": 0})
        if waited >= CLOSE_WAIT:
            if left:
                return Outcome(Verdict.FAILED, f"{label} не закрылся: наверное, спрашивает о сохранении — ответьте в его окне.",
                               "still_open", {"exe": exe, "windows": len(left)})
            return Outcome(Verdict.FAILED, f"{label} не закрылся: процесс не завершился.", "still_running", {"exe": exe})
        p.sleep(POLL)


tool("app.close", title="Закрыть программу", risk=Risk.CHANGE, params={"exe": str, "label": str},
     verify=_close_verify, describe=lambda exe, label: f"закрыл бы {label} ({exe or 'не запущен'}) обычным закрытием, "
                                                     "чтобы программа могла спросить о сохранении")(_close_run)


# ---- sound ----------------------------------------------------------------------------------------------------------

def _vol_reply(level: int, before: int) -> str:
    if level == before and level == 100:
        return "Громкость уже на максимуме."
    if level == before and level == 0:
        return "Громкость уже на нуле."
    return f"Громкость {level}%."


def _vol_check(x, st, want: int) -> Outcome:
    if st.get("unchecked"):
        return Outcome(Verdict.UNCHECKED, "Нажал клавишу громкости, но прочитать громкость не могу — проверьте на слух.",
                       "no_audio_api")
    now = x.ports.volume()
    if now is None:
        return Outcome(Verdict.UNCHECKED, "Громкость поменял, но прочитать её не могу.", "no_audio_api")
    if abs(now[0] - want) <= 2:
        return Outcome(Verdict.VERIFIED, _vol_reply(now[0], st["before"]), evidence={"volume": now[0], "mute": now[1]})
    return Outcome(Verdict.FAILED, f"Громкость не изменилась: было {st['before']}%, сейчас {now[0]}%.",
                   "volume_not_changed", {"want": want, "now": now[0]})


def _set(x, level: int, key: str):
    cur = x.ports.volume()
    if cur is None:
        if key:
            x.ports.press(key, 5)
        return {"unchecked": True, "want": level}
    want = max(0, min(100, level))
    x.ports.set_volume(want)
    if want > 0 and cur[1]:
        x.ports.set_mute(False)           # «громче» на выключенном звуке: звук включается, как на любом пульте
    return {"before": cur[0], "want": want}


def _step_run(x, delta: int):
    cur = x.ports.volume()
    st = _set(x, (cur[0] if cur else 0) + delta, "volume up" if delta > 0 else "volume down")
    x.session.remember_step("audio.step", {"delta": delta})
    return st


tool("audio.step", title="Громче / тише", risk=Risk.CHANGE, params={"delta": int},
     verify=lambda x, st, delta: _vol_check(x, st, st.get("want", 0)),
     describe=lambda delta: f"сделал бы {'громче' if delta > 0 else 'тише'} на {abs(delta)}% и проверил громкость")(_step_run)

tool("audio.set", title="Громкость на N процентов", risk=Risk.CHANGE, params={"level": int},
     verify=lambda x, st, level: _vol_check(x, st, st.get("want", level)),
     describe=lambda level: f"поставил бы громкость {level}% и проверил")(lambda x, level: _set(x, level, ""))


def _mute_run(x, on: bool):
    if x.ports.volume() is None:
        x.ports.press("volume mute")
        return {"unchecked": True}
    x.ports.set_mute(on)
    return {}


def _mute_verify(x, st, on: bool) -> Outcome:
    if st.get("unchecked"):
        return Outcome(Verdict.UNCHECKED, "Нажал клавишу звука, но проверить его не могу.", "no_audio_api")
    now = x.ports.volume()
    if now and now[1] == on:
        return Outcome(Verdict.VERIFIED, "Звук выключен." if on else f"Звук включён, громкость {now[0]}%.",
                       evidence={"mute": now[1]})
    return Outcome(Verdict.FAILED, "Не получилось " + ("выключить" if on else "включить") + " звук.", "mute_not_changed")


tool("audio.mute", title="Выключить / включить звук", risk=Risk.CHANGE, params={"on": bool},
     verify=_mute_verify, describe=lambda on: ("выключил" if on else "включил") + " бы звук и проверил")(_mute_run)


# ---- timers and reminders -------------------------------------------------------------------------------------------

def human_secs(secs: int) -> str:
    def pl(n, one, few, many):
        n10, n100 = n % 10, n % 100
        return one if n10 == 1 and n100 != 11 else few if 2 <= n10 <= 4 and not 12 <= n100 <= 14 else many
    h, rest = divmod(secs, 3600)
    m, s = divmod(rest, 60)
    parts = [f"{h} {pl(h, 'час', 'часа', 'часов')}" if h else "", f"{m} {pl(m, 'минуту', 'минуты', 'минут')}" if m else "",
             f"{s} {pl(s, 'секунду', 'секунды', 'секунд')}" if s else ""]
    return " ".join(p for p in parts if p)


def _rem_run(x, secs: int, text: str):
    import datetime as dt
    at = (x.ports.now() + dt.timedelta(seconds=secs)).isoformat(timespec="seconds")
    x.ports.add_reminder(at, text, "reminder" if text else "timer")
    return {"at": at}


def _rem_verify(x, st, secs: int, text: str) -> Outcome:
    kind = "reminder" if text else "timer"
    saved = [r for r in x.ports.reminders() if r.get("at") == st["at"] and r.get("kind") == kind and r.get("text", "") == text]
    if not saved:
        return Outcome(Verdict.FAILED, "Не смог сохранить " + ("напоминание" if text else "таймер") + ": запись не появилась.",
                       "not_saved", {"at": st["at"]})
    when = st["at"][11:16]
    if text:
        return Outcome(Verdict.VERIFIED, f"Напомню через {human_secs(secs)}, в {when}: {text}.", evidence={"at": st["at"]})
    return Outcome(Verdict.VERIFIED, f"Таймер на {human_secs(secs)} запущен, сработает в {when}.", evidence={"at": st["at"]})


tool("timer.set", title="Таймер или напоминание через время", risk=Risk.CHANGE, params={"secs": int, "text": str},
     verify=_rem_verify,
     describe=lambda secs, text: (f"напомнил бы через {human_secs(secs)}: {text}" if text else f"поставил бы таймер на {human_secs(secs)}")
     + " и проверил запись")(_rem_run)
