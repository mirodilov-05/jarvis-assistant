"""Games, more: voice hotkeys for each game, and the sound device that each game uses.

«Джарвис, перезарядка» in a game presses R. Ready sets for CS2, Dota 2, Minecraft, Valorant, GTA V and a common set
for any game; your own: «добавь игровую команду фонарик клавиша F» (for the game that runs now, or «для всех игр»).
«В этой игре звук через наушники»: when that game starts, the sound goes there, and comes back when it ends.
Keys are pressed only while a game is running and only for words in its set, so ordinary commands are not caught.
"""
from __future__ import annotations

import re

import core
from core import Ctx, skill

KEYS_FILE = core.DATA / "game_keys.json"
COMMON = {"перезарядка": "r", "перезарядись": "r", "присесть": "ctrl", "присядь": "ctrl", "прыжок": "space", "прыгни": "space",
          "карта": "m", "инвентарь": "tab", "фонарик": "f", "использовать": "e", "взаимодействие": "e", "пауза в игре": "esc",
          "меню": "esc", "основное оружие": "1", "пистолет": "2", "нож": "3", "граната": "4", "скриншот": "f12", "чат": "enter"}
PRESETS = {
    "cs2.exe": {"купить": "b", "закупка": "b", "бросить оружие": "g", "выбросить": "g", "бомба": "5", "осмотреть оружие": "f",
                "голосовой чат": "k", "счёт": "tab", "счет": "tab"},
    "dota2.exe": {"первая способность": "q", "вторая способность": "w", "третья способность": "e", "ульта": "r", "ультимейт": "r",
                  "магазин": "f4", "курьер": "f2", "стоп": "s", "удержать": "h"},
    "javaw.exe": {"инвентарь": "e", "присесть": "shift", "выбросить": "q", "чат": "t", "скриншот": "f2", "отладка": "f3",
                  "вид": "f5", "команды": "slash"},
    "valorant-win64-shipping.exe": {"ульта": "x", "первая способность": "q", "вторая способность": "e", "третья способность": "c",
                                    "спайк": "4", "выбросить": "g"},
    "gta5.exe": {"телефон": "up", "оружие": "tab", "фары": "h", "сесть в машину": "f", "выйти из машины": "f", "радио": "q",
                 "камера": "v", "карта": "esc"},
}
NAMES = {"cs2.exe": "Counter-Strike 2", "dota2.exe": "Dota 2", "javaw.exe": "Minecraft", "valorant-win64-shipping.exe": "Valorant",
         "gta5.exe": "GTA V"}
SPOKEN_KEYS = {"пробел": "space", "энтер": "enter", "ввод": "enter", "контрол": "ctrl", "шифт": "shift", "альт": "alt",
               "таб": "tab", "эскейп": "esc", "escape": "esc", "вверх": "up", "вниз": "down", "влево": "left", "вправо": "right"}


def game_exe() -> str:
    return str(core.CONFIG.get("_game_exe") or "").lower()


def front_exe() -> str:
    """The program of the window in front, e.g. "cs2.exe"."""
    import ctypes
    if not hasattr(ctypes, "windll"):            # не Windows: активное окно не спрашиваем
        return ""
    u32, k32 = ctypes.windll.user32, ctypes.windll.kernel32
    hwnd = u32.GetForegroundWindow()
    if not hwnd:
        return ""
    pid = ctypes.c_ulong()
    u32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    h = k32.OpenProcess(0x1000, False, pid.value)
    if not h:
        return ""
    try:
        buf, size = ctypes.create_unicode_buffer(1024), ctypes.c_ulong(1024)
        ok = k32.QueryFullProcessImageNameW(h, 0, buf, ctypes.byref(size))
        return buf.value.rsplit("\\", 1)[-1].lower() if ok else ""
    finally:
        k32.CloseHandle(h)


def own_keys() -> dict:
    return core.load_json(KEYS_FILE, {}) or {}


def keyset(exe: str) -> dict:
    """Common set < the game's ready set < your words for all games < your words for this game."""
    mine = own_keys()
    return {**COMMON, **PRESETS.get(exe, {}), **mine.get("*", {}), **mine.get(exe, {})}


def _clean(text: str) -> str:
    t = core.normalize(text, "ru")
    return re.sub(r"^(?:джарвис |нажми |в игре )+", "", t).strip()


@skill("game.key", title={"ru": "Горячие клавиши в игре голосом («перезарядка», «ульта», «граната»)"},
       patterns={"ru": [r"^(?:джарвис )?(?:нажми |в игре )?[а-яёa-z0-9 ]{2,40}$"]},
       examples={"ru": ["Перезарядка", "Граната"]}, priority=1)
def game_key(ctx: Ctx):
    exe = game_exe()
    if not exe:
        return None                                    # not in a game: the phrase is for other skills
    key = keyset(exe).get(_clean(ctx.text))
    if not key:
        return None
    if front_exe() != exe:
        return "Сначала вернитесь в игру: клавиши жму только в её окне."
    import keyboard
    keyboard.send(key)
    return ""                                          # silent: a voice answer would only disturb the game


class _InGame:
    """The pattern of game.key: it matches only while a game runs and only the words of that game's set,
    so out of a game «карта» or «открой стим» never come near it."""
    pattern = "<the words of the running game>"

    def search(self, norm: str):
        exe = game_exe()
        if exe and _clean(norm) in keyset(exe):
            return re.match(r".*", norm)
        return None


next(s for s in core.SKILLS if s.name == "game.key").patterns["ru"] = [_InGame()]


def _spoken_key(word: str) -> str:
    w = word.strip().lower()
    return SPOKEN_KEYS.get(w, w)


@skill("game.key_add", title={"ru": "Добавить свою игровую команду"},
       patterns={"ru": [r"^(?:джарвис )?добавь игровую команду (?P<p>[а-яёa-z0-9 ]{2,40}?) клавиш[аеуи] (?P<k>[а-яёa-z0-9+ ]{1,20}?)(?P<all> для всех игр)?$"]},
       examples={"ru": ["Добавь игровую команду фонарик клавиша F"]}, priority=4)
def game_key_add(ctx: Ctx) -> str:
    phrase, key = ctx.match.group("p").strip(), _spoken_key(ctx.match.group("k"))
    exe = "*" if ctx.match.group("all") or not game_exe() else game_exe()
    data = own_keys()
    data.setdefault(exe, {})[phrase] = key
    core.save_json(KEYS_FILE, data)
    where = "для всех игр" if exe == "*" else f"для {NAMES.get(exe, exe)}"
    return f"Запомнил {where}: «{phrase}» — клавиша {key.upper()}."


@skill("game.key_list", title={"ru": "Какие игровые команды есть"},
       patterns={"ru": [r"^(?:джарвис )?(?:какие|покажи) (?:есть )?игровые команды$"]},
       examples={"ru": ["Какие игровые команды"]}, priority=4)
def game_key_list(ctx: Ctx) -> str:
    exe = game_exe()
    keys = keyset(exe)
    head = f"В {NAMES.get(exe, exe)}" if exe else "В любой игре"
    return head + ": " + ", ".join(f"«{p}» — {k.upper()}" for p, k in list(keys.items())[:14]) + "."


# ------------------------------------------------------------------ the sound device of each game

AUDIO = {"before": None, "mic_before": None}


def outputs(mic: bool = False) -> list:
    """Working sound devices: speakers/headphones, or with mic=True the microphones."""
    from pycaw.pycaw import AudioUtilities
    prefix = "{0.0.1." if mic else "{0.0.0."
    out = []
    for d in AudioUtilities.GetAllDevices():
        if d.id and d.id.startswith(prefix) and str(d.state).endswith("Active") and d.FriendlyName:
            out.append(d)
    return out


def find_output(words: str, mic: bool = False):
    w = words.lower()
    alias = {"наушник": ("наушник", "головн", "headphone", "headset", "гарнитур"), "колонк": ("динамик", "speaker", "колонк"),
             "динамик": ("динамик", "speaker"), "гарнитур": ("головн", "гарнитур", "headset", "наушник"),
             "встроен": ("набор микрофонов", "внутрен", "intel", "array"), "ноутбук": ("набор микрофонов", "внутрен", "intel", "array")}
    keys = next((v for k, v in alias.items() if k in w), (w,))
    return next((d for d in outputs(mic) if any(k in d.FriendlyName.lower() for k in keys)), None)


def set_output(dev) -> None:
    from pycaw.pycaw import AudioUtilities
    AudioUtilities.SetDefaultDevice(dev.id)


@skill("game.audio", title={"ru": "Звук для этой игры через наушники или колонки"},
       patterns={"ru": [r"^(?:джарвис )?в (?:этой|текущей) игре звук (?:через |в |на )?(?P<d>.+)$",
                        r"^(?:джарвис )?(?:для|в) игр\w* (?P<g>.+?) звук (?:через |в |на )?(?P<d>.+)$"]},
       examples={"ru": ["В этой игре звук через наушники"]}, priority=4)
def game_audio(ctx: Ctx) -> str:
    g = ctx.match.groupdict().get("g")
    exe = game_exe() if not g else next((e for e, n in NAMES.items() if g.lower() in n.lower()), g.lower().replace(" ", "") + ".exe")
    if not exe:
        return "Сейчас игра не запущена. Скажите это во время игры или назовите её: «для игры Dota 2 звук через наушники»."
    dev = find_output(ctx.match.group("d"))
    if not dev:
        names = ", ".join(d.FriendlyName for d in outputs()) or "нет подключённых"
        return f"Не нашёл такое устройство. Сейчас есть: {names}."
    core.save_setting("game_audio", exe, dev.FriendlyName)
    if exe == game_exe():
        _remember_before()
        set_output(dev)
    return f"Для {NAMES.get(exe, exe)} звук через {dev.FriendlyName}."


def _remember_before(mic: bool = False) -> None:
    from pycaw.pycaw import AudioUtilities
    key = "mic_before" if mic else "before"
    if AUDIO[key] is None:
        try:
            AUDIO[key] = (AudioUtilities.GetMicrophone() if mic else AudioUtilities.GetSpeakers()).FriendlyName
        except Exception:  # noqa: BLE001
            AUDIO[key] = ""


@skill("game.mic", title={"ru": "Микрофон для этой игры"},
       patterns={"ru": [r"^(?:джарвис )?в (?:этой|текущей) игре микрофон (?:через |в |на |от )?(?P<d>.+)$",
                        r"^(?:джарвис )?(?:для|в) игр\w* (?P<g>.+?) микрофон (?:через |в |на |от )?(?P<d>.+)$"]},
       examples={"ru": ["В этой игре микрофон от наушников"]}, priority=4)
def game_mic(ctx: Ctx) -> str:
    g = ctx.match.groupdict().get("g")
    exe = game_exe() if not g else next((e for e, n in NAMES.items() if g.lower() in n.lower()), g.lower().replace(" ", "") + ".exe")
    if not exe:
        return "Сейчас игра не запущена. Скажите это во время игры или назовите её: «для игры Dota 2 микрофон от наушников»."
    dev = find_output(ctx.match.group("d"), mic=True)
    if not dev:
        return "Не нашёл такой микрофон. Сейчас есть: " + (", ".join(d.FriendlyName for d in outputs(True)) or "ни одного") + "."
    core.save_setting("game_mic", exe, dev.FriendlyName)
    if exe == game_exe():
        _remember_before(mic=True)
        set_output(dev)
    return f"Для {NAMES.get(exe, exe)} микрофон: {dev.FriendlyName}."


def on_game(ev: dict) -> None:
    """A game started or ended: its own sound device on, and the old one back afterwards."""
    if ev.get("type") != "game":
        return
    try:
        for mic, section, key in ((False, "game_audio", "before"), (True, "game_mic", "mic_before")):
            if ev.get("on"):
                want = core.setting(section, str(ev.get("name", "")).lower(), "")
                dev = next((d for d in outputs(mic) if d.FriendlyName == want), None) if want else None
                if dev:
                    _remember_before(mic)
                    set_output(dev)
                    core.log.info("Game %s -> %s", "mic" if mic else "sound", want)
            elif AUDIO[key]:
                dev = next((d for d in outputs(mic) if d.FriendlyName == AUDIO[key]), None)
                if dev:
                    set_output(dev)
                AUDIO[key] = None
    except Exception:  # noqa: BLE001 — sound switching must never disturb a game start
        core.log.exception("game sound switch failed")


core.subscribe(on_game)
core._LONG_OK.update({"game.key_add", "game.audio", "game.mic"})


@core.api_route("GET", "/api/gamekeys")
async def api_gamekeys(_r):
    from aiohttp import web
    exe = game_exe()
    return web.json_response({"exe": exe, "name": NAMES.get(exe, exe), "keys": keyset(exe), "presets": {NAMES[e]: k for e, k in PRESETS.items()},
                              "own": own_keys(), "audio": core.CONFIG.get("game_audio", {}), "mic": core.CONFIG.get("game_mic", {})})
