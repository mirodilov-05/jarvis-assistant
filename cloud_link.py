"""Связь ноутбука с облачным Джарвисом на Vercel (папка vercel/).

Когда в настройках задан адрес облака ([cloud_bot] url = "https://….vercel.app"):
  • бот получает сообщения через облако (вебхук), а не опросом Telegram с ноутбука — поэтому отвечает 24/7;
  • ноутбук каждые 2 минуты сообщает облаку адрес своего туннеля и забирает команды, пришедшие, пока он был
    выключен; облако пересылает новые сообщения сразу на ноутбук (/cloud/update мини-приложения);
  • кнопка мини-приложения в боте ведёт на постоянный адрес облака /app.
Подписи — HMAC от ключа, выведенного из токена бота (та же схема, что в vercel/api/_jarvis.py).
Адрес облака пустой — всё как раньше: ноутбук сам опрашивает Telegram.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import logging
import socket
import threading
import time
from collections import deque

import core

log = logging.getLogger("cloud_link")
HELLO_EVERY = 120
MAX_SKEW = 300
STATE: dict = {"online": False, "error": "", "seen": 0.0, "forwarded": 0, "queued_taken": 0, "webhook": False}
_seen_updates: deque = deque(maxlen=300)
_seen_lock = threading.Lock()
_wake = threading.Event()


def url() -> str:
    u = str(core.setting("cloud_bot", "url", "") or "").strip().rstrip("/")
    return u if u.startswith("https://") else ""


def active() -> bool:
    return bool(url())


def _bot():
    import remote_bot
    return remote_bot


def _derive(label: str, tok: str) -> str:
    return hmac.new(tok.encode(), label.encode(), hashlib.sha256).hexdigest()


def siri_key(tok: str) -> str:
    """Тот же ключ Siri, что в облаке (vercel/api/_jarvis.siri_key)."""
    return _derive("jarvis-siri", tok)[:32]


def webhook_secret(tok: str) -> str:
    return _derive("jarvis-webhook", tok)[:48]


def sign(body: bytes, ts: str, tok: str) -> str:
    return hmac.new(_derive("jarvis-agent", tok).encode(), ts.encode() + b"." + body, hashlib.sha256).hexdigest()


def verify(body: bytes, ts: str, sig: str, tok: str, now: float | None = None) -> bool:
    try:
        if abs((now if now is not None else time.time()) - int(ts)) > MAX_SKEW:
            return False
    except (TypeError, ValueError):
        return False
    return bool(sig and tok) and hmac.compare_digest(sign(body, ts, tok), sig)


def first_time(update: dict) -> bool:
    """Telegram повторяет вебхук, облако может переслать то же из очереди — один update выполняется один раз."""
    uid = update.get("update_id")
    if uid is None:
        return True
    with _seen_lock:
        if uid in _seen_updates:
            return False
        _seen_updates.append(uid)
        return True


def tunnel_url() -> str:
    import sys
    mini = sys.modules.get("jarvis_plugin_tg_miniapp")
    return (mini.STATE.get("url") or "") if mini else ""


def hello(http=None) -> list[dict]:
    """Пульс: адрес туннеля -> облако; в ответ — сообщения, пришедшие, пока ноутбука не было."""
    import requests
    tok = _bot().token()
    body = json.dumps({"action": "hello", "url": tunnel_url(), "name": socket.gethostname()[:40]}).encode()
    ts = str(int(time.time()))
    r = (http or requests).post(url() + "/api/agent", data=body, timeout=20,
                                headers={"Content-Type": "application/json", "X-Jarvis-Ts": ts, "X-Jarvis-Sig": sign(body, ts, tok)})
    if r.status_code != 200:
        raise RuntimeError(f"облако ответило {r.status_code}")
    d = r.json()
    STATE.update(online=True, error="", seen=time.time())
    return list(d.get("queue") or [])


def set_webhook() -> None:
    bot = _bot()
    bot.call("setWebhook", url=url() + "/api/telegram", secret_token=webhook_secret(bot.token()),
             allowed_updates=["message", "callback_query"], max_connections=5)
    STATE["webhook"] = True
    log.info("Telegram bot: messages now come through the cloud (%s)", url())


def poke() -> None:
    """Адрес туннеля поменялся — сообщить облаку сразу, не ждать 2 минуты."""
    _wake.set()


def run(dispatch, stop: threading.Event) -> None:
    """Вместо опроса Telegram: вебхук в облаке + пульс. Падения сети не роняют цикл."""
    try:
        import sys
        mini = sys.modules.get("jarvis_plugin_tg_miniapp")
        if mini:                                          # облако достаёт ноутбук через туннель мини-приложения
            threading.Thread(target=mini.start, name="miniapp-for-cloud", daemon=True).start()
        set_webhook()
    except Exception as e:  # noqa: BLE001
        STATE["error"] = f"вебхук не поставился: {str(e)[:150]}"
        log.warning("cloud bot: %s", STATE["error"])
    pause = 5
    while not stop.is_set():
        try:
            if not STATE["webhook"]:
                set_webhook()
            for u in hello():
                if first_time(u):
                    STATE["queued_taken"] += 1
                    dispatch(u)
            pause = HELLO_EVERY
        except Exception as e:  # noqa: BLE001
            STATE.update(online=False, error=str(e)[:200])
            log.warning("cloud bot: %s", STATE["error"])
            pause = min(max(pause * 2, 10), HELLO_EVERY)
        if stop.is_set():
            break
        _wake.wait(pause)
        _wake.clear()


def leave_cloud() -> None:
    """Адрес облака убрали: вебхук снимается, иначе опрос Telegram с ноутбука получит 409."""
    try:
        _bot().call("deleteWebhook")
    except Exception:  # noqa: BLE001
        log.exception("deleteWebhook")
    STATE.update(webhook=False, online=False)


def status() -> dict:
    return {"url": url(), **STATE}
