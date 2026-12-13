"""Общее для облачной части Джарвиса на Vercel (бесплатный тариф).

Как это работает:
  • Telegram шлёт каждое сообщение бота сюда (вебхук /api/telegram) — облако работает 24/7.
  • Ноутбук включён → сообщение сразу пересылается ему (через его туннель мини-приложения) и Джарвис на ноутбуке
    отвечает как раньше: команды, экран, файлы.
  • Ноутбук выключен → облако отвечает само через ИИ (Groq, запасной — Gemini); команды для компьютера
    («открой…», «громче»…) ставит в очередь, ноутбук заберёт их, когда включится.
  • /app — постоянная ссылка на мини-приложение (ведёт на ноутбук, пока он на связи).

Все секреты — только в переменных окружения Vercel (их вставляет владелец). Ключи подписи выводятся из токена бота,
поэтому отдельных паролей не нужно: их знают только Vercel и ноутбук. Нет сторонних библиотек — только stdlib.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import os
import re
import time
import urllib.error
import urllib.request
import uuid

ONLINE_SECS = 6 * 60            # ноутбук шлёт пульс каждые 2 минуты
QUEUE_MAX = 50
HISTORY = 12                    # реплики разговора без ноутбука, которые помнит облако
MAX_SKEW = 300                  # подпись запроса ноутбука действительна 5 минут

LAPTOP_CMD = re.compile(
    r"^\s*(?:джарвис[,\s]+)?(?:/screen|/file|открой|закрой|запусти|включи|выключи|перезагрузи|заблокируй|сверни|разверни|"
    r"сделай (?:громче|тише|скриншот)|громче|тише|звук|громкость|пауза|следующ|предыдущ|скриншот|покажи экран|что на экране|"
    r"напиши (?:здесь|тут|в )|напечатай|введи|нажми|кликни|скинь|пришли (?:файл|мне файл)|найди (?:файл|на компьютере|на ноуте)|"
    r"скачай|установи|удали|переименуй|перемести|скопируй|яркость)", re.I)


def env(*names: str, default: str = "") -> str:
    for n in names:
        v = (os.environ.get(n) or "").strip()
        if v:
            return v
    return default


def token() -> str:
    return env("TELEGRAM_BOT_TOKEN", "TG_TOKEN")


def owner() -> int:
    try:
        return int(env("OWNER_ID", "TG_OWNER_ID", default="0"))
    except ValueError:
        return 0


# ---------- подписи (та же схема — в cloud_link.py на ноутбуке) ----------

def _derive(label: str, tok: str | None = None) -> str:
    return hmac.new((tok if tok is not None else token()).encode(), label.encode(), hashlib.sha256).hexdigest()


def webhook_secret(tok: str | None = None) -> str:
    return _derive("jarvis-webhook", tok)[:48]


def siri_key(tok: str | None = None) -> str:
    """Ключ для быстрой команды Siri на iPhone (заголовок Authorization: Bearer …). Выводится из токена бота:
    отдельный пароль не нужен; ноутбук показывает его владельцу в окне («Настройки → iPhone и Siri»)."""
    return _derive("jarvis-siri", tok)[:32]


def sign(body: bytes, ts: str, tok: str | None = None) -> str:
    return hmac.new(_derive("jarvis-agent", tok).encode(), ts.encode() + b"." + body, hashlib.sha256).hexdigest()


def verify(body: bytes, ts: str, sig: str, now: float | None = None, tok: str | None = None) -> bool:
    try:
        if abs((now if now is not None else time.time()) - int(ts)) > MAX_SKEW:
            return False
    except (TypeError, ValueError):
        return False
    return bool(sig) and hmac.compare_digest(sign(body, ts, tok), sig)


# ---------- HTTP ----------

def http(url: str, data: bytes | None = None, headers: dict | None = None, timeout: float = 10) -> tuple[int, bytes]:
    req = urllib.request.Request(url, data=data, headers=headers or {}, method="POST" if data is not None else "GET")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.status, r.read()
    except urllib.error.HTTPError as e:
        return e.code, e.read() if e.fp else b""


def post_json(url: str, obj, headers: dict | None = None, timeout: float = 10) -> tuple[int, dict]:
    code, raw = http(url, json.dumps(obj, ensure_ascii=False).encode(), {"Content-Type": "application/json", **(headers or {})}, timeout)
    try:
        return code, json.loads(raw or b"{}")
    except ValueError:
        return code, {}


def tg(method: str, **params) -> dict:
    code, d = post_json(f"https://api.telegram.org/bot{token()}/{method}", params, timeout=15)
    return d.get("result") if d.get("ok") else {}


def send(chat: int, text: str) -> None:
    for i in range(0, max(len(text), 1), 3900):
        tg("sendMessage", chat_id=chat, text=text[i:i + 3900] or "…")


# ---------- хранилище: Upstash Redis (REST) или Vercel Blob — что подключено к проекту ----------

def backend() -> str:
    if env("KV_REST_API_URL", "UPSTASH_REDIS_REST_URL") and env("KV_REST_API_TOKEN", "UPSTASH_REDIS_REST_TOKEN"):
        return "redis"
    if env("BLOB_READ_WRITE_TOKEN"):
        return "blob"
    return ""


def redis(*cmd):
    url, tok = env("KV_REST_API_URL", "UPSTASH_REDIS_REST_URL"), env("KV_REST_API_TOKEN", "UPSTASH_REDIS_REST_TOKEN")
    if not url or not tok:
        raise RuntimeError("нет хранилища Upstash Redis")
    code, d = post_json(url, list(cmd), {"Authorization": f"Bearer {tok}"}, timeout=8)
    if code != 200 or "error" in d:
        raise RuntimeError(f"Redis: {d.get('error') or code}")
    return d.get("result")


def _blob():
    from vercel.blob import sync as b          # пакет vercel (requirements.txt), токен Vercel подставляет сам
    return b


def _blob_get(path: str):
    b = _blob()
    try:
        return json.loads(b.get_blob(path, access="private").body)
    except Exception as e:  # noqa: BLE001 — нет такого (BlobNotFoundError) или битый JSON
        if e.__class__.__name__ in ("BlobNotFoundError",) or isinstance(e, ValueError):
            return None
        raise


def _blob_put(path: str, obj, overwrite: bool = False) -> None:
    _blob().put_blob(path, json.dumps(obj, ensure_ascii=False).encode(), access="private", allow_overwrite=overwrite,
                     content_type="application/json")


def _blob_list(prefix: str) -> list[str]:
    return sorted(i.pathname for i in _blob().query_blobs(prefix=prefix))


def store_ping() -> bool:
    kind = backend()
    if kind == "redis":
        return redis("PING") == "PONG"
    if kind == "blob":
        _blob_list("jarvis/")
        return True
    raise RuntimeError("нет хранилища")


def store_get(key: str):
    if backend() == "redis":
        raw = redis("GET", f"jarvis:{key}")
        return json.loads(raw) if raw else None
    return _blob_get(f"jarvis/{key}.json")


def store_set(key: str, obj) -> None:
    if backend() == "redis":
        redis("SET", f"jarvis:{key}", json.dumps(obj, ensure_ascii=False))
        return
    _blob_put(f"jarvis/{key}.json", obj, overwrite=True)


def list_push(name: str, item, keep: int) -> None:
    """Добавить в конец списка; остаются последние keep. В Blob каждый элемент — отдельный файл (без гонок записи)."""
    if backend() == "redis":
        redis("RPUSH", f"jarvis:{name}", json.dumps(item, ensure_ascii=False))
        redis("LTRIM", f"jarvis:{name}", -keep, -1)
        return
    _blob_put(f"jarvis/{name}/{int(time.time() * 1000):015d}-{uuid.uuid4().hex[:6]}.json", item)
    paths = _blob_list(f"jarvis/{name}/")
    if len(paths) > keep:
        _blob().delete_blob(paths[:len(paths) - keep])


def list_tail(name: str, n: int) -> list:
    if backend() == "redis":
        return [json.loads(x) for x in (redis("LRANGE", f"jarvis:{name}", -n, -1) or [])]
    out = []
    for path in _blob_list(f"jarvis/{name}/")[-n:]:
        v = _blob_get(path)
        if v is not None:
            out.append(v)
    return out


def list_take(name: str) -> list:
    """Забрать весь список и очистить его."""
    if backend() == "redis":
        items = redis("LRANGE", f"jarvis:{name}", 0, -1) or []
        if items:
            redis("DEL", f"jarvis:{name}")
        out = []
        for i in items:
            try:
                out.append(json.loads(i))
            except ValueError:
                pass
        return out
    paths = _blob_list(f"jarvis/{name}/")
    out = [v for v in (_blob_get(x) for x in paths) if v is not None]
    if paths:
        _blob().delete_blob(paths)
    return out


def laptop() -> dict:
    try:
        d = store_get("laptop") or {}
    except Exception:  # noqa: BLE001
        d = {}
    d["online"] = bool(d.get("url")) and time.time() - float(d.get("seen") or 0) < ONLINE_SECS
    return d


def set_laptop(url: str, name: str) -> None:
    store_set("laptop", {"url": url, "name": name[:60], "seen": time.time()})


def queue_add(update: dict) -> None:
    list_push("queue", update, QUEUE_MAX)


def queue_take() -> list[dict]:
    return list_take("queue")


def ago(ts: float) -> str:
    if not ts:
        return "давно"
    m = int((time.time() - ts) // 60)
    return "только что" if m < 2 else f"{m} мин назад" if m < 120 else f"{m // 60} ч назад" if m < 48 * 60 else f"{m // 1440} дн назад"


# ---------- ИИ без ноутбука ----------

SYSTEM = ("Ты — Джарвис, личный ассистент владельца. Сейчас ты отвечаешь из облака: ноутбук владельца выключен или "
          "без сети, поэтому управлять компьютером, открывать программы и файлы прямо сейчас ты не можешь — если об этом "
          "просят, скажи, что выполнишь, когда ноутбук включится. Отвечай по-русски (или на языке вопроса), коротко и по "
          "делу. Не выдумывай факты: если не уверен — так и скажи. Сегодня {date} (UTC).")


def ai(text: str, history: list[dict]) -> str:
    msgs = [{"role": "system", "content": SYSTEM.format(date=time.strftime("%Y-%m-%d %H:%M", time.gmtime()))}, *history[-HISTORY:],
            {"role": "user", "content": text[:4000]}]
    groq = env("GROQ_API_KEY")
    if groq:
        code, d = post_json("https://api.groq.com/openai/v1/chat/completions",
                            {"model": env("GROQ_MODEL", default="openai/gpt-oss-120b"), "messages": msgs, "max_tokens": 700,
                             "temperature": 0.4}, {"Authorization": f"Bearer {groq}"}, timeout=20)
        reply = ((d.get("choices") or [{}])[0].get("message") or {}).get("content") if code == 200 else ""
        if reply:
            return reply.strip()
    gem = env("GEMINI_API_KEY")
    if gem:
        contents = [{"role": "model" if m["role"] == "assistant" else "user", "parts": [{"text": m["content"]}]}
                    for m in msgs[1:]]
        code, d = post_json(f"https://generativelanguage.googleapis.com/v1beta/models/{env('GEMINI_MODEL', default='gemini-flash-latest')}"
                            f":generateContent?key={gem}",
                            {"systemInstruction": {"parts": [{"text": msgs[0]["content"]}]}, "contents": contents}, timeout=20)
        parts = (((d.get("candidates") or [{}])[0].get("content") or {}).get("parts") or []) if code == 200 else []
        reply = "".join(p.get("text", "") for p in parts).strip()
        if reply:
            return reply
    return ""


def history() -> list[dict]:
    try:
        return list_tail("chat", HISTORY)
    except Exception:  # noqa: BLE001
        return []


def remember(role: str, text: str) -> None:
    try:
        list_push("chat", {"role": role, "content": text[:2000]}, HISTORY)
    except Exception:  # noqa: BLE001
        pass


def transcribe(file_id: str) -> str:
    """Голосовое без ноутбука — в текст через Groq Whisper."""
    groq = env("GROQ_API_KEY")
    f = tg("getFile", file_id=file_id)
    if not groq or not f.get("file_path") or int(f.get("file_size") or 0) > 20 * 2**20:
        return ""
    code, audio = http(f"https://api.telegram.org/file/bot{token()}/{f['file_path']}", timeout=20)
    if code != 200:
        return ""
    b = uuid.uuid4().hex
    body = (f"--{b}\r\nContent-Disposition: form-data; name=\"model\"\r\n\r\nwhisper-large-v3-turbo\r\n"
            f"--{b}\r\nContent-Disposition: form-data; name=\"file\"; filename=\"voice.ogg\"\r\n"
            f"Content-Type: audio/ogg\r\n\r\n").encode() + audio + f"\r\n--{b}--\r\n".encode()
    code, raw = http("https://api.groq.com/openai/v1/audio/transcriptions", body,
                     {"Authorization": f"Bearer {groq}", "Content-Type": f"multipart/form-data; boundary={b}"}, timeout=25)
    try:
        return json.loads(raw).get("text", "").strip() if code == 200 else ""
    except ValueError:
        return ""


# ---------- главное: одно обновление Telegram ----------

def forward(url: str, update: dict) -> bool:
    body = json.dumps(update, ensure_ascii=False).encode()
    ts = str(int(time.time()))
    try:
        code, raw = http(url.rstrip("/") + "/cloud/update", body,
                         {"Content-Type": "application/json", "X-Jarvis-Ts": ts, "X-Jarvis-Sig": sign(body, ts)}, timeout=9)
    except Exception:  # noqa: BLE001 — туннель пропал, ноутбук уснул
        return False
    return code == 200


def handle_update(u: dict) -> str:
    """-> что сделано (для журнала и тестов): ignored | forwarded | queued | answered | status."""
    me = owner()
    msg = u.get("message") or {}
    cq = u.get("callback_query") or {}
    sender = (msg.get("from") or cq.get("from") or {}).get("id")
    if not me or sender != me or (msg and (msg.get("chat") or {}).get("type") != "private"):
        return "ignored"
    lap = laptop()
    if lap["online"] and forward(lap["url"], u):
        return "forwarded"
    chat = (msg.get("chat") or (cq.get("message") or {}).get("chat") or {}).get("id") or me
    when = ago(float(lap.get("seen") or 0))
    if cq:
        queue_add(u)
        tg("answerCallbackQuery", callback_query_id=cq.get("id"), text="Ноутбук не в сети — выполню, когда он включится.")
        return "queued"
    text = (msg.get("text") or msg.get("caption") or "").strip()
    media = msg.get("voice") or msg.get("audio") or msg.get("video_note")
    if media and not text:
        text = transcribe(media.get("file_id", ""))
        if not text:
            queue_add(u)
            send(chat, f"💤 Ноутбук не в сети ({when}). Голосовое разберу, когда он включится.")
            return "queued"
        send(chat, f"🎙 {text}")
        u = {**u, "message": {**msg, "text": text, "voice": None, "audio": None, "video_note": None}}
    if msg.get("document") or msg.get("photo") or msg.get("video"):
        queue_add(u)
        send(chat, f"💤 Ноутбук не в сети ({when}). Файл сохраню на нём, как только он включится.")
        return "queued"
    if text.lower() in ("/status", "статус", "ноутбук", "ноут"):
        send(chat, "☁️ Облако Джарвиса работает. Ноутбук: " + ("на связи." if lap["online"] else f"не в сети (последний раз — {when})."))
        return "status"
    if text == "/start":
        send(chat, "Я Джарвис. Пока ноутбук выключен, отвечаю отсюда, из облака; команды для компьютера выполню, когда он включится.")
        return "status"
    if LAPTOP_CMD.search(text):
        queue_add(u)
        send(chat, f"💤 Ноутбук не в сети ({when}). «{text[:200]}» — выполню, как только он включится, и пришлю результат.")
        return "queued"
    reply = ai(text, history())
    if not reply:
        send(chat, "☁️ Ноутбук не в сети, а облачный ИИ сейчас не ответил (нет ключа Groq/Gemini или лимит). Повторите позже.")
        return "answered"
    remember("user", text)
    remember("assistant", reply)
    send(chat, "☁️ " + reply)
    return "answered"


# ---------- Siri на iPhone ----------

def ask_laptop(url: str, text: str, wait: float = 24) -> str | None:
    """Фраза → ноутбук (подпись как у вебхука) → его ответ. None — ноутбук не ответил."""
    body = json.dumps({"text": text[:1000]}, ensure_ascii=False).encode()
    ts = str(int(time.time()))
    try:
        code, raw = http(url.rstrip("/") + "/cloud/siri", body,
                         {"Content-Type": "application/json", "X-Jarvis-Ts": ts, "X-Jarvis-Sig": sign(body, ts)}, timeout=wait)
        return json.loads(raw or b"{}").get("reply") if code == 200 else None
    except Exception:  # noqa: BLE001
        return None


def handle_siri(text: str) -> str:
    """Ответ для Siri: ноутбук на связи — выполняет он; нет — команды в очередь, вопросы — ИИ из облака."""
    text = (text or "").strip()
    if not text:
        return "Скажите, что сделать."
    lap = laptop()
    if lap["online"]:
        reply = ask_laptop(lap["url"], text)
        if reply is not None:
            return reply or "Готово."
    me = owner()
    if LAPTOP_CMD.search(text):
        if me:
            queue_add({"update_id": int(time.time() * 1000), "message": {"message_id": 0, "from": {"id": me},
                                                                         "chat": {"id": me, "type": "private"}, "text": text}})
        return "Ноутбук сейчас не в сети. Выполню, как только он включится."
    reply = ai(text, history())
    if reply:
        remember("user", text)
        remember("assistant", reply)
        return reply
    return "Ноутбук не в сети, а облачный ИИ сейчас не ответил. Повторите чуть позже."
