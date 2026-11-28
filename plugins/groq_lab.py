"""Groq to the full: every model your key has, chat with web search and code, screen vision, speech, the limits.

The «Groq» tab of the window: pick the main / backup / vision / speech models (from the live list of your key), talk to any
model with «поиск в интернете» and «выполнить код», ask about the screen, try the voice, watch the per-minute limits.
By voice: «узнай в интернете …» answers through Groq's web search first (free), «что на экране» works without Gemini.
"""
from __future__ import annotations

import base64
import re
import time

import requests

import cloud
import core

BASE = cloud.GROQ
_cache: dict = {"at": 0.0, "models": []}
INFO = {   # what each model is good for, in plain words
    "openai/gpt-oss-120b": ("chat", "GPT-OSS 120B", "Самый умный. Поиск в интернете и выполнение кода."),
    "openai/gpt-oss-20b": ("chat", "GPT-OSS 20B", "Быстрый и умный. Поиск в интернете и код."),
    "qwen/qwen3.8-27b": ("chat", "Qwen 3.8 27B", "Основной: быстрый, хорошо говорит по-русски, видит картинки."),
    "allam-2-7b": ("chat", "ALLaM 2", "Небольшая модель для арабского языка."),
    "whisper-large-v3": ("stt", "Whisper Large v3", "Распознавание речи: точнее."),
    "whisper-large-v3-turbo": ("stt", "Whisper v3 Turbo", "Распознавание речи: быстрее (по умолчанию)."),
    "canopylabs/orpheus-v1-english": ("tts", "Orpheus (English)", "Живой английский голос."),
    "canopylabs/orpheus-arabic-saudi": ("tts", "Orpheus (Arabic)", "Арабский голос."),
    "meta-llama/llama-prompt-guard-2-22m": ("guard", "Prompt Guard 22M", "Ловит попытки обмануть ИИ."),
    "meta-llama/llama-prompt-guard-2-86m": ("guard", "Prompt Guard 86M", "Ловит попытки обмануть ИИ, точнее."),
    "openai/gpt-oss-safeguard-20b": ("guard", "Safeguard 20B", "Проверяет тексты по правилам безопасности."),
}
TOOLS_OK = ("openai/gpt-oss-120b", "openai/gpt-oss-20b")          # browser_search and code_interpreter
VISION_OK = ("qwen/qwen3.8-27b",)
ROLES = {"main": ("llm_model", "qwen/qwen3.8-27b"), "backup": ("llm_backup_model", "openai/gpt-oss-120b"),
         "vision": ("groq_vision_model", "qwen/qwen3.8-27b"), "stt": ("stt_model", "whisper-large-v3-turbo"),
         "search": ("groq_search_model", "openai/gpt-oss-120b")}
TTS_TERMS = "https://console.groq.com/playground?model=canopylabs%2Forpheus-v1-english"
CITE = re.compile(r"【[^】]*】")


def key() -> str:
    return cloud.key("groq")


def _h() -> dict:
    return {"Authorization": f"Bearer {key()}"}


def remember_limits(r) -> None:
    lim = {k.replace("x-ratelimit-", ""): v for k, v in r.headers.items() if k.lower().startswith("x-ratelimit-")}
    if lim:
        cloud.STATS["limits"] = {**lim, "at": int(time.time())}


def models(refresh: bool = False) -> list[dict]:
    if not key():
        return []
    if _cache["models"] and not refresh and time.time() - _cache["at"] < 600:
        return _cache["models"]
    r = requests.get(f"{BASE}/models", headers=_h(), timeout=12)
    r.raise_for_status()
    remember_limits(r)
    out = []
    for m in r.json().get("data", []):
        mid = m["id"]
        kind, title, desc = INFO.get(mid, ("stt" if "whisper" in mid else "tts" if "tts" in mid or "orpheus" in mid else "chat", mid, ""))
        out.append({"id": mid, "kind": kind, "title": title, "desc": desc, "ctx": m.get("context_window"),
                    "search": mid in TOOLS_OK, "vision": mid in VISION_OK})
    order = {"chat": 0, "stt": 1, "tts": 2, "guard": 3}
    _cache.update(at=time.time(), models=sorted(out, key=lambda x: (order.get(x["kind"], 9), x["title"])))
    return _cache["models"]


def role_model(role: str) -> str:
    k, d = ROLES[role]
    return core.setting("cloud", k, d) or d


def chat(messages: list[dict], model: str = "", search: bool = False, code: bool = False, max_tokens: int = 1200) -> dict:
    """One answer from any Groq model. With search/code the model must be a GPT-OSS one."""
    model = model or role_model("main")
    body = {"model": model, "messages": messages[-30:], "max_tokens": max_tokens, "temperature": 0.4}
    tools = ([{"type": "browser_search"}] if search else []) + ([{"type": "code_interpreter"}] if code else [])
    if tools:
        if model not in TOOLS_OK:
            body["model"] = model = role_model("search")
        body["tools"] = tools
    if model.startswith("qwen/"):
        body["reasoning_effort"] = "none"
    elif "gpt-oss" in model:
        body["reasoning_effort"] = "low"
    t0 = time.time()
    r = requests.post(f"{BASE}/chat/completions", headers=_h(), json=body, timeout=90)
    remember_limits(r)
    if r.status_code != 200:
        raise RuntimeError(f"Groq {r.status_code}: {r.text[:200]}")
    msg = (r.json().get("choices") or [{}])[0].get("message") or {}
    used = []
    for t in msg.get("executed_tools") or []:
        kind = t.get("type") or t.get("name") or "tool"
        used.append({"type": kind, "args": str(t.get("arguments", ""))[:200]})
    text = re.sub(r"<think>.*?</think>", "", msg.get("content") or "", flags=re.S)
    text = CITE.sub("", text).strip()
    cloud.STATS.update(provider="groq", model=model, ms=int((time.time() - t0) * 1000), calls=cloud.STATS.get("calls", 0) + 1)
    return {"text": text, "model": model, "ms": int((time.time() - t0) * 1000), "tools": used, "limits": cloud.STATS.get("limits", {})}


def web_answer(question: str) -> str:
    """A short spoken answer from the internet (Groq browser search)."""
    r = chat([{"role": "system", "content": f"Сегодня {core.now():%d.%m.%Y}. Найди ответ в интернете и ответь по-русски одним-двумя "
                                            "короткими предложениями, без ссылок и разметки: ответ читается голосом."},
              {"role": "user", "content": question}], search=True, max_tokens=500)
    return r["text"]


def look(question: str, png_b64: str = "") -> str:
    """The screen (or a given picture) and a question, answered by Groq's vision model."""
    if not png_b64:
        import vision
        _title, img = vision.capture()
        small = vision.shrink(img, 768)
        small = (small >> 4 << 4).astype(small.dtype)     # 16 shades per colour: the PNG is 5x lighter, the answer 6 s, not 36
        png_b64 = base64.b64encode(vision.png(small)).decode()
    r = chat([{"role": "user", "content": [{"type": "image_url", "image_url": {"url": f"data:image/png;base64,{png_b64}"}},
                                           {"type": "text", "text": question or "Что на экране? Коротко, по-русски."}]}],
             model=role_model("vision"), max_tokens=500)
    return r["text"]


def speak_wav(text: str, voice: str = "troy") -> bytes:
    r = requests.post(f"{BASE}/audio/speech", headers=_h(), timeout=40,
                      json={"model": "canopylabs/orpheus-v1-english", "input": text[:1000], "voice": voice, "response_format": "wav"})
    remember_limits(r)
    if r.status_code != 200:
        if "terms" in r.text:
            raise PermissionError(TTS_TERMS)
        raise RuntimeError(f"Groq {r.status_code}: {r.text[:160]}")
    return r.content


# ------------------------------------------------------------------ the window's «Groq» tab

def _err(web, e: Exception, status: int = 502):
    return web.json_response({"error": str(e)[:300]}, status=status)


@core.api_route("GET", "/api/groq")
async def api_groq(r):
    import asyncio

    from aiohttp import web
    out = {"has_key": bool(key()), "roles": {k: role_model(k) for k in ROLES}, "limits": cloud.STATS.get("limits", {}),
           "stats": {k: cloud.STATS.get(k) for k in ("provider", "model", "ms", "stt_ms", "calls", "error")},
           "stt_on": cloud.stt_enabled(), "tts_terms": TTS_TERMS, "models": []}
    if out["has_key"]:
        try:
            out["models"] = await asyncio.to_thread(models, bool(r.query.get("refresh")))
        except Exception as e:  # noqa: BLE001
            out["error"] = str(e)[:200]
    return web.json_response(out)


@core.api_route("POST", "/api/groq/chat")
async def api_groq_chat(r):
    import asyncio

    from aiohttp import web
    b = await r.json()
    msgs = [{"role": m["role"], "content": str(m["content"])[:12000]} for m in b.get("messages", [])
            if m.get("role") in ("user", "assistant", "system") and m.get("content")]
    if not msgs:
        raise web.HTTPBadRequest(text="пустой вопрос")
    try:
        res = await asyncio.to_thread(chat, msgs, str(b.get("model", "")), bool(b.get("search")), bool(b.get("code")))
    except Exception as e:  # noqa: BLE001
        return _err(web, e)
    if b.get("speak") and res["text"]:
        core.speak(res["text"][:400], "ru")
    return web.json_response(res)


@core.api_route("POST", "/api/groq/look")
async def api_groq_look(r):
    import asyncio

    from aiohttp import web
    b = await r.json()
    try:
        text = await asyncio.to_thread(look, str(b.get("question", ""))[:500], str(b.get("image", "")).split(",", 1)[-1] if b.get("image") else "")
    except Exception as e:  # noqa: BLE001
        return _err(web, e)
    return web.json_response({"text": text, "limits": cloud.STATS.get("limits", {})})


@core.api_route("POST", "/api/groq/use")
async def api_groq_use(r):
    from aiohttp import web
    b = await r.json()
    role, model = str(b.get("role", "")), str(b.get("model", ""))
    if role not in ROLES or not model:
        raise web.HTTPBadRequest(text="нужны роль и модель")
    core.save_setting("cloud", ROLES[role][0], model)
    cloud._DEAD.discard(model)
    core.emit({"type": "v3"})
    return web.json_response({"ok": True, "roles": {k: role_model(k) for k in ROLES}})


@core.api_route("POST", "/api/groq/speak")
async def api_groq_speak(r):
    import asyncio

    from aiohttp import web
    b = await r.json()
    try:
        wav = await asyncio.to_thread(speak_wav, str(b.get("text", "Hello, I am Jarvis.")), str(b.get("voice", "troy")))
    except PermissionError as e:
        return web.json_response({"error": "Нужно один раз принять условия голоса в консоли Groq.", "terms": str(e)}, status=409)
    except Exception as e:  # noqa: BLE001
        return _err(web, e)
    return web.Response(body=wav, content_type="audio/wav")
