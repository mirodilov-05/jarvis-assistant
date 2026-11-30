"""Notes with photos, and pictures from the clipboard into the gallery.

«Сохрани скриншот в заметки» — the screen goes into a new note. «Сохрани картинку из буфера в заметки» / «… в галерею».
In the window: the «Заметки» widget (Ctrl+V a picture into its box) and the «Скриншоты» widget (Ctrl+V anywhere on the
home screen saves the picture into the gallery). Photos of notes live in data/media/notes, the note keeps «[фото: …]».
"""
from __future__ import annotations

import base64
import ctypes
import re
import sys
import time
from ctypes import wintypes
from pathlib import Path

import numpy as np

import core
from core import Ctx, skill

PHOTOS = core.DATA / "media" / "notes"
PHOTO_TAG = re.compile(r"\s*\[фото: ([\w.-]+\.png)\]")
CF_DIB = 8
IS_WIN = hasattr(ctypes, "windll")
_u32, _k32 = (ctypes.windll.user32, ctypes.windll.kernel32) if IS_WIN else (None, None)
if IS_WIN:
    _u32.GetClipboardData.restype = wintypes.HANDLE
    _k32.GlobalLock.restype = ctypes.c_void_p
    _k32.GlobalLock.argtypes = [wintypes.HGLOBAL]
    _k32.GlobalSize.restype = ctypes.c_size_t
    _k32.GlobalSize.argtypes = [wintypes.HGLOBAL]


def notes():
    return sys.modules.get("jarvis_plugin_notes")


def gallery_dir() -> Path:
    pc = sys.modules.get("jarvis_plugin_pc_plus")
    base = next((d for d in (pc.SHOT_DIRS[:-1] if pc else []) if d.is_dir()), None)     # not the bare Pictures folder
    d = base or (Path.home() / "Pictures" / "Screenshots")
    d.mkdir(parents=True, exist_ok=True)
    return d


def clipboard_png() -> bytes | None:
    """A picture in the clipboard (CF_DIB, 24 or 32 bit) as PNG, or None."""
    if not IS_WIN:            # не Windows: картинки в буфере не читаем
        return None
    if not _u32.OpenClipboard(None):
        return None
    try:
        h = _u32.GetClipboardData(CF_DIB)
        if not h:
            return None
        p, size = _k32.GlobalLock(h), _k32.GlobalSize(h)
        try:
            raw = ctypes.string_at(p, size)
        finally:
            _k32.GlobalUnlock(h)
    finally:
        _u32.CloseClipboard()
    return parse_dib(raw)


def parse_dib(raw: bytes) -> bytes | None:
    """A Windows DIB (header + pixels) as PNG."""
    import vision
    hsize, w, hgt, _planes, bits, comp = np.frombuffer(raw[:20], dtype="<i4, <i4, <i4, <u2, <u2, <u4")[0]
    if bits not in (24, 32) or comp not in (0, 3):
        return None
    off = int(hsize) + (12 if comp == 3 and hsize == 40 else 0)
    stride = ((w * bits // 8) + 3) & ~3
    data = np.frombuffer(raw[off:off + stride * abs(hgt)], dtype=np.uint8).reshape(abs(hgt), stride)
    img = data[:, :w * bits // 8].reshape(abs(hgt), w, bits // 8)[:, :, 2::-1]      # BGR(A) -> RGB
    if hgt > 0:
        img = img[::-1]                       # bottom-up rows
    return vision.png(np.ascontiguousarray(img))


def screen_png() -> bytes:
    import remote_bot
    return remote_bot._screen_png()


def add_photo_note(png: bytes, text: str = "") -> str:
    PHOTOS.mkdir(parents=True, exist_ok=True)
    name = time.strftime("%Y%m%d-%H%M%S") + f"-{int(time.time() * 1000) % 1000:03d}.png"
    (PHOTOS / name).write_bytes(png)
    n = notes()
    n.add_note(f"{(text or 'Фото').strip()} [фото: {name}]")
    return name


def save_to_gallery(png: bytes) -> Path:
    f = gallery_dir() / f"Джарвис {time.strftime('%Y-%m-%d %H-%M-%S')}.png"
    f.write_bytes(png)
    return f


@skill("notes.photo", title={"ru": "Заметка с фото: скриншот или картинка из буфера"},
       patterns={"ru": [r"^(?:джарвис )?(?:сохрани|запиши|добавь|сделай) (?P<what>скриншот|снимок экрана|экран|картинку из буфера|картинку|фото из буфера|фото) в заметк\w*(?: (?P<t>.+))?$"]},
       examples={"ru": ["Сохрани скриншот в заметки", "Сохрани картинку из буфера в заметки"]}, priority=4)
def notes_photo(ctx: Ctx) -> str:
    what = ctx.match.group("what")
    png = clipboard_png() if ("буфер" in what or what in ("картинку", "фото")) else screen_png()
    if not png:
        return "В буфере нет картинки. Скопируйте её и повторите."
    add_photo_note(png, ctx.match.group("t") or ("Скриншот" if "буфер" not in what else "Картинка"))
    return "Сохранил в заметки с фото."


@skill("shots.paste", title={"ru": "Картинку из буфера — в галерею скриншотов"},
       patterns={"ru": [r"^(?:джарвис )?(?:сохрани|положи|добавь) (?:картинку|фото|изображение)(?: из буфера)? в галерею$"]},
       examples={"ru": ["Сохрани картинку из буфера в галерею"]}, priority=4)
def shots_paste(ctx: Ctx) -> str:
    png = clipboard_png()
    if not png:
        return "В буфере нет картинки."
    f = save_to_gallery(png)
    return f"Сохранил в галерею: {f.name}."


def note_items() -> list[dict]:
    n = notes()
    out = []
    for i, x in enumerate(n.all_notes() if n else []):
        photos = PHOTO_TAG.findall(x["text"])
        out.append({"i": i, "time": x["time"], "text": PHOTO_TAG.sub("", x["text"]).strip(), "photos": photos})
    return out


def _png_from_data_url(s: str) -> bytes:
    m = re.match(r"^data:image/png;base64,(.+)$", s or "", re.S)
    if not m:
        raise ValueError("нужна картинка PNG")
    data = base64.b64decode(m.group(1))
    if not data.startswith(b"\x89PNG") or len(data) > 15 * 2 ** 20:
        raise ValueError("картинка не PNG или больше 15 МБ")
    return data


@core.api_route("GET", "/api/notes/list")
async def api_notes(_r):
    from aiohttp import web
    return web.json_response({"items": note_items()[::-1][:50]})


@core.api_route("POST", "/api/notes/photo")
async def api_note_photo(r):
    from aiohttp import web
    body = await r.json()
    try:
        png = _png_from_data_url(body.get("image", ""))
    except ValueError as e:
        raise web.HTTPBadRequest(text=str(e))
    name = add_photo_note(png, str(body.get("text", ""))[:500])
    return web.json_response({"ok": True, "name": name})


@core.api_route("GET", "/api/notes/img/{name}")
async def api_note_img(r):
    from aiohttp import web
    name = Path(r.match_info["name"]).name
    f = PHOTOS / name
    if not re.fullmatch(r"[\w.-]+\.png", name) or not f.is_file():
        raise web.HTTPNotFound()
    return web.FileResponse(f)


@core.api_route("POST", "/api/shots")
async def api_shot_paste(r):
    from aiohttp import web
    body = await r.json()
    try:
        png = _png_from_data_url(body.get("image", ""))
    except ValueError as e:
        raise web.HTTPBadRequest(text=str(e))
    f = save_to_gallery(png)
    return web.json_response({"ok": True, "name": f.name})
