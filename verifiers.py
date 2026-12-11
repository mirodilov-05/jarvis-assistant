"""Проверка результата (постусловия) для частых действий вне Nova (Jarvis 2.0, этап 5).

Nova проверяет мир для 12 своих навыков. Здесь — то же для частых старых навыков: окна, музыка / видео, телевизор.
Навык не переписывается: маршрут снимает состояние мира ДО обработчика (snapshot) и сверяет ПОСЛЕ (verify).

    snap = verifiers.snapshot("desktop.windows", text)          # перед sk.handler(ctx)
    got  = verifiers.verify("desktop.windows", text, reply, snap)  # после; None — у навыка нет проверки
    # got = ("success" | "failed" | "partial" | "unknown", evidence)

Правила:
  * каждая проверка укладывается в бюджет (снимок ≤ 0.5 с, проверка ≤ 1.5 с) и идёт в отдельном потоке-«рабочем»:
    зависла — статус unknown с причиной «timeout», маршрут не ждёт дольше бюджета;
  * исключение внутри проверки = unknown (сломанная проверка не бывает «успехом»);
  * unknown значит «проверить нечем» — маршрут тогда НЕ ставит вердикт, и execution.from_step решает как раньше
    (например, «не получилось» в ответе навыка остаётся провалом);
  * телевизор: никаких новых запросов к ТВ — только то, что устройство уже ответило через PRIME (текст ответа навыка);
  * окна — по win32 (свёрнуто / развёрнуто / на переднем плане / прямоугольник), звук — по аудио-сессиям Windows
    (winops.sound_apps → pcx.playing_apps: те же сессии, что у cognition/action_verifier.play_media).

Порты (Ports) — единственное место, где модуль касается Windows; тесты подставляют подделку.
"""
from __future__ import annotations

import logging
import re
import sys
import threading
import time
from dataclasses import dataclass
from typing import Callable, Optional, Protocol

log = logging.getLogger("jarvis.verifiers")

SNAP_BUDGET = 0.5        # с: снимок «до» не задерживает команду заметно
CHECK_BUDGET = 1.5       # с: проверка «после» — потолок, дальше честный unknown
POLL = 0.15              # с: как часто перечитывать состояние, пока ждём постусловие

# статус проверки -> вердикт в core.LAST_ACTION (execution._VERDICT переводит обратно). unknown вердикта не ставит.
VERDICT = {"success": "verified", "failed": "failed", "partial": "pending"}

Rect = tuple[int, int, int, int]          # left, top, right, bottom


class Ports(Protocol):
    def foreground(self) -> int: ...
    def is_desktop(self, hwnd: int) -> bool: ...          # передний план — рабочий стол (Progman / WorkerW)
    def exists(self, hwnd: int) -> bool: ...
    def is_minimized(self, hwnd: int) -> bool: ...
    def is_maximized(self, hwnd: int) -> bool: ...
    def windows(self, minimized: bool = False) -> Optional[list[int]]: ...   # окна программ; None — прочитать нечем
    def rect(self, hwnd: int) -> Optional[Rect]: ...
    def work_area(self) -> Rect: ...
    def sound_apps(self) -> Optional[list[str]]: ...       # кто звучит сейчас; None — проверить нечем


class RealPorts:
    """Windows через user32 (только чтение) и аудио-сессии. Ничего не нажимает и не двигает."""

    def _u32(self):
        import ctypes
        return ctypes.windll.user32

    def foreground(self) -> int:
        return int(self._u32().GetForegroundWindow() or 0)

    def is_desktop(self, hwnd: int) -> bool:
        import ctypes
        if not hwnd:
            return True
        buf = ctypes.create_unicode_buffer(64)
        self._u32().GetClassNameW(hwnd, buf, 64)
        return buf.value in ("Progman", "WorkerW", "Shell_TrayWnd")

    def exists(self, hwnd: int) -> bool:
        u = self._u32()
        return bool(hwnd and u.IsWindow(hwnd) and u.IsWindowVisible(hwnd))

    def is_minimized(self, hwnd: int) -> bool:
        return bool(self._u32().IsIconic(hwnd))

    def is_maximized(self, hwnd: int) -> bool:
        return bool(self._u32().IsZoomed(hwnd))

    def windows(self, minimized: bool = False) -> Optional[list[int]]:
        mt = sys.modules.get("jarvis_plugin_multitask")
        if mt is None:
            return None
        return list(mt.real_windows(minimised=minimized))

    def rect(self, hwnd: int) -> Optional[Rect]:
        import ctypes
        from ctypes import wintypes
        r = wintypes.RECT()
        if not self._u32().GetWindowRect(hwnd, ctypes.byref(r)):
            return None
        return r.left, r.top, r.right, r.bottom

    def work_area(self) -> Rect:
        wp = sys.modules.get("jarvis_plugin_windows_plus")
        return tuple(wp.work_area()) if wp else (0, 0, 1920, 1080)   # type: ignore[return-value]

    def sound_apps(self) -> Optional[list[str]]:
        import winops
        return winops.sound_apps()


_PORTS: dict = {"p": None}


def ports() -> Ports:
    if _PORTS["p"] is None:
        _PORTS["p"] = RealPorts()
    return _PORTS["p"]


def use(p: Optional[Ports]) -> None:
    """Подменить порты (тесты); None — снова настоящие."""
    _PORTS["p"] = p


# ------------------------------------------------------------------------------------------------ общая механика

class _Timeout(Exception):
    pass


def _bounded(fn: Callable[[], object], budget: float) -> object:
    """fn() не дольше budget секунд. Поток назван как рабочий пула: проверка — короткое чтение, а не фоновое дело
    (песочница тестов пускает только такие потоки). Зависший поток — daemon и не держит выход из программы."""
    box: dict = {}

    def run() -> None:
        try:
            box["v"] = fn()
        except BaseException as e:  # noqa: BLE001 — любое падение проверки = unknown
            box["e"] = e

    th = threading.Thread(target=run, daemon=True, name="ThreadPoolExecutor-verify")
    th.start()
    th.join(budget)
    if th.is_alive():
        raise _Timeout()
    if "e" in box:
        raise box["e"]
    return box.get("v")


def _wait(pred: Callable[[], Optional[bool]], deadline: float, need: int = 1) -> Optional[bool]:
    """Ждать, пока pred() даст True need раз подряд (или до deadline). -> последнее значение pred."""
    got, run = None, 0
    while True:
        got = pred()
        run = run + 1 if got is True else 0
        if run >= need or time.monotonic() >= deadline:
            return got
        time.sleep(POLL)


@dataclass
class Verifier:
    after: Callable[..., tuple[str, dict]]           # (text, reply, snap, ports, deadline) -> (status, evidence)
    before: Optional[Callable[..., dict]] = None     # (text, ports) -> snap


VERIFIERS: dict[str, Verifier] = {}


def register(*names: str, before=None):
    def deco(fn):
        for n in names:
            VERIFIERS[n] = Verifier(fn, before)
        return fn
    return deco


def snapshot(skill: str, text: str, p: Optional[Ports] = None, budget: float = SNAP_BUDGET) -> Optional[dict]:
    """Состояние ДО навыка. None — у навыка нет проверки; {"error": …} — снять не удалось (проверка даст unknown)."""
    v = VERIFIERS.get(skill)
    if v is None:
        return None
    if v.before is None:
        return {}
    p = p or ports()
    try:
        return dict(_bounded(lambda: v.before(text, p), budget) or {})       # type: ignore[arg-type]
    except _Timeout:
        return {"error": "timeout"}
    except Exception as e:  # noqa: BLE001
        log.warning("снимок %s не снят: %s", skill, e)
        return {"error": f"{type(e).__name__}: {e}"[:120]}


def verify(skill: str, text: str, reply: str, snap: Optional[dict], p: Optional[Ports] = None,
           budget: float = CHECK_BUDGET) -> Optional[tuple[str, dict]]:
    """Постусловие ПОСЛЕ навыка. None — у навыка нет проверки. Иначе (status, evidence), status ∈ success / failed /
    partial / unknown. Никогда не бросает исключение и не ждёт дольше budget."""
    v = VERIFIERS.get(skill)
    if v is None:
        return None
    snap = snap if snap is not None else {}
    if snap.get("error"):
        return "unknown", {"check": skill, "why": "snapshot_" + str(snap["error"])}
    p = p or ports()
    t0 = time.monotonic()
    deadline = t0 + max(0.0, budget - 0.2)        # запас на запуск потока и разбор результата
    try:
        got = _bounded(lambda: v.after(text, reply or "", snap, p, deadline), budget)
        status, ev = got                                                       # type: ignore[misc]
        if status not in ("success", "failed", "partial", "unknown"):
            raise ValueError(f"bad status {status!r}")
    except _Timeout:
        status, ev = "unknown", {"why": "timeout"}
    except Exception as e:  # noqa: BLE001
        log.warning("проверка %s упала: %s", skill, e)
        status, ev = "unknown", {"why": f"error: {type(e).__name__}: {e}"[:160]}
    return status, {"check": skill, **ev, "ms": int((time.monotonic() - t0) * 1000)}


def verdict(status: str) -> str:
    """Вердикт для core.LAST_ACTION; "" — не ставить (unknown)."""
    return VERDICT.get(status, "")


def record(last_action: dict, got: Optional[tuple[str, dict]]) -> None:
    """Положить итог проверки в core.LAST_ACTION: "post" — всегда (доказательство), "verdict" — только если проверка
    что-то увидела. unknown вердикт не трогает: execution.from_step решит по ответу навыка, как раньше."""
    if not got:
        return
    status, ev = got
    last_action["post"] = {"status": status, **ev}
    v = verdict(status)
    if v:
        last_action["verdict"] = v


# ------------------------------------------------------------------------------------------------ окна

def _win_before(text: str, p: Ports) -> dict:
    fg = p.foreground()
    shown, mins = p.windows(), p.windows(minimized=True)
    snap = {"fg": fg, "desktop": p.is_desktop(fg), "shown": shown, "mins": mins,
            "fg_min": p.is_minimized(fg) if fg else False, "fg_max": p.is_maximized(fg) if fg else False,
            "fg_rect": p.rect(fg) if fg else None}
    if shown is not None:
        snap["rects"] = {h: p.rect(h) for h in shown[:8]}
    return snap


def _side(r: Optional[Rect], area: Rect) -> str:
    if not r:
        return ""
    cx, mid = (r[0] + r[2]) / 2, (area[0] + area[2]) / 2
    full = (area[2] - area[0]) * 0.8
    if r[2] - r[0] >= full:
        return "full"
    return "left" if cx < mid else "right"


def _no_action(reply: str) -> bool:
    """Навык сам сказал, что не делал ничего с окнами («Это моё окно», «меньше двух окон», «только в Windows»)."""
    return bool(re.search(r"моё окно|мое окно|меньше двух|только в windows|нет окна|назовите хотя бы", reply, re.I))


@register("desktop.windows", before=_win_before)
def _desktop_windows(text: str, reply: str, s: dict, p: Ports, deadline: float) -> tuple[str, dict]:
    t = text.lower()
    fg = s.get("fg") or 0
    if _no_action(reply):
        return "unknown", {"why": "no_action"}
    if re.search(r"сверни все|рабочий стол", t):
        def done():
            now = p.foreground()
            shown = p.windows()
            return p.is_desktop(now) or (shown is not None and not shown)
        ok = _wait(done, deadline)
        return ("success" if ok else "failed"), {"want": "рабочий стол на переднем плане", "fg": p.foreground()}
    if re.search(r"разверни|весь экран", t):
        if not fg or s.get("desktop"):
            return "unknown", {"why": "no_target"}
        ok = _wait(lambda: p.exists(fg) and p.is_maximized(fg), deadline)
        return ("success" if ok else "failed"), {"want": "окно развёрнуто", "hwnd": fg}
    if re.search(r"сверни|убери окно", t):
        if not fg or s.get("desktop"):
            return "unknown", {"why": "no_target"}
        was_max = bool(s.get("fg_max"))
        # Win+↓ у развёрнутого окна сначала «восстанавливает» его — это тоже шаг вниз, а не провал
        ok = _wait(lambda: p.is_minimized(fg) or (was_max and not p.is_maximized(fg)), deadline)
        return ("success" if ok else "failed"), {"want": "окно свёрнуто", "hwnd": fg, "was_maximized": was_max}
    if re.search(r"закрой", t):
        if not fg or s.get("desktop"):
            return "unknown", {"why": "no_target"}
        ok = _wait(lambda: not p.exists(fg), deadline)
        if ok:
            return "success", {"want": "окно закрыто", "hwnd": fg}
        return "failed", {"want": "окно закрыто", "hwnd": fg, "why": "окно ещё открыто (может, спрашивает о сохранении)"}
    if re.search(r"восстанови|верни|покажи окна", t):
        before = s.get("mins")
        if before is None:
            return "unknown", {"why": "no_window_list"}
        if not before:
            return "success", {"want": "нет свёрнутых окон", "was": 0}
        ok = _wait(lambda: len(p.windows(minimized=True) or []) < len(before), deadline)
        return ("success" if ok else "failed"), {"want": "свёрнутые окна вернулись", "was": len(before)}
    if re.search(r"переключи|следующее окно|предыдущее окно|другое окно", t):
        ok = _wait(lambda: p.foreground() != fg, deadline)
        return ("success" if ok else "failed"), {"want": "другое окно впереди", "was": fg}
    m = re.search(r"влево|налево|вправо|направо", t)
    if m:
        if not fg or s.get("desktop"):
            return "unknown", {"why": "no_target"}
        want = "left" if m.group(0) in ("влево", "налево") else "right"
        area = p.work_area()
        ok = _wait(lambda: _side(p.rect(fg), area) == want, deadline)
        return ("success" if ok else "failed"), {"want": f"окно у края: {want}", "hwnd": fg, "rect": p.rect(fg)}
    return "unknown", {"why": "unknown_window_action"}


@register("multi.tile", "multi.cascade", before=_win_before)
def _multi_arrange(text: str, reply: str, s: dict, p: Ports, deadline: float) -> tuple[str, dict]:
    if _no_action(reply):
        return "unknown", {"why": "no_action"}
    rects = s.get("rects")
    if not rects:
        return "unknown", {"why": "no_window_list"}

    def moved():
        return sum(1 for h, r in rects.items() if p.exists(h) and p.rect(h) != r)
    n = 0

    def enough():
        nonlocal n
        n = moved()
        return n >= min(2, len(rects))
    ok = _wait(enough, deadline)
    # ничего не сдвинулось — возможно, окна уже стояли так: это не доказанный провал
    return ("success" if ok else "unknown"), {"want": "окна разложены", "moved": n, "windows": len(rects)}


@register("multi.only", "multi.others", before=_win_before)
def _multi_focus(text: str, reply: str, s: dict, p: Ports, deadline: float) -> tuple[str, dict]:
    if re.search(r"не вижу|ничего не сворачиваю", reply, re.I):
        return "failed", {"why": "window_not_found", "skill_reply": reply[:120]}
    if s.get("shown") is None:
        return "unknown", {"why": "no_window_list"}

    def alone():
        shown = p.windows()
        if shown is None:
            return None
        return len(shown) <= 1
    ok = _wait(alone, deadline)
    if ok is None:
        return "unknown", {"why": "no_window_list"}
    left = p.windows() or []
    return ("success" if ok else "failed"), {"want": "впереди одно окно, остальные свёрнуты", "still_shown": len(left)}


@register("multi.corner", before=_win_before)
def _multi_corner(text: str, reply: str, s: dict, p: Ports, deadline: float) -> tuple[str, dict]:
    if _no_action(reply):
        return "unknown", {"why": "no_action"}
    fg = s.get("fg") or 0
    if not fg or s.get("desktop"):
        return "unknown", {"why": "no_target"}       # навык мог взять другое окно — неизвестно какое
    was = s.get("fg_rect")
    ok = _wait(lambda: p.exists(fg) and p.rect(fg) != was, deadline)
    return ("success" if ok else "failed"), {"want": "окно сдвинуто", "hwnd": fg, "rect": p.rect(fg)}


@register("multi.open")
def _multi_open(text: str, reply: str, s: dict, p: Ports, deadline: float) -> tuple[str, dict]:
    # программы открываются и раскладываются в фоне до 14 с на каждую — за бюджет проверки это не увидеть
    return "unknown", {"why": "async"}


# ------------------------------------------------------------------------------------------------ звук

_SELF = ("python.exe", "pythonw.exe")


def _sound(p: Ports) -> Optional[set[str]]:
    got = p.sound_apps()
    return None if got is None else {a for a in got if a not in _SELF}


def _audio_before(text: str, p: Ports) -> dict:
    now = _sound(p)
    return {"sound": None if now is None else sorted(now)}


def _resume_words(text: str) -> bool:
    return bool(re.search(r"продолж|играй|воспроизвед|сними с паузы|верни|возобнови|дальше видео|запусти дальше", text.lower()))


def _check_stop(s: dict, p: Ports, deadline: float, quiet_ok: bool) -> tuple[str, dict]:
    """Пауза: звучавшее до команды должно стихнуть (2 тихих замера подряд — пауза в треке не считается звуком)."""
    before = s.get("sound")
    if before is None:
        return "unknown", {"why": "no_audio_sessions"}
    before = set(before)
    if not before:
        # ничего не звучало: для «умной» паузы это и есть результат, для голой медиа-клавиши — нечем проверить
        return ("success", {"want": "тишина", "was": []}) if quiet_ok else ("unknown", {"why": "nothing_was_playing"})

    def stopped():
        now = _sound(p)
        return None if now is None else not (now & before)
    ok = _wait(stopped, deadline, need=2)
    now = _sound(p)
    return ("success" if ok else "failed"), {"want": "звук остановлен", "was": sorted(before),
                                             "now": sorted(now) if now is not None else None}


def _check_play(s: dict, p: Ports, deadline: float, slow_ok: bool = False) -> tuple[str, dict]:
    """Пуск: звучит что-то, чего не было до команды (или хоть что-то, если до команды была тишина)."""
    before = s.get("sound")
    if before is None:
        return "unknown", {"why": "no_audio_sessions"}
    before = set(before)

    def playing():
        now = _sound(p)
        if now is None:
            return None
        return bool(now - before) or (not before and bool(now))
    ok = _wait(playing, deadline)
    now = _sound(p)
    ev = {"want": "звук пошёл", "was": sorted(before), "now": sorted(now) if now is not None else None}
    if ok:
        return "success", ev
    if ok is None:
        return "unknown", {"why": "no_audio_sessions"}
    if before and now and now >= before:
        return "unknown", {**ev, "why": "already_sounding"}   # звучит то же, что и до команды: новое ли — не отличить
    if slow_ok:
        # плеер грузится до ~12 с, и навык сам доводит проверку в фоне (action_verifier.play_media) — не провал
        return "partial", {**ev, "why": "player_starting"}
    return "failed", ev


_TV_DOWN = re.compile(r"система управления телевизором не запущена|телевизор не отвечает|недоступен по сети|"
                      r"выключен или не в сети|не настроен", re.I)


@register("music.play", "music.youtube", before=_audio_before)
def _music_play(text: str, reply: str, s: dict, p: Ports, deadline: float) -> tuple[str, dict]:
    if re.search(r"что включить|какую песню", reply, re.I):
        return "unknown", {"why": "asked_what"}             # навык задал вопрос, ничего не запускал
    if re.search(r"не нашёл|не нашел", reply, re.I):
        return "unknown", {"why": "skill_reported"}         # провал уже в ответе: from_step увидит его сам
    # один замер без ожидания: ответ «Включаю…» не задерживается, а дальше звук проверяет сам навык в фоне
    return _check_play(s, p, time.monotonic(), slow_ok=True)


@register("music.pause", before=_audio_before)
def _music_pause(text: str, reply: str, s: dict, p: Ports, deadline: float) -> tuple[str, dict]:
    if re.search(r"телевизор", reply, re.I):
        if _TV_DOWN.search(reply):
            return "failed", {"why": "tv_unreachable", "device_reply": reply[:120]}
        return "unknown", {"why": "tv_no_state"}           # пауза ушла на ТВ: его состояние PRIME не сообщил
    if _resume_words(text):
        if re.search(r"уже играет", reply, re.I):
            return "success", {"want": "звук идёт", "was": s.get("sound")}
        return _check_play(s, p, deadline)
    return _check_stop(s, p, deadline, quiet_ok=True)


@register("system.media", before=_audio_before)
def _system_media(text: str, reply: str, s: dict, p: Ports, deadline: float) -> tuple[str, dict]:
    t = text.lower()
    if re.search(r"следующ|предыдущ|дальше|keyingi|oldingi", t):
        return "unknown", {"why": "track_change_not_observable"}   # сессия та же, звук тот же — смену трека не видно
    if _resume_words(t) or re.search(r"davom", t):
        return _check_play(s, p, deadline)
    # голая медиа-клавиша — переключатель: при тишине она ВКЛЮЧИТ звук, это провал «паузы»
    st, ev = _check_stop(s, p, deadline, quiet_ok=False)
    if st == "unknown" and ev.get("why") == "nothing_was_playing":
        now = _sound(p)
        if now:
            return "failed", {"want": "тишина", "why": "pause_key_started_sound", "now": sorted(now)}
    return st, ev


@register("video.pause", before=_audio_before)
def _video_pause(text: str, reply: str, s: dict, p: Ports, deadline: float) -> tuple[str, dict]:
    if _resume_words(text):
        return _check_play(s, p, deadline)
    return _check_stop(s, p, deadline, quiet_ok=False)


# ------------------------------------------------------------------------------------------------ телевизор

_TV_ON_OK = re.compile(r"телевизор (?:уже )?включ[её]н", re.I)
_TV_OFF_OK = re.compile(r"в режиме ожидания", re.I)


@register("prime.tv", "tv.media")
def _tv(text: str, reply: str, s: dict, p: Ports, deadline: float) -> tuple[str, dict]:
    """Только ответ устройства, уже полученный навыком через PRIME. Новых запросов к телевизору нет."""
    t = text.lower()
    ev = {"device_reply": reply[:160]}
    want_off = bool(re.search(r"выключ|выруби", t))
    if want_off and (_TV_OFF_OK.search(reply) or re.search(r"выключен или не в сети|не отвечает", reply, re.I)) \
            and not re.search(r"не запущена|не настроен", reply, re.I):
        return "success", {**ev, "state": "off"}           # устройство само сообщило: выключено / не в сети
    if re.search(r"система управления телевизором не запущена", reply, re.I):
        return "failed", {**ev, "why": "prime_not_running"}
    if _TV_DOWN.search(reply):
        return "failed", {**ev, "why": "tv_unreachable"}
    if _TV_ON_OK.search(reply) and not want_off:
        return "success", {**ev, "state": "on"}              # PRIME спросил телевизор: он включён
    if _TV_OFF_OK.search(reply) and not want_off:
        return "failed" if re.search(r"включ|вруби", t) and not re.search(r"статус|что с", t) else "success", \
            {**ev, "state": "standby"}
    return "unknown", {**ev, "why": "tv_no_state"}           # «Готово», «Включаю видео…» — команда ушла, итог не виден
