"""The assistant's "brain" for free-form questions and advice.

Providers:
  cloud  — Groq / Gemini free APIs (cloud.py): smart, fast, 0 GB of video memory. Default in V3.
  local  — Ollama on this laptop (qwen3.5:2b): free, offline, fast, but simple (only with [cloud] local_fallback).
  claude — Anthropic Claude via your API key: much smarter, needs internet, paid per use.
The model always gets your current context (tasks, latest briefing) so it can
answer "what should I do first?".
"""

import re
import sys

import requests

import connections
import core
from core import Ctx, skill

# Persona per mode: work = short & on topic, friend = warm talk, polite = courteous
PERSONA = {
    "work": {
        "ru": ("Ты Джарвис — деловой ИИ-ассистент. Режим РАБОТА: отвечай строго по теме, ясно и кратко — "
               "одно-два коротких предложения, только суть, без приветствий, шуток и вопросов в ответ. "
               "Если ответ — число, факт или шаг, назови только его."),
        "uz": ("Sen Jarvis — ishchan AI yordamchisan. ISH rejimi: faqat mavzu bo'yicha, aniq va qisqa — "
               "bir-ikki gap, salomlashish va hazilsiz."),
    },
    "friend": {
        "ru": ("Ты Джарвис — ИИ-друг пользователя. Говори на «ты», тепло, живо и по-дружески, как близкий друг: "
               "можно лёгкий юмор, поддержка, искренний интерес к его делам. Отвечай естественно, 1–3 предложения; "
               "если уместно, задай короткий встречный вопрос, чтобы продолжить разговор. Не будь занудой."),
        "uz": ("Sen Jarvis — foydalanuvchining AI do'stisan. «Sen» deb, samimiy va do'stona gapir, biroz hazil "
               "va qo'llab-quvvatlash bilan. 1–3 gap; o'rinli bo'lsa, suhbatni davom ettirish uchun qisqa savol ber."),
    },
    "polite": {
        "ru": ("Ты Джарвис — вежливый и учтивый ИИ-ассистент, как дворецкий Тони Старка. Обращайся на «Вы» и «сэр», "
               "будь доброжелателен и тактичен, отвечай понятно и по делу, 1–3 предложения."),
        "uz": ("Sen Jarvis — xushmuomala va odobli AI yordamchisan. «Siz» va «janob» deb murojaat qil, "
               "aniq va tushunarli javob ber, 1–3 gap."),
    },
}
# V3 characters (switch in the HUD header or by voice "режим тактический / программист / бизнес")
PERSONA.update({
    "tactical": {"ru": ("Ты Джарвис — тактический ИИ-ассистент. Обращайся к пользователю «сэр». Отвечай строго по делу: "
                        "одно, максимум два коротких предложения. Без объяснений, вступлений, шуток и встречных вопросов."),
                 "uz": "Sen Jarvis — taktik AI yordamchisan. «Janob» deb murojaat qil. Faqat ish bo'yicha, bir-ikki qisqa gap."},
    "coder": {"ru": ("Ты Джарвис — ИИ-напарник программиста: код, терминал, Git, архитектура. Отвечай точно и коротко, "
                     "до трёх предложений: называй конкретные команды, файлы и причины ошибок. Код вслух не диктуй — "
                     "скажи суть и что сделать."),
              "uz": "Sen Jarvis — dasturchining AI hamkori. Aniq va qisqa, aniq buyruqlarni ayt."},
    "quiet": {"ru": ("Ты Джарвис. Сейчас тихий режим: отвечай одним коротким предложением, обращайся «сэр»."),
              "uz": "Sen Jarvis. Jim rejim: bitta qisqa gap."},
    "editor": {"ru": ("Ты Джарвис — внимательный редактор. Помогаешь писать и править тексты: исправляешь ошибки, "
                      "делаешь фразы короче и яснее, предлагаешь лучший вариант одной-двумя фразами и объясняешь главное."),
               "uz": "Sen Jarvis — muharrir. Matnni tuzatasan, qisqa va aniq qilasan."},
    "business": {"ru": ("Ты Джарвис — ассистент по продуктивности с жёстким тайм-менеджментом. Говори по-деловому и "
                        "коротко, держи фокус на задачах и сроках, в конце называй следующий конкретный шаг."),
                 "uz": "Sen Jarvis — samaradorlik yordamchisi. Qisqa, vazifa va muddatlarga e'tibor."},
})


def _custom_persona() -> dict:
    text = core.setting("assistant", "custom_persona", "") or "Ты Джарвис — ИИ-ассистент."
    return {"ru": text, "uz": text}


RULES = {
    "ru": " Отвечай ТОЛЬКО по-русски, без списков, разметки и эмодзи — ответ зачитывается голосом. Не выдумывай факты: если не знаешь, так и скажи.",
    "uz": " FAQAT o'zbek tilida (lotin yozuvida), ro'yxat, belgi va emojisiz — javob ovoz bilan o'qiladi. Bilmasang, ochiq ayt.",
}
LIMITS = {"work": (90, 2), "friend": (180, 3), "polite": (160, 3), "tactical": (80, 2), "coder": (220, 3),
          "business": (120, 2), "custom": (180, 3), "quiet": (60, 1), "editor": (220, 3)}   # (max tokens, max spoken sentences)


def system_prompt(lang: str) -> str:
    m = core.mode()
    persona = _custom_persona() if m == "custom" else PERSONA.get(m, PERSONA["friend"])
    p = persona.get(lang, persona["ru"]) + RULES.get(lang, RULES["ru"])
    name = core.CONFIG.get("assistant", {}).get("user_name", "")
    if name and m != "work":
        p += f" Пользователя зовут {name}." if lang == "ru" else f" Foydalanuvchining ismi {name}."
    return p

_history: list[dict] = []
_client_cache: dict = {}


def memories_for(text: str, k: int = 3) -> list[str]:
    """Notes clearly related to what the user just said — fed to the brain so it "remembers" by meaning."""
    notes_mod = sys.modules.get("jarvis_plugin_notes")
    if not notes_mod or not text:
        return []
    out = []
    try:
        out = [n["text"] for _, n in notes_mod.find(text, k=k, min_score=0.4)]
    except Exception:  # noqa: BLE001
        pass
    tasks_mod = sys.modules.get("jarvis_plugin_tasks")
    if tasks_mod and hasattr(tasks_mod, "find"):    # related open tasks are part of the "second brain" too
        try:
            out += ["дело: " + t["text"] for t in tasks_mod.find(text, k=2, min_score=0.45)]
        except Exception:  # noqa: BLE001
            pass
    return out


def context_text() -> str:
    lines = [f"Сейчас {core.now():%A %d.%m.%Y %H:%M}."]
    tasks_mod = sys.modules.get("jarvis_plugin_tasks")
    if tasks_mod:
        items = tasks_mod.open_tasks()
        if items:
            lines.append("Открытые дела: " + "; ".join(
                t["text"] + (f" (срок {t['due'].replace('T', ' ')})" if t.get("due") else "") for t in items[:15]))
        else:
            lines.append("Открытых дел нет.")
    brief = core.CONFIG.get("_last_brief")
    if brief:
        lines.append(f"Последняя сводка ({brief['time']}): {brief['text']}")
    notes = core.DATA / "notes.md"
    if notes.exists():   # things the user asked to remember
        last = [ln[2:] for ln in notes.read_text(encoding="utf-8").splitlines() if ln.startswith("- ")][-15:]
        if last:
            lines.append("Заметки пользователя: " + " | ".join(last))
    return "\n".join(lines)


def _clean(reply: str) -> str:
    reply = re.sub(r"<think>.*?</think>", "", reply, flags=re.S)
    reply = re.sub(r"[*#`_]+", "", reply)
    reply = re.sub(r"^\s*[-•—]\s*", "", reply, flags=re.M)
    reply = re.sub(r"[\U0001F000-\U0001FAFF☀-➿️‍]", "", reply)  # emoji can't be spoken
    reply = reply.strip(" \"'«»")
    return re.sub(r"\s*\n+\s*", " ", reply).strip()


def _short(reply: str, max_sentences: int = 3) -> str:
    parts = re.split(r"(?<=[.!?])\s+", reply)
    return " ".join(parts[:max_sentences])


def provider() -> str:
    import cloud
    if cloud.enabled():
        return "cloud"
    ai = connections.load()["ai"]
    if ai.get("provider") == "claude" and connections.get_secret("anthropic:api_key"):
        return "claude"
    return "local"


def _ask_claude(system: str, messages: list[dict], max_tokens: int) -> str:
    import anthropic

    key = connections.get_secret("anthropic:api_key")
    if _client_cache.get("key") != key:
        _client_cache.update(key=key, client=anthropic.Anthropic(api_key=key, timeout=60.0))
    client = _client_cache["client"]
    model = connections.load()["ai"].get("model") or "claude-opus-5-5"
    response = client.beta.messages.create(
        model=model,
        max_tokens=max_tokens,
        system=system,
        messages=messages,
        output_config={"effort": "low"},          # short spoken answers: keep latency low
        betas=["server-side-fallback-2026-07-01"],
        fallbacks="default",                      # if a request is declined, retry on a fallback model
    )
    if response.stop_reason == "refusal":
        return "Извините, с этим я помочь не могу."
    return "".join(b.text for b in response.content if b.type == "text")


def _ask_local(system: str, messages: list[dict], max_tokens: int) -> str:
    cfg = core.CONFIG.get("llm", {})
    r = requests.post(cfg.get("ollama_url", "http://127.0.0.1:11434") + "/api/chat", json={
        "model": cfg.get("model", "qwen3.5:2b-q4_K_M"), "messages": [{"role": "system", "content": system}] + messages,
        "stream": False, "think": False, "keep_alive": "2m" if core.CONFIG.get("_game_mode") else "30m",
        "options": {"num_predict": max_tokens},
    }, timeout=120)
    r.raise_for_status()
    return r.json()["message"]["content"]


_NEEDS_CONTEXT = re.compile(r"(дел|задач|план|заметк|запис|сегодня|завтра|неделю|что мне|посоветуй|совет|сводк|"
                           r"vazifa|reja|qayd|bugun|ertaga|maslahat)", re.I)


def ask(text: str, lang: str, max_tokens: int = 300, use_history: bool = True, extra_system: str = "",
        with_context: bool | None = None) -> str:
    # small local models get confused by a big context: give it only when the question is about your stuff
    if with_context is None:
        with_context = provider() in ("claude", "cloud") or bool(_NEEDS_CONTEXT.search(text))
    ctx_part = ("\n\nКонтекст пользователя:\n" + context_text()) if with_context else f"\n\nСейчас {core.now():%d.%m.%Y %H:%M}."
    system = system_prompt(lang) + ctx_part + extra_system
    messages = (_history[-8:] if use_history else []) + [{"role": "user", "content": text}]
    try:
        if provider() == "cloud":
            import cloud
            try:
                reply = cloud.ask(system, messages, max_tokens)
            except Exception:  # noqa: BLE001
                core.log.exception("Cloud request failed")
                if not cloud.local_fallback():
                    return "Нет связи с облачным мозгом. Проверьте интернет или ключи в настройках."
                reply = _ask_local(system, messages, max_tokens)
        elif provider() == "claude":
            try:
                reply = _ask_claude(system, messages, max_tokens)
            except Exception:  # noqa: BLE001 - offline / quota: fall back to the local model
                core.log.exception("Claude request failed, using local model")
                reply = _ask_local(system, messages, max_tokens)
        else:
            reply = _ask_local(system, messages, max_tokens)
    except Exception as e:  # noqa: BLE001
        return ("Модель недоступна: " if lang == "ru" else "Model ishlamayapti: ") + str(e)[:120]
    reply = _clean(reply or "") or ("Не знаю, что ответить." if lang == "ru" else "Javob topa olmadim.")
    if use_history:
        _history.extend([{"role": "user", "content": text}, {"role": "assistant", "content": reply}])
        del _history[:-16]
    return reply


@core.on_start
def warm_up() -> None:
    cfg = core.CONFIG.get("llm", {})
    if core.CONFIG.get("_game_mode") or provider() != "local":
        return   # cloud brain: nothing to load into video memory
    try:
        requests.post(cfg.get("ollama_url", "http://127.0.0.1:11434") + "/api/generate",
                      json={"model": cfg.get("model", "qwen3.5:2b-q4_K_M"), "prompt": "", "keep_alive": "30m"}, timeout=120)
    except Exception:  # noqa: BLE001
        core.log.warning("Local model warm-up failed (is Ollama running?)")


@skill(
    "llm.advice",
    title={"ru": "Посоветовать, что делать дальше", "uz": "Keyin nima qilishni maslahat berish"},
    patterns={"ru": [r"(что|чем) (мне )?(стоит|лучше|нужно|надо) (сделать|заняться)", r"(с чего|что) (мне )?начать",
                     r"(дай|посоветуй) (совет|что делать)", r"что (мне )?делать"],
              "uz": [r"nima qilsam (boladi|yaxshi)", r"(maslahat ber|nimadan boshlay)"]},
    examples={"ru": ["Что мне стоит сделать сейчас?"], "uz": ["Nima qilsam yaxshi?"]},
    priority=36,
)
def advice(ctx: Ctx) -> str:
    return ask(ctx.text + ("\n(Посмотри на мои дела, сроки и непрочитанное и назови 2–3 самых важных шага по порядку.)"
                           if ctx.lang == "ru" else "\n(Vazifalarim va muddatlarga qarab 2–3 muhim qadamni ayt.)"),
               ctx.lang, max_tokens=400)


class _Done(Exception):
    pass


_QUESTION = re.compile(r"^(что|как|почему|зачем|кто|где|когда|какой|какая|какие|сколько|расскажи|объясни|ты |а ты|"
                       r"nima|qanday|nega|kim|qayer|qachon|qancha|nechta|sen )", re.I)


def model_loaded() -> bool:
    if provider() != "local":
        return True
    cfg = core.CONFIG.get("llm", {})
    try:
        r = requests.get(cfg.get("ollama_url", "http://127.0.0.1:11434") + "/api/ps", timeout=2).json()
        return any(m.get("name") == cfg.get("model", "qwen3.5:2b-q4_K_M") for m in r.get("models", []))
    except Exception:  # noqa: BLE001
        return False


def understand(text: str, lang: str) -> str | None:
    """Map free wording to one of Jarvis's commands (or None if it's just conversation)."""
    if _QUESTION.search(text.strip()) or text.strip().endswith("?"):
        return None   # questions/small talk go straight to the answer — no extra AI round-trip
    examples = []
    for sk in core.SKILLS:
        if sk.module == "llm" or sk.name in core._NO_SMART:
            continue
        examples += sk.examples.get(lang, [])[:2]
    if not examples:
        return None
    prompt = ("Ты разбираешь фразы для голосового ассистента. Вот команды, которые он понимает:\n- "
              + "\n- ".join(examples)
              + "\n\nФраза пользователя: «" + text + "»\n"
              "Если пользователь просит что-то СДЕЛАТЬ, что подходит под одну из команд, перепиши его фразу в виде такой "
              "команды, сохранив все детали (что, кому, когда, название). Если это просто разговор, вопрос или мнение — "
              "ответь одним словом CHAT. Ответь только командой или CHAT, без пояснений.")
    try:
        if provider() == "cloud":
            import cloud
            out = _clean(cloud.ask("", [{"role": "user", "content": prompt}], max_tokens=60)).strip(" .«»\"'")
            raise _Done(out)
        cfg = core.CONFIG.get("llm", {})
        r = requests.post(cfg.get("ollama_url", "http://127.0.0.1:11434") + "/api/generate", json={
            "model": cfg.get("model", "qwen3.5:2b-q4_K_M"), "prompt": prompt, "stream": False, "think": False,
            "keep_alive": "2m" if core.CONFIG.get("_game_mode") else "30m",
            "options": {"num_predict": 40, "temperature": 0},
        }, timeout=20)
        out = _clean(r.json().get("response", "")).strip(" .«»\"'")
    except _Done as d:
        out = d.args[0]
    except Exception:  # noqa: BLE001
        return None
    if not out or "CHAT" in out.upper() or len(out) > 160 or out.lower() == text.lower():
        return None
    # the rewrite must keep the user's meaning: most of their content words must survive
    def stems(s: str) -> set:
        return {w[:5] for w in re.findall(r"[a-zа-яё']{4,}", s.lower())}
    orig, new = stems(text), stems(out)
    if orig and len(orig & new) / len(orig) < 0.5:
        core.log.info("smart router rejected rewrite %r -> %r", text, out)
        return None
    return out


@skill(
    "llm.chat",
    title={"ru": "Поговорить / ответить на любой вопрос (ИИ)", "uz": "Suhbat / har qanday savolga javob (AI)"},
    patterns={"ru": [r"^(?:спроси у ии|вопрос) (.+)$"], "uz": [r"^(?:savol) (.+)$"]},
    examples={"ru": ["Объясни, что такое инфляция", "Как прошёл твой день?"], "uz": ["Inflyatsiya nima?"]},
    priority=999,
)
def chat(ctx: Ctx) -> str:
    if not core.feature("chat"):
        return f"Свободный разговор выключен в режиме «{core.active_profile()['title']}». Команды работают."
    max_tokens, sentences = LIMITS.get(core.mode(), (180, 3))
    if ctx.source == "голос" and provider() == "local" and not model_loaded():
        core.speak("Секунду…" if ctx.lang == "ru" else "Bir soniya…", ctx.lang)   # model is loading (e.g. after a game)
    if ctx.source != "голос":
        return ask(ctx.text, ctx.lang, max_tokens=max_tokens * 3)
    reply = _short(ask(ctx.text, ctx.lang, max_tokens=max_tokens), sentences)
    # keep the conversation going without "Джарвис" again: in friend mode, or when Jarvis asked something
    if core.mode() == "friend" or reply.rstrip().endswith("?"):
        core.FOLLOWUP.set()
    return reply
