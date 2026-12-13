"""Telegram Mini App: Jarvis inside Telegram (the «Джарвис» menu button of your bot, or /app).

Safety first:
  • the Mini App has its OWN tiny server (127.0.0.1:50786) with only its own routes: the main Jarvis server
    (/api/command, keys, settings…) is never exposed to the internet;
  • every request carries Telegram's signed initData; it is checked with HMAC-SHA256 against your bot token
    (https://core.telegram.org/bots/webapps#validating-data-received-via-the-mini-app), must be fresh (24 h)
    and must come from the bot's owner (remote.owner_id). Anyone else gets 403;
  • approvals are shown first and run only after your confirmation in Telegram, like in the window.

Telegram opens Mini Apps only over HTTPS. Two ways:
  • [miniapp] url = "https://your-domain/…" in config — your own HTTPS address that proxies to port 50786;
  • otherwise a Cloudflare quick tunnel (tools/cloudflared.exe, downloaded when you switch the Mini App on in
    «Подключения»). Its address changes on every start; Jarvis updates the bot's menu button each time.
Off by default: nothing is opened to the internet until the owner switches it on.
"""
from __future__ import annotations

import asyncio
import hashlib
import hmac
import json
import re
import subprocess
import sys
import threading
import time
import urllib.parse
from pathlib import Path

import core

PORT = 50786
WEB = core.BASE / "web" / "tg"
SPHERE = core.BASE / "web" / "v2" / "sphere.js"
TOOLS = core.BASE / "tools"
CLOUDFLARED = TOOLS / "cloudflared.exe"
CF_DOWNLOAD = "https://github.com/cloudflare/cloudflared/releases/latest/download/cloudflared-windows-amd64.exe"
MAX_AGE = 24 * 3600
_URL_RX = re.compile(r"https://[a-z0-9-]+\.trycloudflare\.com")

STATE: dict = {"server": False, "url": "", "tunnel": None, "error": "", "busy": False, "loop": None}
_lock = threading.Lock()


def enabled() -> bool:
    return bool(core.setting("miniapp", "enabled", False))


def manual_url() -> str:
    u = str(core.setting("miniapp", "url", "") or "").strip()
    return u if u.startswith("https://") else ""


def _bot():
    import remote_bot
    return remote_bot


# ---------------------------------------------------------------------------
# Telegram initData check
# ---------------------------------------------------------------------------

def check_init_data(init_data: str, bot_token: str, owner: int, now: float | None = None) -> tuple[bool, str, dict]:
    """(ok?, why not, user). Only the owner, only a fresh and correctly signed initData."""
    if not init_data or not bot_token or not owner:
        return False, "not configured", {}
    data = dict(urllib.parse.parse_qsl(init_data, keep_blank_values=True))
    got = data.pop("hash", "")
    if not got:
        return False, "no hash", {}
    check = "\n".join(f"{k}={v}" for k, v in sorted(data.items()))
    secret = hmac.new(b"WebAppData", bot_token.encode(), hashlib.sha256).digest()
    if not hmac.compare_digest(hmac.new(secret, check.encode(), hashlib.sha256).hexdigest(), got):
        return False, "bad signature", {}
    try:
        age = (now if now is not None else time.time()) - int(data.get("auth_date", "0"))
    except ValueError:
        return False, "bad date", {}
    if age > MAX_AGE or age < -300:
        return False, "expired", {}
    try:
        user = json.loads(data.get("user") or "{}")
    except json.JSONDecodeError:
        user = {}
    if int(user.get("id") or 0) != int(owner):
        return False, "not owner", user
    return True, "", user


# ---------------------------------------------------------------------------
# What the Mini App shows and does (only these)
# ---------------------------------------------------------------------------

def _ws():
    return sys.modules.get("jarvis_plugin_workspace_api")


def home() -> dict:
    ws = _ws()
    h = ws.home() if ws else {}
    out = {"greeting": h.get("greeting", "Джарвис"), "date_text": h.get("date_text", ""),
           "attention": [{k: i.get(k) for k in ("key", "title", "level", "reason", "due_text", "source", "kind", "ref", "action")}
                         for i in (h.get("attention") or [])[:8]],
           "tasks": [{k: t.get(k) for k in ("id", "text", "due_text", "level")} for t in ((h.get("tasks") or {}).get("mine") or [])[:10]],
           "today": [{k: e.get(k) for k in ("title", "start", "all_day", "source")} for e in ((h.get("schedule") or {}).get("items") or [])[:8]],
           "calendar": bool((h.get("schedule") or {}).get("calendar_connected")),
           "approvals": []}
    try:
        import approvals
        out["approvals"] = [{"n": a["n"], "title": a.get("title", ""), "kind": a.get("kind_title") or a.get("kind", "")}
                            for a in approvals.pending()][:10]
    except Exception:  # noqa: BLE001
        core.log.exception("miniapp approvals")
    return out


def command(text: str) -> str:
    core.emit({"type": "message", "role": "user", "text": "📱 " + text, "lang": "ru", "source": "мини-приложение"})
    reply = core.process(text, "ru", "телеграм") or "Готово."
    core.emit({"type": "message", "role": "jarvis", "text": reply, "lang": "ru", "source": "мини-приложение"})
    return reply


def task_done(tid: str) -> bool:
    tasks = sys.modules.get("jarvis_plugin_tasks")
    return bool(tasks and tasks.update_task(tid, done=True))


def approval(n: int, action: str) -> tuple[bool, str]:
    import approvals
    if action == "show":
        text = approvals.show(n)
        return text is not None, text or "Такого одобрения нет."
    approvals.show(n)                      # the preview was on the screen next to the button
    if action == "approve":
        return approvals.approve(n, by="владелец (Telegram)")
    if action == "reject":
        return approvals.reject(n, by="владелец (Telegram)")
    return False, "Неизвестное действие."


# ---------------------------------------------------------------------------
# «Ноутбук»: экран, состояние и быстрые команды (как сидеть за ноутбуком, только с телефона)
# ---------------------------------------------------------------------------

SCREEN_SIDE = 1000           # картинка экрана для телефона: ~1000 px по длинной стороне
# Кнопки — обычные команды Джарвиса (те же навыки, что и голосом). confirm — спросить перед выполнением.
QUICK: list[dict] = [
    {"group": "Звук", "items": [
        {"t": "Громче", "cmd": "сделай громче", "i": "🔊"}, {"t": "Тише", "cmd": "сделай тише", "i": "🔉"},
        {"t": "Без звука", "cmd": "выключи звук", "i": "🔇"}, {"t": "Громкость 30", "cmd": "громкость 30", "i": "🎚"}]},
    {"group": "Музыка и видео", "items": [
        {"t": "Пауза / играть", "cmd": "пауза", "i": "⏯"}, {"t": "Следующий", "cmd": "следующий трек", "i": "⏭"}]},
    {"group": "Окна", "items": [
        {"t": "Свернуть всё", "cmd": "сверни все окна", "i": "🗕"}, {"t": "Закрыть окно", "cmd": "закрой окно", "i": "✖", "confirm": True},
        {"t": "Что на экране?", "cmd": "что на экране", "i": "👁"}, {"t": "Скриншот в папку", "cmd": "сделай скриншот", "i": "📸"}]},
    {"group": "Открыть", "items": [
        {"t": "YouTube", "cmd": "открой ютуб", "i": "▶"}, {"t": "Telegram", "cmd": "открой телеграм", "i": "✈"},
        {"t": "Браузер", "cmd": "открой браузер", "i": "🌐"}]},
    {"group": "Компьютер", "items": [
        {"t": "Заблокировать", "cmd": "заблокируй компьютер", "i": "🔒", "confirm": True},
        {"t": "Заряд", "cmd": "сколько заряда", "i": "🔋"},
        {"t": "Джарвис, спи", "cmd": "спи", "i": "🌙"}, {"t": "Джарвис, проснись", "cmd": "просыпайся", "i": "☀"},
        {"t": "Перезагрузить", "cmd": "перезагрузи компьютер", "i": "🔄", "confirm": True},
        {"t": "Выключить", "cmd": "выключи компьютер", "i": "⏻", "confirm": True},
        {"t": "Отменить выключение", "cmd": "отмени выключение", "i": "↩"}]},
]


def quick() -> dict:
    """Кнопки + ваши частые фразы из истории (их Джарвис уже выполнял)."""
    frequent: list[str] = []
    ui = sys.modules.get("jarvis_plugin_ui_v2")
    try:
        if ui:
            frequent = list(ui.stats(core.read_history(3000)).get("frequent") or [])
    except Exception:  # noqa: BLE001
        core.log.exception("miniapp frequent")
    return {"groups": QUICK, "frequent": frequent[:6]}


def _grab_screen() -> tuple[int, int, bytes]:
    """Весь основной экран, BGRA-байты (тот же способ, что у vision)."""
    import ctypes
    import vision
    user32, gdi32 = vision.user32, vision.gdi32
    old = user32.SetThreadDpiAwarenessContext(ctypes.c_void_p(-4))
    try:
        w, h = user32.GetSystemMetrics(0), user32.GetSystemMetrics(1)
        src = user32.GetDC(0)
        mem = gdi32.CreateCompatibleDC(src)
        bmp = gdi32.CreateCompatibleBitmap(src, w, h)
        gdi32.SelectObject(mem, bmp)
        gdi32.BitBlt(mem, 0, 0, w, h, src, 0, 0, 0x00CC0020 | 0x40000000)
        bih = vision._BIH(biSize=ctypes.sizeof(vision._BIH), biWidth=w, biHeight=-h, biPlanes=1, biBitCount=32)
        buf = ctypes.create_string_buffer(w * h * 4)
        gdi32.GetDIBits(mem, bmp, 0, h, buf, ctypes.byref(bih), 0)
        gdi32.DeleteObject(bmp)
        gdi32.DeleteDC(mem)
        user32.ReleaseDC(0, src)
    finally:
        user32.SetThreadDpiAwarenessContext(ctypes.c_void_p(old) if old else ctypes.c_void_p(-1))
    return w, h, buf.raw


def screen() -> tuple[bytes | None, str]:
    """(PNG экрана, почему не показан). Окна под запретом приватности («пароль», банк…) не показываются."""
    import screen_privacy
    ok, why = screen_privacy.check(*screen_privacy.foreground())
    if not ok:
        return None, why
    import numpy as np
    import vision
    w, h, raw = _grab_screen()
    img = np.frombuffer(raw, dtype=np.uint8).reshape(h, w, 4)[:, :, 2::-1]
    return vision.png(vision.shrink(img, SCREEN_SIDE)), ""


def pc() -> dict:
    """Короткое состояние ноутбука для шапки «Ноутбук»."""
    out: dict = {"window": "", "battery": None, "plugged": None, "cpu": None, "ram": None,
                 "game": bool(core.CONFIG.get("_game_mode")), "asleep": bool(core.CONFIG.get("_asleep"))}
    try:
        import psutil
        b = psutil.sensors_battery()
        if b:
            out["battery"], out["plugged"] = int(b.percent), bool(b.power_plugged)
        out["cpu"] = round(psutil.cpu_percent(interval=0.2))
        out["ram"] = round(psutil.virtual_memory().percent)
    except Exception:  # noqa: BLE001
        core.log.exception("miniapp pc state")
    try:
        import screen_privacy
        title, exe = screen_privacy.foreground()
        ok, _why = screen_privacy.check(title, exe)
        out["window"] = (title or exe or "")[:80] if ok else "скрыто настройками приватности"
    except Exception:  # noqa: BLE001
        pass
    return out


# ---------------------------------------------------------------------------
# Удалённое управление: мышь и клавиатура по картинке экрана, файлы ноутбука.
# Только владелец (подпись Telegram), каждое действие — в журнал (набранный текст в журнал не пишется).
# ---------------------------------------------------------------------------

KEYS = {"enter", "esc", "tab", "backspace", "delete", "space", "up", "down", "left", "right", "home", "end",
        "page up", "page down", "windows", "alt+tab", "alt+f4", "ctrl+c", "ctrl+v", "ctrl+x", "ctrl+z", "ctrl+a",
        "ctrl+s", "ctrl+f", "ctrl+w", "ctrl+t", "ctrl+shift+t", "ctrl+l", "f5", "f11", "windows+d", "windows+e",
        "volume up", "volume down", "volume mute", "play/pause media"}
MAX_TYPE = 2000
UPLOAD_MAX = 45 * 2**20                   # загрузка с телефона на ноутбук
SEND_MAX = 49 * 2**20                     # Bot API отдаёт файлы до 50 МБ


def remote_on() -> bool:
    """Выключатель удалённого управления: [miniapp] remote_control = false — только смотреть экран."""
    return bool(core.setting("miniapp", "remote_control", True))


def _screen_px(x: float, y: float) -> tuple[int, int]:
    import vision
    u = vision.user32
    w, h = u.GetSystemMetrics(0), u.GetSystemMetrics(1)
    return int(min(max(x, 0.0), 1.0) * (w - 1)), int(min(max(y, 0.0), 1.0) * (h - 1))


def _mouse(x: float, y: float, kind: str, dy: int = 0) -> None:
    import ctypes
    import vision
    u = vision.user32
    old = u.SetThreadDpiAwarenessContext(ctypes.c_void_p(-4))   # те же пиксели, что на снимке экрана
    try:
        px, py = _screen_px(x, y)
        u.SetCursorPos(px, py)
        if kind == "scroll":
            u.mouse_event(0x0800, 0, 0, ctypes.c_uint32(int(dy) * 120).value, 0)   # MOUSEEVENTF_WHEEL
            return
        down, up = (0x0008, 0x0010) if kind == "rclick" else (0x0002, 0x0004)
        for _ in range(2 if kind == "dblclick" else 1):
            u.mouse_event(down, 0, 0, 0, 0)
            u.mouse_event(up, 0, 0, 0, 0)
            time.sleep(0.05)
    finally:
        u.SetThreadDpiAwarenessContext(ctypes.c_void_p(old) if old else ctypes.c_void_p(-1))


def control(body: dict) -> tuple[bool, str]:
    """Одно действие мышью или клавиатурой. -> (ok, пояснение)."""
    if not remote_on():
        return False, "Удалённое управление выключено в настройках."
    action = str(body.get("action", ""))
    try:
        if action in ("click", "dblclick", "rclick", "move", "scroll"):
            x, y = float(body.get("x", -1)), float(body.get("y", -1))
            if not (0 <= x <= 1 and 0 <= y <= 1):
                return False, "Нет точки на экране."
            dy = max(-15, min(15, int(body.get("dy", 0) or 0)))
            if action == "scroll" and not dy:
                return False, "Куда прокручивать?"
            _mouse(x, y, action, dy)
            core.log.info("Mini App control: %s at %.3f,%.3f%s", action, x, y, f" dy={dy}" if dy else "")
            return True, ""
        import keyboard
        if action == "type":
            text = str(body.get("text", ""))[:MAX_TYPE]
            if not text:
                return False, "Пустой текст."
            keyboard.write(text, delay=0.005)
            if body.get("enter"):
                keyboard.send("enter")
            core.log.info("Mini App control: typed %d chars%s", len(text), " + enter" if body.get("enter") else "")
            return True, ""
        if action == "key":
            key = str(body.get("key", "")).lower()
            if key not in KEYS:
                return False, "Такую клавишу не нажимаю."
            keyboard.send(key)
            core.log.info("Mini App control: key %s", key)
            return True, ""
    except Exception as e:  # noqa: BLE001
        core.log.exception("Mini App control")
        return False, f"Не получилось: {e.__class__.__name__}"
    return False, "Неизвестное действие."


# --- файлы ---

def roots() -> list[dict]:
    import os
    import string
    home = Path.home()
    out = [{"name": n, "path": str(home / d)} for n, d in (("Рабочий стол", "Desktop"), ("Документы", "Documents"),
                                                           ("Загрузки", "Downloads"), ("Изображения", "Pictures"),
                                                           ("Видео", "Videos"), ("Музыка", "Music"))] \
        + [{"name": "Папка пользователя", "path": str(home)}]
    for letter in string.ascii_uppercase:
        if os.path.exists(f"{letter}:\\"):
            out.append({"name": f"Диск {letter}:", "path": f"{letter}:\\"})
    return [r for r in out if Path(r["path"]).exists()]


def _path(raw: str) -> Path:
    p = Path(str(raw or "")).expanduser()
    if not p.is_absolute():
        raise ValueError("нужен полный путь")
    return p.resolve()


def list_dir(raw: str) -> dict:
    p = _path(raw)
    if not p.is_dir():
        raise ValueError("это не папка")
    items = []
    try:
        entries = list(p.iterdir())
    except PermissionError:
        raise ValueError("Windows не пускает в эту папку")
    for e in entries:
        try:
            st = e.stat()
            is_dir = e.is_dir()
        except OSError:
            continue
        if e.name.startswith(("$", "~$")) or e.name in ("desktop.ini", "Thumbs.db"):
            continue
        items.append({"name": e.name, "path": str(e), "dir": is_dir, "size": 0 if is_dir else st.st_size,
                      "mtime": int(st.st_mtime)})
    items.sort(key=lambda i: (not i["dir"], i["name"].lower()))
    parent = str(p.parent) if p.parent != p else ""
    return {"path": str(p), "parent": parent, "items": items[:500], "more": max(0, len(items) - 500)}


def file_action(raw: str, action: str) -> tuple[bool, str]:
    p = _path(raw)
    if not p.is_file():
        return False, "Файл не найден."
    if action == "send":
        if p.stat().st_size > SEND_MAX:
            return False, "Больше 50 МБ — Telegram такие файлы от ботов не принимает."
        bot = _bot()
        bot.call("sendDocument", http_timeout=180, files={"document": (p.name, p.read_bytes())},
                 chat_id=bot.owner_id(), caption=f"{p.name}\n{p.parent}"[:1000])
        core.log.info("Mini App: sent a file to the owner (%d bytes)", p.stat().st_size)
        return True, "Отправил в чат с ботом."
    if action == "open":
        if not remote_on():
            return False, "Удалённое управление выключено в настройках."
        import os
        os.startfile(str(p))                 # noqa: S606 — владелец сам выбрал файл на своём ноутбуке
        core.log.info("Mini App: opened a file on the laptop")
        return True, "Открыл на ноутбуке."
    return False, "Неизвестное действие."


def save_upload(folder: str, name: str, data: bytes) -> str:
    """Файл с телефона — в выбранную папку (или Загрузки\\Jarvis); существующий не перезаписывается."""
    if not remote_on():
        raise ValueError("удалённое управление выключено")
    if len(data) > UPLOAD_MAX:
        raise ValueError("слишком большой файл (больше 45 МБ)")
    base = _path(folder) if folder else Path.home() / "Downloads" / "Jarvis"
    base.mkdir(parents=True, exist_ok=True)
    clean = re.sub(r'[\\/:*?"<>|\x00-\x1f]', "_", Path(name or "файл").name).strip(" .") or "файл"
    target = base / clean
    stem, suf, n = target.stem, target.suffix, 1
    while target.exists():
        n += 1
        target = base / f"{stem} ({n}){suf}"
    target.write_bytes(data)
    core.log.info("Mini App: saved an uploaded file (%d bytes)", len(data))
    return str(target)


# ---------------------------------------------------------------------------
# The Mini App's own server
# ---------------------------------------------------------------------------

def make_app():
    from aiohttp import web

    def _file(path, ctype):
        async def h(_r):
            if not path.exists():
                raise web.HTTPNotFound()
            return web.FileResponse(path, headers={"Cache-Control": "no-store", "Content-Type": ctype})
        return h

    @web.middleware
    async def auth(r, handler):
        if r.path.startswith("/api/"):
            bot = _bot()
            ok, why, _u = check_init_data(r.headers.get("X-Init-Data", ""), bot.token(), bot.owner_id())
            if not ok:
                core.log.warning("Mini App: refused (%s)", why)
                return web.json_response({"ok": False, "message": "Нет доступа" if why == "not owner" else "Откройте из Telegram"},
                                         status=403)
        resp = await handler(r)
        resp.headers["X-Content-Type-Options"] = "nosniff"
        resp.headers["Referrer-Policy"] = "no-referrer"
        return resp

    async def j_home(_r):
        return web.json_response(await asyncio.to_thread(home))

    async def j_command(r):
        body = await r.json()
        text = str(body.get("text", "")).strip()[:500]
        if not text:
            raise web.HTTPBadRequest()
        return web.json_response({"ok": True, "reply": await asyncio.to_thread(command, text)})

    async def j_task(r):
        body = await r.json()
        tid = str(body.get("id", ""))
        if not re.fullmatch(r"[\w-]{1,64}", tid):
            raise web.HTTPBadRequest()
        return web.json_response({"ok": await asyncio.to_thread(task_done, tid)})

    async def j_approval(r):
        body = await r.json()
        try:
            n, action = int(body.get("n")), str(body.get("action"))
        except (TypeError, ValueError):
            raise web.HTTPBadRequest()
        if action not in ("show", "approve", "reject"):
            raise web.HTTPBadRequest()
        ok, text = await asyncio.to_thread(approval, n, action)
        core.emit({"type": "j3"})
        return web.json_response({"ok": ok, "message": text})

    async def j_screen(_r):
        png, why = await asyncio.to_thread(screen)
        if png is None:
            return web.json_response({"ok": False, "message": why}, status=409)
        return web.Response(body=png, content_type="image/png", headers={"Cache-Control": "no-store"})

    async def j_pc(_r):
        return web.json_response(await asyncio.to_thread(pc))

    async def j_quick(_r):
        return web.json_response(await asyncio.to_thread(quick))

    async def j_control(r):
        body = await r.json()
        ok, why = await asyncio.to_thread(control, body if isinstance(body, dict) else {})
        return web.json_response({"ok": ok, "message": why}, status=200 if ok else 400)

    async def j_files(r):
        path = r.query.get("path", "")
        try:
            data = await asyncio.to_thread(list_dir, path) if path else {"path": "", "parent": "", "items": [], "roots": roots()}
        except (ValueError, OSError) as e:
            return web.json_response({"ok": False, "message": str(e)}, status=400)
        return web.json_response(data)

    async def j_file(r):
        body = await r.json()
        try:
            ok, msg = await asyncio.to_thread(file_action, str(body.get("path", "")), str(body.get("action", "")))
        except (ValueError, OSError) as e:
            ok, msg = False, str(e)
        except Exception as e:  # noqa: BLE001 — Telegram не принял файл и т.п.
            core.log.exception("Mini App file action")
            ok, msg = False, f"Не получилось: {str(e)[:120]}"
        return web.json_response({"ok": ok, "message": msg}, status=200 if ok else 400)

    async def j_upload(r):
        folder, name, data = "", "", b""
        reader = await r.multipart()
        async for part in reader:
            if part.name == "folder":
                folder = (await part.text())[:500]
            elif part.name == "file":
                name = part.filename or "файл"
                data = await part.read(decode=False)
        try:
            where = await asyncio.to_thread(save_upload, folder, name, data)
        except (ValueError, OSError) as e:
            return web.json_response({"ok": False, "message": str(e)}, status=400)
        return web.json_response({"ok": True, "message": f"Сохранил: {where}"})

    async def j_cloud_update(r):
        """Облако (vercel/) пересылает сообщение бота, пока ноутбук на связи. Подпись — от токена бота."""
        import cloud_link
        body = await r.read()
        bot = _bot()
        if not cloud_link.active() or not cloud_link.verify(body, r.headers.get("X-Jarvis-Ts", ""), r.headers.get("X-Jarvis-Sig", ""), bot.token()):
            return web.json_response({"ok": False}, status=401)
        try:
            update = json.loads(body)
        except ValueError:
            raise web.HTTPBadRequest()
        if cloud_link.first_time(update):
            cloud_link.STATE["forwarded"] += 1
            threading.Thread(target=bot.safe_dispatch, args=(update,), name="cloud-update", daemon=True).start()
        return web.json_response({"ok": True})

    async def j_cloud_siri(r):
        """Siri с iPhone через облако: фраза выполняется как обычная команда, ответ уходит обратно (Siri его произносит)."""
        import cloud_link
        body = await r.read()
        bot = _bot()
        if not cloud_link.active() or not cloud_link.verify(body, r.headers.get("X-Jarvis-Ts", ""), r.headers.get("X-Jarvis-Sig", ""), bot.token()):
            return web.json_response({"ok": False}, status=401)
        try:
            text = str(json.loads(body).get("text") or "").strip()[:1000]
        except ValueError:
            raise web.HTTPBadRequest()
        if not text:
            return web.json_response({"reply": "Скажите, что сделать."})
        try:
            reply = await asyncio.wait_for(asyncio.to_thread(core.process, text, "ru", "siri"), timeout=22)
        except asyncio.TimeoutError:
            reply = "Делаю, это займёт чуть больше времени — результат пришлю в Telegram."
        return web.json_response({"reply": core.strip_markup(reply) if hasattr(core, "strip_markup") else reply})

    app = web.Application(middlewares=[auth], client_max_size=UPLOAD_MAX + 1024 * 1024)
    app.router.add_get("/", _file(WEB / "index.html", "text/html; charset=utf-8"))
    app.router.add_get("/app.js", _file(WEB / "app.js", "text/javascript; charset=utf-8"))
    app.router.add_get("/app.css", _file(WEB / "app.css", "text/css; charset=utf-8"))
    app.router.add_get("/sphere.js", _file(SPHERE, "text/javascript; charset=utf-8"))
    app.router.add_get("/api/home", j_home)
    app.router.add_post("/api/command", j_command)
    app.router.add_post("/api/task", j_task)
    app.router.add_post("/api/approval", j_approval)
    app.router.add_get("/api/screen", j_screen)
    app.router.add_get("/api/pc", j_pc)
    app.router.add_get("/api/quick", j_quick)
    app.router.add_post("/api/control", j_control)
    app.router.add_get("/api/files", j_files)
    app.router.add_post("/api/file", j_file)
    app.router.add_post("/api/upload", j_upload)
    app.router.add_post("/cloud/update", j_cloud_update)
    app.router.add_post("/cloud/siri", j_cloud_siri)
    return app


def _serve() -> None:
    from aiohttp import web
    loop = asyncio.new_event_loop()
    asyncio.set_event_loop(loop)
    STATE["loop"] = loop
    runner = web.AppRunner(make_app())
    loop.run_until_complete(runner.setup())
    try:
        loop.run_until_complete(web.TCPSite(runner, "127.0.0.1", PORT).start())
    except OSError as e:
        STATE["error"] = f"порт {PORT} занят: {e}"
        STATE["server"] = False
        return
    STATE["server"] = True
    loop.run_forever()


# ---------------------------------------------------------------------------
# HTTPS address: your own or a Cloudflare quick tunnel
# ---------------------------------------------------------------------------

def install_cloudflared() -> None:
    """Official Cloudflare release from GitHub (only when the owner switches the Mini App on)."""
    import requests
    TOOLS.mkdir(exist_ok=True)
    part = CLOUDFLARED.with_suffix(".part")
    with requests.get(CF_DOWNLOAD, stream=True, timeout=60) as r:
        r.raise_for_status()
        with open(part, "wb") as f:
            for chunk in r.iter_content(1 << 20):
                f.write(chunk)
    if part.stat().st_size < 5_000_000:
        part.unlink(missing_ok=True)
        raise RuntimeError("скачался не тот файл")
    part.replace(CLOUDFLARED)


def _kill_stale_tunnels() -> int:
    """Закрыть cloudflared, оставшийся от прошлого запуска (Джарвиса закрыли — туннель продолжал висеть).
    Только наш exe из tools/, чужие cloudflared не трогаются."""
    n = 0
    try:
        import psutil
        mine = str(CLOUDFLARED.resolve()).lower()
        for proc in psutil.process_iter(["exe"]):
            if (proc.info.get("exe") or "").lower() == mine:
                proc.kill()
                n += 1
    except Exception:  # noqa: BLE001
        core.log.exception("stale cloudflared")
    if n:
        core.log.info("Mini App: closed %d leftover tunnel(s)", n)
    return n


def _tunnel() -> None:
    _kill_stale_tunnels()
    try:
        p = subprocess.Popen([str(CLOUDFLARED), "tunnel", "--no-autoupdate", "--url", f"http://127.0.0.1:{PORT}"],
                             stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, encoding="utf-8", errors="replace",
                             creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except OSError as e:
        STATE["error"] = f"cloudflared не запустился ({e}). Возможно, его заблокировал Windows (Smart App Control)."
        return
    STATE["tunnel"] = p
    for line in p.stdout:
        m = _URL_RX.search(line)
        if m and STATE["url"] != m.group(0):
            set_url(m.group(0))
    if STATE["tunnel"] is p:
        STATE["tunnel"], STATE["url"] = None, ""
        if enabled():
            STATE["error"] = "туннель закрылся — переключите мини-приложение ещё раз"


def set_url(url: str) -> None:
    STATE["url"], STATE["error"] = url, ""
    core.log.info("Mini App: %s", url)
    import cloud_link
    if cloud_link.active():
        cloud_link.poke()                       # облако узнаёт новый адрес туннеля сразу
    menu(url)
    core.emit({"type": "v3"})


def menu(url: str | None) -> None:
    """The bot's menu button opens the Mini App (or goes back to the command list)."""
    bot = _bot()
    if not bot.token():
        return
    try:
        import cloud_link
        if url and cloud_link.active():          # постоянный адрес облака: кнопка не меняется при каждом запуске
            fixed = cloud_link.url() + "/app"
            if STATE.get("menu") != fixed:
                bot.call("setChatMenuButton", menu_button={"type": "web_app", "text": "Джарвис", "web_app": {"url": fixed}})
                STATE["menu"] = fixed
            return
        if url:
            STATE["menu"] = url
            bot.call("setChatMenuButton", menu_button={"type": "web_app", "text": "Джарвис", "web_app": {"url": url}})
            if bot.owner_id():
                bot.call("sendMessage", chat_id=bot.owner_id(), text="Мини-приложение Джарвиса готово: кнопка «Джарвис» внизу чата.",
                         reply_markup={"inline_keyboard": [[{"text": "Открыть Джарвис", "web_app": {"url": url}}]]})
        else:
            bot.call("setChatMenuButton", menu_button={"type": "commands"})
    except Exception as e:  # noqa: BLE001
        STATE["error"] = f"Telegram: {str(e)[:120]}"


def start() -> None:
    """Server + HTTPS address. Safe to call again."""
    with _lock:
        if STATE["busy"]:
            return
        STATE["busy"] = True
    try:
        STATE["error"] = ""
        if not STATE["server"]:
            threading.Thread(target=_serve, name="miniapp-server", daemon=True).start()
            for _ in range(50):
                if STATE["server"] or STATE["error"]:
                    break
                time.sleep(0.1)
        if manual_url():
            set_url(manual_url())
        elif not STATE["tunnel"]:
            if not CLOUDFLARED.exists():
                try:
                    install_cloudflared()
                except Exception as e:  # noqa: BLE001
                    STATE["error"] = f"не скачался cloudflared: {str(e)[:120]}"
                    return
            threading.Thread(target=_tunnel, name="miniapp-tunnel", daemon=True).start()
    finally:
        STATE["busy"] = False


def stop() -> None:
    p, STATE["tunnel"] = STATE["tunnel"], None
    if p:
        p.terminate()
    STATE["url"] = ""
    menu(None)


def status() -> dict:
    bot = _bot()
    return {"enabled": enabled(), "url": STATE["url"], "server": STATE["server"], "busy": STATE["busy"],
            "tunnel": bool(STATE["tunnel"]), "manual": bool(manual_url()), "cloudflared": CLOUDFLARED.exists(),
            "error": STATE["error"], "bot": bool(bot.token()), "owner": bool(bot.owner_id())}


@core.on_start
def _autostart() -> None:
    if enabled():
        threading.Thread(target=start, name="miniapp-start", daemon=True).start()


@core.api_route("GET", "/api/miniapp")
async def api_status(_r):
    from aiohttp import web
    return web.json_response(status())


@core.api_route("POST", "/api/cloudbot")
async def api_cloudbot(r):
    """{url: "https://….vercel.app"} — бот через облако 24/7; пустой url — обратно опрос с ноутбука."""
    from aiohttp import web
    import cloud_link
    body = await r.json()
    u = str(body.get("url", "") or "").strip().rstrip("/")
    if u and not re.fullmatch(r"https://[a-z0-9.-]+\.[a-z]{2,}", u):
        return web.json_response({"ok": False, "message": "Нужен адрес вида https://имя.vercel.app"}, status=400)
    was = cloud_link.active()
    core.save_setting("cloud_bot", "url", u)
    bot = _bot()
    if was and not u:
        await asyncio.to_thread(cloud_link.leave_cloud)
    threading.Thread(target=bot.restart, name="bot-restart", daemon=True).start()
    return web.json_response({"ok": True, "message": "Бот теперь работает через облако." if u else "Бот снова работает с ноутбука.",
                              **cloud_link.status()})


@core.api_route("GET", "/api/cloudbot")
async def api_cloudbot_get(_r):
    from aiohttp import web
    import cloud_link
    return web.json_response(cloud_link.status())


@core.api_route("POST", "/api/miniapp")
async def api_set(r):
    from aiohttp import web
    body = await r.json()
    on = bool(body.get("enabled"))
    core.save_setting("miniapp", "enabled", on)
    if on:
        threading.Thread(target=start, name="miniapp-start", daemon=True).start()
        msg = "Включаю мини-приложение. Через полминуты в чате бота появится кнопка «Джарвис»."
    else:
        await asyncio.to_thread(stop)
        msg = "Мини-приложение выключено, из интернета к нему больше не попасть."
    return web.json_response({"ok": True, "message": msg, **status()})
