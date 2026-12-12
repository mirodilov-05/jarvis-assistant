"""Gemini слушает первым: понимает, чего вы хотите, и говорит Джарвису точную команду. Плюс архив несделанного.

Как идёт голосовая фраза:
    вы сказали ──► Gemini: «что человек на самом деле хочет?» ──► точная команда ──► обычные навыки Джарвиса
                     │ (знает, что Джарвис умеет, видит последние команды и активное окно)
                     ├─ это вопрос/разговор → фраза идёт как есть, отвечает ИИ
                     └─ это шум/чужая речь (видео, телевизор) → Джарвис молчит, фраза в архиве
Если Gemini недоступен (лимит, нет сети) — за 4 с ответа нет — работает прежний путь, без ожидания.

Архив несделанного (data/failed_commands.jsonl, читаемая копия — data/Архив_ошибок.md): каждая голосовая команда,
которую Джарвис не понял или не выполнил: что вы сказали, как понял Gemini, что выполнялось, что ответил Джарвис и почему.
«Покажи архив ошибок» / «Что ты не сделал» — последние записи голосом и файл в Блокноте.
"""
from __future__ import annotations

import datetime as dt
import json
import logging
import re
import threading
import time
from typing import Optional

log = logging.getLogger("jarvis.interpreter")

import sys
from pathlib import Path

LIVE = Path(sys.argv[0] if sys.argv else "").name == "assistant.py"   # только настоящий Джарвис зовёт ИИ (тесты — нет)
LAST: dict = {}                      # как была понята последняя голосовая фраза (для архива)
_CATALOG: dict = {"text": "", "n": -1}
_lock = threading.Lock()

SYSTEM = """Ты — слух голосового ассистента Джарвис на Windows-ноутбуке. Речь распознаётся с ошибками (Whisper):
слова искажены, имена разорваны («Оно Жоним» = «Онажоним»), бывают лишние слова, рядом может играть видео или телевизор.
Твоя задача — понять, чего ХОЧЕТ пользователь, и передать Джарвису точную команду в том стиле, как в списке ниже.
Верни ТОЛЬКО JSON:
{{"kind": "command|chat|noise", "command": "точная команда по-русски", "understood": true/false,
  "confidence": 0.0-1.0, "why": "коротко: что исправил или почему не понял"}}
Правила:
- kind=command — человек просит что-то сделать. command — короткая команда как в примерах Джарвиса. Имена, названия,
  текст сообщений и поисковые запросы сохраняй по смыслу, исправляя только явные ошибки распознавания.
  Несколько действий — через «и потом». «В приложении», «не в браузере» — учитывай.
- kind=chat — вопрос, разговор, просьба объяснить/посоветовать. command = исходная фраза без изменений.
- kind=noise — это явно не обращение к Джарвису (обрывок видео, чужой разговор, бессмыслица, другой язык без смысла).
- Пользователь недоволен прошлым действием («почему ты открыл…», «не то», «я же сказал…») — пойми по последним командам,
  чего он хотел, и дай команду, которая сделает это правильно.
- Сюда попадают фразы, которые Джарвис сам не узнал. Не меняй смысл: «в интернете» не превращай в «на ютубе», не
  выбрасывай части фразы («…и ищи»), не добавляй того, чего не просили («включи» — не «включи музыку»). Сохраняй
  глаголы пользователя: «открой» не меняй на «включи», «найди» — на «поставь» (это разные команды у Джарвиса).
- command всегда должна быть командой, которую можно выполнить, а не описанием («надо было открыть приложение» —
  плохо; «открой в телеграме чат Ахмад» — хорошо). Если не ясно, ЧТО именно открыть, — understood=false.
- Названия фильмов, сериалов, песен, артистов, игр, которые распознавание явно исказило, исправь на настоящие
  («найди фильм Куанчико» → «найди сериал Квантико», «включи Джи Изи» → «включи G-Eazy»). Слова-паразиты («мне»,
  «там», «это», «ну») убери. Саму команду («найди», «найди на ютубе», «включи») оставь как была.
- Примеры ниже — ТОЛЬКО образец формы команды. Никогда не бери из них имена, города, названия, тексты: всё это — только
  из фразы пользователя. Искажённое имя оставь как услышано (разорванное — склей в одно слово): Джарвис сам найдёт
  похожий контакт. Неизвестное имя НЕ заменяй знакомым.
- Не выдумывай: если смысл неясен, understood=false и command = исходная фраза.
Активное окно: «{window}». {recent}
Что умеет Джарвис (название — пример команды):
{catalog}"""


def catalog() -> str:
    """Короткий список умений из навыков: «Открыть чат в Telegram… — Открой в телеграме чат Ахмад»."""
    import core
    with _lock:
        if _CATALOG["n"] == len(core.SKILLS):
            return _CATALOG["text"]
        seen, lines = set(), []
        for sk in sorted(core.SKILLS, key=lambda s: s.priority):
            ex = (sk.examples.get("ru") or [None])[0]
            title = sk.title.get("ru") or ""
            if not ex or not title or sk.name.startswith(("llm.", "dev.", "test.")) or ex in seen:
                continue
            seen.add(ex)
            lines.append(f"- {title[:70]} — {ex[:60]}")
        _CATALOG.update(text="\n".join(lines), n=len(core.SKILLS))
        return _CATALOG["text"]


_EXAMPLE_NAMES: dict = {"set": None, "n": -1}


def _example_names() -> set[str]:
    """Имена и названия из примеров навыков («Ахмад», «Руслан», «Самарканд»): ИИ не должен приносить их сам."""
    import core
    if _EXAMPLE_NAMES["n"] != len(core.SKILLS):
        names, plain = set(), set()
        for sk in core.SKILLS:
            texts = list(sk.examples.get("ru", [])) + [sk.title.get("ru") or ""]
            for ex in texts:
                names.update(w.lower() for w in re.findall(r"(?<=\s)[А-ЯЁ][а-яё]{2,}", ex))
                plain.update(re.findall(r"(?<![\w-])[а-яё]{3,}", ex))          # слово встречается и со строчной — не имя
        _EXAMPLE_NAMES.update(set=names - plain - {"джарвис", "джарвиса", "джарвису", "вид", "имя", "сохранить", "автозапуск", "музыке", "проводнике"}, n=len(core.SKILLS))
    return _EXAMPLE_NAMES["set"]


def borrowed_names(heard: str, command: str) -> list[str]:
    """Слова-имена из примеров, которые есть в команде ИИ, но которых не было (даже похоже) в сказанном."""
    import difflib
    said = re.findall(r"\w+", heard.lower())
    out = []
    for w in re.findall(r"\w+", command.lower()):
        if w in _example_names() and not any(difflib.SequenceMatcher(None, w[:5], s[:5]).ratio() >= 0.75 for s in said):
            out.append(w)
    return out


def _window() -> str:
    try:
        import ctypes
        u32 = ctypes.windll.user32
        buf = ctypes.create_unicode_buffer(256)
        u32.GetWindowTextW(u32.GetForegroundWindow(), buf, 256)
        return buf.value[:80]
    except Exception:  # noqa: BLE001
        return ""


def _recent() -> str:
    try:
        from cognition.intent_engine import recent_turns
        return recent_turns(limit=4, minutes=10)
    except Exception:  # noqa: BLE001
        return ""


def _ask_gemini(system: str, text: str, budget: float = 3.5) -> Optional[str]:
    """Сначала Gemini (быстрая модель, потом облегчённая); при лимите/сбое — Groq, чтобы понимание не пропадало."""
    import cloud
    t_end = time.time() + budget
    tries = []
    if cloud.has("gemini"):
        # облегчённый Gemini: ~0,8 с; полный Flash сейчас думает 20+ с — для каждой фразы это слишком долго
        tries.append(("gemini", cloud.GEMINI, cloud.setting("interpreter_model", "gemini-flash-lite-latest")))
    if cloud.has("groq"):
        tries.append(("groq", cloud.GROQ, "openai/gpt-oss-20b"))
    msgs = [{"role": "system", "content": system}, {"role": "user", "content": text}]
    for name, base, model in tries:
        left = t_end - time.time()
        if left < 0.6:
            break
        body = {"model": model, "messages": msgs, "max_tokens": 200, "temperature": 0.1,
                "response_format": {"type": "json_object"}}
        try:
            r = cloud._http.post(f"{base}/chat/completions", headers={"Authorization": f"Bearer {cloud.key(name)}"},
                                 json=body, timeout=left)
            if r.status_code == 400 and "reasoning" in r.text.lower():
                body.pop("reasoning_effort", None)
                r = cloud._http.post(f"{base}/chat/completions", headers={"Authorization": f"Bearer {cloud.key(name)}"},
                                     json=body, timeout=max(0.5, t_end - time.time()))
        except Exception as e:  # noqa: BLE001 — сеть, таймаут
            log.info("interpreter %s/%s: %s", name, model, e.__class__.__name__)
            continue
        if r.status_code != 200:
            log.info("interpreter %s/%s HTTP %s", name, model, r.status_code)
            continue
        LAST["model"] = f"{name}/{model}"
        return ((r.json().get("choices") or [{}])[0].get("message") or {}).get("content") or ""
    return None


SLEEP_CMD_RX = re.compile(r"^(?:джарвис\W*)?(?:спи|засыпай|усни|не слушай|режим сна|иди спать|молчи пока|замолчи совсем|помолчи совсем)")
SLEEP_SAID_RX = re.compile(r"\b(?:спи|спать|засыпай|усни|не слушай|режим сна|пока не позову|совсем)\b")


def interpret(text: str, lang: str = "ru") -> Optional[dict]:
    """{kind, command, understood, confidence, why} или None — ИИ недоступен, работает прежний путь."""
    t0 = time.time()
    system = SYSTEM.format(window=_window() or "неизвестно", recent=_recent(), catalog=catalog())
    raw = _ask_gemini(system, text)
    if raw is None:
        LAST.clear()
        LAST.update(heard=text, at=time.time(), kind="", command=text, why="ИИ недоступен", ms=int((time.time() - t0) * 1000))
        return None
    m = re.search(r"\{.*\}", raw, re.S)
    try:
        data = json.loads(m.group(0)) if m else {}
    except ValueError:
        data = {}
    kind = data.get("kind") if data.get("kind") in ("command", "chat", "noise") else "chat"
    command = str(data.get("command") or text).strip() or text
    try:
        conf = float(data.get("confidence", 0.5))
    except (TypeError, ValueError):
        conf = 0.5
    why = str(data.get("why") or "")[:200]
    borrowed = borrowed_names(text, command)
    if borrowed:                    # «чат он нашел ним» → «чат Ахмад»: имя взято из примеров, а не из ваших слов — не верим
        log.warning("Gemini подставил чужое имя %s в %r — оставляю сказанное", borrowed, command)
        command, why = text, f"ИИ подставил имя «{borrowed[0]}», которого вы не говорили — выполняю как услышал"
    if SLEEP_CMD_RX.search(command.lower()) and not SLEEP_SAID_RX.search(text.lower()):
        # «да, умолкни» (часто из игры или видео) → не режим сна на весь день, а просто замолчать
        log.warning("Gemini предложил режим сна для %r — сон только по прямой просьбе, просто замолкаю", text)
        command, why = "замолчи", "сон — только если прямо сказать «спи»; сейчас просто замолкаю"
    out = {"kind": kind, "command": command, "understood": bool(data.get("understood", kind != "noise")),
           "confidence": conf, "why": why}
    LAST.clear()
    model = LAST.get("model", "")
    LAST.clear()
    LAST.update(heard=text, at=time.time(), ms=int((time.time() - t0) * 1000), model=model, **out)
    log.info("Gemini понял %r -> %s %r (%.2f, %d мс) %s", text, kind, command, conf, LAST["ms"], out["why"])
    return out


TITLE_SYSTEM = """Голосовая команда ассистенту: «{phrase}». Распознавание речи могло исказить в ней название фильма,
сериала, песни, артиста, игры, сайта или поисковый запрос: «{query}».
Верни ТОЛЬКО JSON {{"query": "исправленный текст"}}. Исправляй лишь явные ошибки распознавания («куанчико» → «квантико»,
«джи изи» → «G-Eazy»), убери слова-паразиты («мне», «ну», «это»). Если ошибок нет — верни как есть. Не добавляй слов,
не меняй смысл, не переводи."""


def fix_title(phrase: str, query: str) -> Optional[str]:
    """Только название из команды («найди фильм <куанчико>»): сама команда не меняется — Gemini её не видит как задачу."""
    t0 = time.time()
    raw = _ask_gemini(TITLE_SYSTEM.format(phrase=phrase, query=query), query, budget=3.0)
    m = re.search(r"\{.*\}", raw or "", re.S)
    try:
        fixed = str(json.loads(m.group(0)).get("query") or "").strip() if m else ""
    except ValueError:
        fixed = ""
    if not fixed or len(fixed) > 3 * len(query) + 20:
        return None
    LAST.clear()
    LAST.update(heard=phrase, at=time.time(), kind="command", command=phrase.replace(query, fixed), understood=True,
                why=f"название: «{query}» → «{fixed}»", ms=int((time.time() - t0) * 1000))
    log.info("Gemini поправил название %r -> %r (%d мс)", query, fixed, LAST["ms"])
    return fixed


# ---------------------------------------------------------------------------
# архив несделанного
# ---------------------------------------------------------------------------

FAIL_RX = re.compile(r"не понял|не расслышал|не нашёл|не нашел|не получилось|не удалось|не умею|не могу|не вышло|"
                     r"не открыл|не запустил|не сработал|не отреагировал|нет такого|нет такой|ошибка|не знаю, как|"
                     r"не подключ|не установлен|недоступ", re.I)


def _files():
    import core
    return core.DATA / "failed_commands.jsonl", core.DATA / "Архив_ошибок.md"


def record(heard: str, reply: str, reason: str, failed_flag: bool = False) -> None:
    """Одна строка в архив: что сказали, как понял Gemini, что ответил Джарвис и почему это неудача."""
    import core
    path, _ = _files()
    li = _fresh()
    rec = {"time": core.now().strftime("%Y-%m-%d %H:%M:%S"), "heard": heard,
           "understood_as": li.get("command", ""), "kind": li.get("kind", ""), "ai_why": li.get("why", ""),
           "skill": core.LAST_ACTION.get("skill", ""), "reply": (reply or "")[:300], "reason": reason}
    try:
        with core.file_lock, path.open("a", encoding="utf-8") as f:
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")
    except OSError:
        log.exception("архив ошибок не записан")


def check(source: str, user: str, reply: str) -> None:
    """Вызывается после каждого ответа: голосовая команда не выполнена — в архив."""
    if source != "голос" or not user or not LIVE:
        return
    import core
    li = _fresh()
    try:
        _check(core, li, user, reply)
    finally:
        LAST.clear()                                  # понимание одной фразы не переносится на следующую


def _fresh() -> dict:
    """Понимание текущей фразы (фраза могла чуть измениться по дороге: «пожалуйста» убирается)."""
    return LAST if time.time() - LAST.get("at", 0) < 90 else {}


def _check(core, li: dict, user: str, reply: str) -> None:
    if li.get("kind") == "noise":
        record(user, reply, "Gemini: это не обращение к Джарвису (шум, видео, чужая речь) — промолчал")
    elif core.LAST_ACTION.get("failed"):
        record(user, reply, "навык сообщил о неудаче")
    elif reply and FAIL_RX.search(reply):
        record(user, reply, "Джарвис ответил, что не смог")
    elif not reply and li.get("kind") == "command":
        record(user, reply, "команду понял, но никто её не выполнил (пустой ответ)")
    elif li and not li.get("understood", True):
        record(user, reply, "Gemini не понял, чего вы хотите: " + (li.get("why") or ""))


def read(limit: int = 50) -> list[dict]:
    path, _ = _files()
    if not path.exists():
        return []
    out = []
    for line in path.read_text(encoding="utf-8").splitlines()[-limit:]:
        try:
            out.append(json.loads(line))
        except ValueError:
            continue
    return out


def write_markdown() -> str:
    """Читаемая копия архива: таблица, свежие сверху."""
    _, md = _files()
    rows = read(500)[::-1]
    cell = lambda s: str(s or "—").replace("|", "/").replace("\n", " ")[:160]  # noqa: E731
    lines = ["# Архив ошибок Джарвиса", "",
             "Голосовые команды, которые Джарвис не понял или не выполнил. Свежие сверху. "
             f"Обновлено {dt.datetime.now():%d.%m.%Y %H:%M}.", "",
             "| Когда | Вы сказали | Как понял Gemini | Что ответил Джарвис | Почему не сделано |", "|---|---|---|---|---|"]
    for r in rows:
        lines.append(f"| {cell(r.get('time'))[5:16]} | {cell(r.get('heard'))} | {cell(r.get('understood_as'))} | "
                     f"{cell(r.get('reply'))} | {cell(r.get('reason'))} |")
    md.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return str(md)
