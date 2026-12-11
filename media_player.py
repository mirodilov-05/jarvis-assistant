"""Текущий плеер (Jarvis 2.0, фаза 2): громкость и переключение именно того, что играет музыку, а не всей системы.

«Сделай музыку погромче», «её громче», «громче музыку» → громкость программы-плеера (аудио-сессия Windows);
«Сделай ноутбук громче» → системная (это делает system.volume_up, сюда не приходит).
«Следующий трек», «Включи следующую песню», «Верни предыдущую» → кнопка плеера Яндекс Музыки (UIA) или медиа-клавиша,
и проверка, что трек сменился.

Кто «текущий плеер»: программа, которая сейчас издаёт звук (кроме системных и самого Джарвиса); если тишина —
то, где музыку включали последним (`remember()` из plugins/music.py), не старше 3 часов.
Доступ к ОС — через PORTS (RealPorts: pycaw + uiclick + keyboard), в тестах — подделка: use(FakePorts()).
"""
from __future__ import annotations

import re
import threading
import time
from dataclasses import dataclass, field

import os_adapters

NOT_PLAYERS = {"python.exe", "pythonw.exe", "audiodg.exe", "svchost.exe", "explorer.exe", "systemsettings.exe",
               "shellexperiencehost.exe", "searchhost.exe", "discord.exe", "telegram.exe", "zoom.exe", "teams.exe"}
MUSIC_APPS = {"yandexmusic.exe", "yandex music.exe", "spotify.exe", "vlc.exe", "aimp.exe", "foobar2000.exe",
              "wmplayer.exe", "music.ui.exe", "itunes.exe"}
RECENT_S = 3 * 3600
STEP = 0.2
_LOCK = threading.Lock()
_STATE: dict = {"exes": set(), "service": "", "at": 0.0}


def remember(service: str, exes: set[str] | None = None) -> None:
    """plugins/music.py: музыку только что включили здесь (service: yandex / youtube / app)."""
    with _LOCK:
        _STATE.update(service=service, exes=set(exes or os_adapters.get().browser_exes()), at=time.time())


def recent() -> bool:
    return time.time() - _STATE["at"] < RECENT_S


@dataclass
class Player:
    exes: set[str]
    why: str                       # «играет сейчас» / «включали последним»
    levels: dict[str, float] = field(default_factory=dict)


class RealPorts:
    """Чтение и изменение громкости программ (pycaw), кнопки Яндекс Музыки (uiclick), медиа-клавиши."""

    def sounding(self) -> list[str]:
        import pcx
        return [p for p in pcx.playing_apps() if p not in NOT_PLAYERS]

    def levels(self, exes: set[str]) -> dict[str, float]:
        import pcx
        out: dict[str, float] = {}
        for s in pcx._sessions():
            name = s.Process.name().lower()
            if name in exes:
                out[name] = max(out.get(name, 0.0), float(s.SimpleAudioVolume.GetMasterVolume()))
        return out

    def set_delta(self, exes: set[str], delta: float) -> list[str]:
        import pcx
        return pcx.app_volume({e for e in exes}, delta=delta)

    def yandex_track(self) -> str | None:
        """Трек в открытой Яндекс Музыке или None, если её окна нет."""
        try:
            import comtypes
            import uiclick
            try:
                comtypes.CoInitialize()
            except OSError:
                pass
            for h in uiclick.windows_with_title(r"Яндекс Музык|Yandex Music"):
                return uiclick.player(h)["track"] or ""
        except Exception:  # noqa: BLE001
            return None
        return None

    def yandex_skip(self, forward: bool) -> bool:
        try:
            import uiclick
            names = ["Следующая песня", "Next track", "Next song"] if forward else \
                ["Предыдущая песня", "Previous track", "Previous song"]
            for h in uiclick.windows_with_title(r"Яндекс Музык|Yandex Music"):
                return bool(uiclick.click_named(h, names, timeout=3))
        except Exception:  # noqa: BLE001
            return False
        return False

    def media_key(self, forward: bool) -> None:
        os_adapters.get().media_key("next" if forward else "previous")

    def wait(self, s: float) -> None:
        time.sleep(s)


PORTS = RealPorts()


def use(ports) -> None:
    global PORTS
    PORTS = ports


def current() -> Player | None:
    """Кто сейчас «музыка»: звучащий плеер, иначе где включали последним (≤3 ч)."""
    try:
        now = [p for p in PORTS.sounding()]
    except Exception:  # noqa: BLE001
        now = []
    music_now = [p for p in now if p in MUSIC_APPS] or [p for p in now if p in os_adapters.get().browser_exes()] or now
    if music_now:
        return Player(set(music_now), "играет сейчас")
    if recent() and _STATE["exes"]:
        return Player(set(_STATE["exes"]), "включали последним")
    return None


def change_volume(up: bool, step: float = STEP) -> dict:
    """{"status": success|failed|needs_user|unknown, "say": …, "evidence": {...}} — только громкость плеера."""
    p = current()
    if p is None:
        return {"status": "needs_user", "say": "Сейчас музыка нигде не играет, сэр. Сказать громче ноутбук — «сделай ноутбук громче».",
                "evidence": {"player": None}}
    before = PORTS.levels(p.exes)
    if not before:
        return {"status": "failed", "say": "Плеер нашёл, но у него сейчас нет звука в Windows — громкость менять нечему.",
                "evidence": {"player": sorted(p.exes), "why": p.why}}
    edge = 1.0 if up else 0.0
    if all(abs(v - edge) < 0.01 for v in before.values()):
        word = "максимальная" if up else "на нуле"
        return {"status": "success", "say": f"Громкость плеера уже {word}." + (" Громче — только системная: «сделай ноутбук громче»." if up else ""),
                "evidence": {"player": sorted(p.exes), "before": before, "after": before}}
    PORTS.set_delta(p.exes, step if up else -step)
    after = PORTS.levels(p.exes)
    moved = any((after.get(k, v) > v + 0.005) if up else (after.get(k, v) < v - 0.005) for k, v in before.items())
    name = ", ".join(sorted(x.replace(".exe", "") for x in p.exes))
    if not moved:
        return {"status": "failed", "say": f"Громкость «{name}» не изменилась, сэр.",
                "evidence": {"player": sorted(p.exes), "before": before, "after": after}}
    pct = round(max(after.values()) * 100)
    return {"status": "success", "say": f"{'Громче' if up else 'Тише'}: {name} — {pct}%. Системную громкость не трогал.",
            "evidence": {"player": sorted(p.exes), "before": before, "after": after, "why": p.why}}


def skip(forward: bool) -> dict:
    """Следующий / предыдущий трек и проверка, что трек сменился (Яндекс Музыка видна через UIA)."""
    word = "Следующий" if forward else "Предыдущий"
    before = PORTS.yandex_track()
    if before is not None and PORTS.yandex_skip(forward):
        for _ in range(6):
            PORTS.wait(0.5)
            now = PORTS.yandex_track()
            if now and now != before:
                return {"status": "success", "say": f"{word} трек: {now}.", "evidence": {"before": before, "after": now}}
        return {"status": "failed", "say": f"Нажал «{word.lower()}» в Яндекс Музыке, но трек не сменился, сэр.",
                "evidence": {"before": before}}
    if current() is None and before is None:
        return {"status": "needs_user", "say": "Сейчас ничего не играет, сэр — переключать нечего.", "evidence": {}}
    PORTS.media_key(forward)
    return {"status": "unknown", "say": f"{word} трек — нажал медиа-клавишу. Проверить смену трека в этом плеере не могу.",
            "evidence": {"key": "next" if forward else "previous"}}


# ---- фразы ---------------------------------------------------------------------------------------------------------
_OBJ = r"(?:музык\w*|звук музык\w*|громкость музык\w*|плеер\w*|песн\w*|трек\w*|её|ее|яндекс музык\w*|ютуб\w*|youtube|спотифа\w*)"
_HOW = r"(?:чуть |немного |ещё |еще |побольше |поменьше |слегка )?(?:по)?(громче|тише)"
VOLUME_RX = [
    re.compile(rf"^(?:джарвис )?(?:сделай |сделайте |давай )?{_OBJ} {_HOW}$"),
    re.compile(rf"^(?:джарвис )?(?:сделай |давай )?{_HOW} {_OBJ}$"),
    re.compile(rf"^(?:джарвис )?(прибавь|убавь|приглуши) {_OBJ}$"),
]
NEXT_RX = re.compile(r"^(?:джарвис )?(?:включи |поставь |давай |переключи на |переключи )?(?:следующ\w*|другую|другой)(?: трек| песн\w*| композици\w*)?$"
                     r"|^(?:джарвис )?(?:пропусти|переключи|смени)(?: этот)? (?:трек|песн\w*)$|^(?:джарвис )?дальше$")
PREV_RX = re.compile(r"^(?:джарвис )?(?:верни|включи|поставь|давай)? ?(?:предыдущ\w*|прошл\w*)(?: трек| песн\w*| композици\w*)?$"
                     r"|^(?:джарвис )?(?:назад|верни) (?:трек|песн\w*)$")


def volume_direction(norm: str) -> bool | None:
    """True — громче, False — тише, None — фраза не про громкость плеера."""
    for rx in VOLUME_RX:
        m = rx.search(norm)
        if m:
            w = m.group(1)
            return w in ("громче", "прибавь")
    return None
