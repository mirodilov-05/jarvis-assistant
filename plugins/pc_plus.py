"""The computer, more: what takes the disk space, the clipboard history and the screenshot gallery.

«Что занимает место на диске» — the biggest folders in your home, caches and rubbish, opened in Explorer on request.
«Покажи историю буфера» / «вставь второе из буфера» — the last 30 copied texts. They live only in memory (never on
disk: passwords are copied too) and are cleared with «очисти историю буфера».
"""
from __future__ import annotations

import ctypes
import os
import re
import subprocess
import threading
import time
from ctypes import wintypes
from pathlib import Path

import core
from core import Ctx, skill

HOME = Path(os.environ.get("USERPROFILE", str(Path.home())))
LOCAL = Path(os.environ.get("LOCALAPPDATA", str(HOME / "AppData" / "Local")))
TEMP = Path(os.environ.get("TEMP", str(LOCAL / "Temp")))


# ------------------------------------------------------------------ disk space

def _size(path: Path, budget: float) -> int:
    """Bytes under a folder, walked without following links, stopping when the time budget is spent."""
    total, stack, end = 0, [path], time.monotonic() + budget
    while stack and time.monotonic() < end:
        p = stack.pop()
        try:
            with os.scandir(p) as it:
                for e in it:
                    try:
                        if e.is_symlink():
                            continue
                        if e.is_dir(follow_symlinks=False):
                            stack.append(e.path)
                        else:
                            total += e.stat(follow_symlinks=False).st_size
                    except OSError:
                        continue
        except OSError:
            continue
    return total


CACHES = {
    "Временные файлы": TEMP,
    "Кэш Chrome": LOCAL / "Google" / "Chrome" / "User Data" / "Default" / "Cache",
    "Кэш Edge": LOCAL / "Microsoft" / "Edge" / "User Data" / "Default" / "Cache",
    "Кэш Яндекс Браузера": LOCAL / "Yandex" / "YandexBrowser" / "User Data" / "Default" / "Cache",
    "Кэш Steam (загрузки)": Path("C:/Program Files (x86)/Steam/steamapps/downloading"),
    "Кэш Discord": Path(os.environ.get("APPDATA", "")) / "discord" / "Cache",
}
DISK: dict = {"at": 0.0, "result": None, "busy": False}


def analyze(budget: float = 25.0) -> dict:
    """{disks, folders, caches}: sizes in bytes, the biggest first. Cached for ten minutes."""
    if DISK["result"] and time.time() - DISK["at"] < 600:
        return DISK["result"]
    import shutil
    disks = []
    for letter in "CDEFG":
        try:
            u = shutil.disk_usage(f"{letter}:\\")
            disks.append({"name": f"{letter}:", "total": u.total, "free": u.free})
        except OSError:
            pass
    folders = []
    try:
        tops = [e for e in os.scandir(HOME) if e.is_dir(follow_symlinks=False) and not e.name.startswith(".")]
    except OSError:
        tops = []
    per = max(1.0, budget * 0.7 / max(1, len(tops)))
    for e in tops:
        folders.append({"name": e.name, "path": e.path, "size": _size(Path(e.path), per)})
    caches = [{"name": n, "path": str(p), "size": _size(p, budget * 0.3 / len(CACHES))} for n, p in CACHES.items() if p.exists()]
    out = {"disks": disks, "folders": sorted(folders, key=lambda x: -x["size"])[:8],
           "caches": sorted((c for c in caches if c["size"] > 0), key=lambda x: -x["size"])}
    DISK.update(at=time.time(), result=out)
    return out


def gb(n: int) -> str:
    return f"{n / 2 ** 30:.1f} ГБ" if n >= 2 ** 30 else f"{n / 2 ** 20:.0f} МБ"


@skill("pc.disk_usage", title={"ru": "Что занимает место на диске (папки, кэш, мусор)"},
       patterns={"ru": [r"(?:что|чем) (?:занимает|забито|заняло|занято) (?:место|диск)", r"(?:проанализируй|анализ|проверь) (?:диск\w*|место на диске|память диска)",
                        r"где (?:мусор|кэш) на (?:диске|компьютере)"]},
       examples={"ru": ["Что занимает место на диске", "Проанализируй диск"]}, priority=8)
def disk_usage(ctx: Ctx) -> str:
    r = analyze()
    disk = "; ".join(f"{d['name']} свободно {gb(d['free'])} из {gb(d['total'])}" for d in r["disks"])
    top = ", ".join(f"{f['name']} {gb(f['size'])}" for f in r["folders"][:4])
    junk = sum(c["size"] for c in r["caches"])
    return (f"{disk}. Больше всего занимают: {top}. Кэш и временные файлы: {gb(junk)}. "
            "Скажите «открой самую большую папку» или «почисти временные файлы».")


@skill("pc.disk_open", title={"ru": "Открыть самую большую папку в Проводнике"},
       patterns={"ru": [r"^(?:джарвис )?открой (?:самую )?(?:большую|тяжёлую|тяжелую) папку$"]},
       examples={"ru": ["Открой самую большую папку"]}, priority=8)
def disk_open(ctx: Ctx) -> str:
    r = analyze()
    if not r["folders"]:
        return "Не нашёл папок."
    f = r["folders"][0]
    subprocess.Popen(["explorer", f["path"]])
    return f"Открываю {f['name']}: {gb(f['size'])}."


# ------------------------------------------------------------------ clipboard history

CLIP: dict = {"items": [], "last": "", "thread": None}
MAX_CLIP = 30
IS_WIN = hasattr(ctypes, "windll")
_u32, _k32 = (ctypes.windll.user32, ctypes.windll.kernel32) if IS_WIN else (None, None)
if IS_WIN:
    _u32.GetClipboardData.restype = wintypes.HANDLE
    _u32.GetClipboardData.argtypes = [wintypes.UINT]
    _u32.SetClipboardData.restype = wintypes.HANDLE
    _u32.SetClipboardData.argtypes = [wintypes.UINT, wintypes.HANDLE]
    _u32.OpenClipboard.argtypes = [wintypes.HWND]
    _k32.GlobalLock.restype = ctypes.c_void_p
    _k32.GlobalLock.argtypes = [wintypes.HGLOBAL]
    _k32.GlobalUnlock.argtypes = [wintypes.HGLOBAL]
    _k32.GlobalAlloc.restype = wintypes.HGLOBAL
    _k32.GlobalAlloc.argtypes = [wintypes.UINT, ctypes.c_size_t]
CF_UNICODETEXT, GMEM_MOVEABLE = 13, 0x0002


def clip_get() -> str:
    if not IS_WIN:            # не Windows: буфер обмена системы не трогаем
        return ""
    if not _u32.OpenClipboard(None):
        return ""
    try:
        h = _u32.GetClipboardData(CF_UNICODETEXT)
        if not h:
            return ""
        p = _k32.GlobalLock(h)
        if not p:
            return ""
        try:
            return ctypes.wstring_at(p)
        finally:
            _k32.GlobalUnlock(h)
    finally:
        _u32.CloseClipboard()


def clip_set(text: str) -> bool:
    if not IS_WIN:            # не Windows: буфер обмена системы не трогаем
        return False
    data = ctypes.create_unicode_buffer(text)
    size = ctypes.sizeof(data)
    h = _k32.GlobalAlloc(GMEM_MOVEABLE, size)
    if not h:
        return False
    p = _k32.GlobalLock(h)
    ctypes.memmove(p, data, size)
    _k32.GlobalUnlock(h)
    if not _u32.OpenClipboard(None):
        return False
    try:
        _u32.EmptyClipboard()
        ok = bool(_u32.SetClipboardData(CF_UNICODETEXT, h))
    finally:
        _u32.CloseClipboard()
    CLIP["last"] = text                     # our own paste is not a new item
    return ok


def remember_clip(text: str) -> None:
    text = text.strip()
    if not text or len(text) > 5000 or text == CLIP["last"]:
        return
    CLIP["last"] = text
    items = [t for t in CLIP["items"] if t != text]
    CLIP["items"] = ([text] + items)[:MAX_CLIP]


def _watch_clipboard() -> None:
    while True:
        time.sleep(1.0)
        if not core.setting("clipboard", "history", True) or core.CONFIG.get("_game_mode"):
            continue                     # в игре буфер обмена не трогаем: игре ничего не мешает
        try:
            remember_clip(clip_get())
        except Exception:  # noqa: BLE001 — another program may hold the clipboard
            pass


@core.on_start
def _start_clip() -> None:
    if not CLIP["thread"]:
        CLIP["thread"] = threading.Thread(target=_watch_clipboard, daemon=True, name="clipboard")
        CLIP["thread"].start()


def _short(t: str, n: int = 60) -> str:
    t = re.sub(r"\s+", " ", t)
    return t if len(t) <= n else t[:n - 1] + "…"


NUM = {"первое": 1, "первую": 1, "второе": 2, "вторую": 2, "третье": 3, "третью": 3, "четвёртое": 4, "четвертое": 4,
       "пятое": 5, "последнее": 1, "предыдущее": 2}


@skill("clip.history", title={"ru": "История буфера обмена"},
       patterns={"ru": [r"^(?:джарвис )?(?:покажи|прочитай|что в) (?:историю |истории )?буфер\w*(?: обмена)?$",
                        r"^(?:джарвис )?история буфера(?: обмена)?$", r"^(?:джарвис )?что я копировал$"]},
       examples={"ru": ["Покажи историю буфера", "Что я копировал"]}, priority=6)
def clip_history(ctx: Ctx) -> str:
    items = CLIP["items"][:5]
    if not items:
        return "История буфера пуста. Скопируйте что-нибудь, и я запомню."
    return "В буфере: " + "; ".join(f"{i + 1}) {_short(t)}" for i, t in enumerate(items)) + ". Скажите «вставь второе из буфера»."


@skill("clip.paste", title={"ru": "Вставить элемент из истории буфера"},
       patterns={"ru": [r"^(?:джарвис )?(?:вставь|скопируй|верни) (?P<n>\d+|первое|первую|второе|вторую|третье|третью|четв[её]ртое|пятое|последнее|предыдущее)"
                        r"(?: из буфера| из истории буфера| из истории)?$"]},
       examples={"ru": ["Вставь второе из буфера"]}, priority=6)
def clip_paste(ctx: Ctx) -> str:
    w = ctx.match.group("n")
    n = int(w) if w.isdigit() else NUM.get(w.replace("ё", "е"), NUM.get(w, 1))
    items = CLIP["items"]
    if not 1 <= n <= len(items):
        return f"В истории буфера {len(items)} {'запись' if len(items) == 1 else 'записей'}."
    if not clip_set(items[n - 1]):
        return "Буфер занят другой программой, попробуйте ещё раз."
    if ctx.source == "голос" or "вставь" in ctx.norm:
        import keyboard
        time.sleep(0.15)
        keyboard.send("ctrl+v")
    return f"Вставил: {_short(items[n - 1], 40)}"


@skill("clip.clear", title={"ru": "Очистить историю буфера"},
       patterns={"ru": [r"^(?:джарвис )?(?:очисти|удали|сотри) историю буфера(?: обмена)?$"]},
       examples={"ru": ["Очисти историю буфера"]}, priority=6)
def clip_clear(ctx: Ctx) -> str:
    CLIP["items"] = []
    return "История буфера очищена."


# ------------------------------------------------------------------ screenshot gallery

SHOT_DIRS = [HOME / "Pictures" / "Screenshots", HOME / "OneDrive" / "Pictures" / "Screenshots",
             HOME / "OneDrive" / "Изображения" / "Снимки экрана", HOME / "Pictures"]
SHOT_EXT = {".png", ".jpg", ".jpeg", ".webp"}


def shots(limit: int = 24) -> list[Path]:
    """The newest screenshots first."""
    found: dict[str, Path] = {}
    for d in SHOT_DIRS:
        if d.is_dir():
            for f in d.iterdir():
                if f.suffix.lower() in SHOT_EXT and f.is_file():
                    found.setdefault(f.name, f)
    return sorted(found.values(), key=lambda f: -f.stat().st_mtime)[:limit]


@skill("pc.shots", title={"ru": "Галерея скриншотов"},
       patterns={"ru": [r"^(?:джарвис )?(?:покажи|открой) (?:галерею |все |мои )?(?:скриншот\w*|скрины|снимки экрана)$",
                        r"^(?:джарвис )?галерея скриншотов$", r"^(?:джарвис )?сколько (?:у меня )?скриншотов$"]},
       examples={"ru": ["Галерея скриншотов", "Сколько у меня скриншотов"]}, priority=6)
def shots_skill(ctx: Ctx) -> str:
    items = shots(10_000)
    if not items:
        return "Скриншотов не нашёл. Скажите «сделай скриншот»."
    if "сколько" not in ctx.norm:
        os.startfile(str(items[0].parent))
    return f"Скриншотов: {len(items)}. Последний — {time.strftime('%d.%m %H:%M', time.localtime(items[0].stat().st_mtime))}. Они есть и в виджете «Скриншоты»."


# ------------------------------------------------------------------ the window's widgets

@core.api_route("GET", "/api/plus")
async def api_plus(r):
    from aiohttp import web
    return web.json_response({
        "shots": [{"name": f.name, "time": int(f.stat().st_mtime)} for f in shots(12)],
        "clip": [_short(t, 80) for t in CLIP["items"][:6]],
        "disk": DISK["result"], "disk_busy": DISK["busy"],
        "fx": core.setting("ui", "fx", "") or "", "opacity": int(core.setting("ui", "opacity", 100) or 100)})


@core.api_route("GET", "/api/shots/{name}")
async def api_shot(r):
    from aiohttp import web
    name = Path(r.match_info["name"]).name
    f = next((x for x in shots(200) if x.name == name), None)
    if not f:
        raise web.HTTPNotFound()
    return web.FileResponse(f, headers={"Cache-Control": "max-age=3600"})


@core.api_route("POST", "/api/plus")
async def api_plus_act(r):
    import asyncio

    from aiohttp import web
    body = await r.json()
    kind = body.get("kind")
    if kind == "shot_open":
        f = next((x for x in shots(200) if x.name == Path(str(body.get("name", ""))).name), None)
        if f:
            os.startfile(str(f))
    elif kind == "shots_folder":
        items = shots(1)
        os.startfile(str(items[0].parent if items else SHOT_DIRS[0]))
    elif kind == "clip_copy":
        i = int(body.get("i", 0))
        if 0 <= i < len(CLIP["items"]):
            clip_set(CLIP["items"][i])
    elif kind == "clip_clear":
        CLIP["items"] = []
    elif kind == "disk_scan" and not DISK["busy"]:
        DISK.update(busy=True, at=0.0)
        try:
            await asyncio.to_thread(analyze)
        finally:
            DISK["busy"] = False
    elif kind == "open_path":
        known = {x["path"] for x in (DISK["result"] or {}).get("folders", []) + (DISK["result"] or {}).get("caches", [])}
        if body.get("path") in known:
            subprocess.Popen(["explorer", body["path"]])
    return web.json_response({"ok": True})


core._LONG_OK.update({"pc.disk_usage"})
