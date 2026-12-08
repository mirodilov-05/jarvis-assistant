"""Голосом в поиск или в чат ИИ любой открытой программы — и «ищи» / «делай» / «отправь», когда скажете.

  «Напиши в поиске котики» → вписал (ещё не ищет)      → «Ищи» / «Искать» / «Делай» / «Отправь» → Enter
  «Введи как приготовить плов и ищи»                     — сразу с поиском
  «Спроси здесь, что такое инфляция»                    — в открытом чате ИИ (ChatGPT, DeepSeek, Gemini, Алиса…) и отправить
  «Пиши» / «Диктуй» / «Режим ввода»                      — диктовка: каждая следующая фраза (без «Джарвис») печатается в поле;
        «ищи / делай / отправь» — Enter и конец диктовки; «сотри слово», «очисти поле», «стоп» — как скажете.
Поле выбирается само: то, где курсор, или поиск / промпт / сообщение на странице; окно Джарвиса пропускается.
Каждый шаг проверяется: после ввода Джарвис читает поле обратно, после «ищи» — смотрит, что страница отреагировала.
"""
from __future__ import annotations

import re
import time

import appctl
import core
from core import Ctx, skill

AI_TITLE = re.compile(r"chatgpt|chat gpt|deepseek|gemini|claude|copilot|perplexity|grok|gigachat|алиса|qwen|mistral|"
                      r"нейросет|yandexgpt|шедеврум", re.I)
SUBMIT = r"(?:ищи|искать|ищем|поиск|найди|делай|сделай|давай|отправь|отправляй|отправить|поехали|жми|ввод|энтер|enter|го|выполняй|запускай|жми ввод|нажми ввод)"
SUBMIT_RX = re.compile(rf"^(?:джарвис )?{SUBMIT}(?: это| его| поиск| запрос| вопрос)?$")
TAIL_SUBMIT = re.compile(r"[\s,]+(?:и |а потом |потом |затем )?(?:ищи|искать|отправь|отправляй|делай)$", re.I)   # «…и ищи»
END_RX = re.compile(r"^(?:джарвис )?(?:стоп|хватит|всё|все|закончи(?: ввод| диктовку)?|выйди из (?:ввода|диктовки)|конец (?:ввода|диктовки)|отмена)$")
CLEAR_RX = re.compile(r"^(?:джарвис )?(?:очисти(?: поле| всё| все)?|сотри всё|сотри все|удали всё|удали все)$")
UNDO_RX = re.compile(r"^(?:джарвис )?(?:сотри|удали)(?: последнее)? слово$")
FRESH = 180.0           # «ищи» без поля, в которое Джарвис только что писал, — не наше
IDLE = 90.0             # диктовка сама закрывается после полутора минут тишины
INPUT: dict = {"hwnd": 0, "at": 0.0, "dictate": False, "typed": 0, "ai": False}
NO_WINDOW = "Не вижу окна программы спереди, сэр. Откройте её и повторите."


def _field(hwnd: int, want: str = ""):
    snap = appctl.snapshot(hwnd)
    return snap, appctl.main_input(snap, want)


def _clean(s: str) -> str:
    return re.sub(r"\s+", " ", s or "").strip().lower()


def write(text: str, replace: bool = True, want: str = "") -> tuple[bool, str]:
    """Вписать в главное поле окна спереди. (успех, ответ)."""
    hwnd = appctl.target_window()
    if not hwnd:
        return False, NO_WINDOW
    got = ""
    for attempt in range(2):                            # страница ещё грузится и перерисовала поле — второй заход
        snap, c = _field(hwnd, want)
        if c is None:
            if attempt:
                break
            return False, f"В окне «{snap.title[:40]}» не вижу поля для ввода. Щёлкните в поле поиска и повторите."
        try:
            appctl.type_into(hwnd, c, text, replace)
        except Exception as e:  # noqa: BLE001
            core.log.warning("app input failed: %s", e)
            return False, "Поле нашёл, но вписать не получилось."
        INPUT.update(hwnd=hwnd, at=time.time(), ai=bool(AI_TITLE.search(snap.title)))
        appctl.sleep(0.2)
        got = _clean(appctl.read_text(c))
        if _clean(text) in got:
            INPUT["seen"] = True
            return True, ""
        core.log.info("app input: read back %r instead of %r (attempt %d)", got[:60], text[:60], attempt + 1)
        appctl.sleep(0.8)
    if got:
        return False, "Вписал, но в поле вижу другой текст. Проверьте на экране."
    INPUT["seen"] = False
    return True, ""                                     # поле не отдаёт свой текст (так бывает) — проверить нечем


def send() -> str:
    hwnd = INPUT["hwnd"]
    if not hwnd or appctl.target_window() != hwnd:
        INPUT.update(hwnd=0, dictate=False)
        return "Окно, куда я писал, уже не спереди. Скажите, что написать, ещё раз."
    snap, c = _field(hwnd)
    if c is None:
        return "Поле ввода пропало, сэр."
    if INPUT.get("seen") and not _clean(appctl.read_text(c)):
        INPUT.update(hwnd=0, dictate=False, typed=0)
        return "Поле опустело — страница, похоже, перезагрузилась. Скажите, что написать, ещё раз."
    before = snap.signature()
    try:
        appctl.submit(hwnd, c)
    except Exception as e:  # noqa: BLE001
        core.log.warning("app submit failed: %s", e)
        return "Не получилось нажать Enter в поле."
    ai = INPUT["ai"]
    INPUT.update(hwnd=0, dictate=False, typed=0)
    for _ in range(6):                                  # до 3 с: страница должна отреагировать
        appctl.sleep(0.5)
        if appctl.target_window() != hwnd or appctl.snapshot(hwnd).signature() != before:
            return "Отправил." if ai else "Ищу."
    return "Нажал Enter, но окно не отреагировало. Возможно, поле ждёт ещё что-то."


# ---- одной фразой -------------------------------------------------------------------------------------------------

_WHERE = r"(?:здесь|тут|в поиск\w*|в строк\w* поиска|в поисков\w* строк\w*|в поисковик\w*|в чат\w*|в поле ввода|в промпт\w*|нейросети|в нейросеть|ии)"


@skill("app.type", title={"ru": "Голосом в поиск или чат ИИ открытой программы («ищи» / «отправь» — Enter)"},
       patterns={"ru": [rf"^(?:джарвис )?(?:напиши|пиши|введи|впиши|набери|вбей) {_WHERE}\s*[:,]?\s+(?P<t>.+)$",
                        r"^(?:джарвис )?(?:введи|впиши|набери|вбей)(?! в поле )\s*[:,]?\s+(?P<t>.+)$"]},
       examples={"ru": ["Напиши в поиске котики", "Введи как приготовить плов и ищи"]}, priority=2)
def type_skill(ctx: Ctx) -> str:
    raw = re.search(rf"(?:напиши|пиши|введи|впиши|набери|вбей)(?: {_WHERE})?\s*[:,]?\s+(.+)$", ctx.text, re.I)
    text = (raw.group(1) if raw else ctx.match.group("t")).strip(" .«»\"")
    go = bool(TAIL_SUBMIT.search(text))
    text = TAIL_SUBMIT.sub("", text).strip(" ,.")
    if not text:
        return "Что написать, сэр?"
    ok, why = write(text, want="search" if re.search(r"поиск", ctx.norm) else "")
    if not ok:
        return why
    if go:
        return send()
    core.FOLLOWUP.set()                                 # «ищи» можно сказать без «Джарвис»
    return f"Написал «{text}». Скажите «ищи» или «отправь»."


@skill("app.ask", title={"ru": "Спросить нейросеть, открытую на экране (ChatGPT, DeepSeek, Gemini, Алиса…)"},
       patterns={"ru": [r"^(?:джарвис )?(?:спроси|задай вопрос|напиши запрос)(?: у него| у нее| у неё| здесь| тут| в чате| у нейросети| у ии| у чата)?\s*[:,]?\s+(?P<t>.+)$"]},
       examples={"ru": ["Спроси здесь, что такое инфляция"]}, priority=2)
def ask_skill(ctx: Ctx):
    hwnd = appctl.target_window()
    if not hwnd or not AI_TITLE.search(appctl.snapshot(hwnd).title):
        return None                                     # нейросеть не открыта: вопрос — самому Джарвису
    raw = re.search(r"(?:спроси|задай вопрос|напиши запрос)(?: у него| у нее| у неё| здесь| тут| в чате| у нейросети| у ии| у чата)?\s*[:,]?\s+(.+)$", ctx.text, re.I)
    text = (raw.group(1) if raw else ctx.match.group("t")).strip(" .«»\"")
    ok, why = write(text)
    return send() if ok else why


@skill("app.submit", title={"ru": "«Ищи» / «Делай» / «Отправь» — Enter в поле, куда Джарвис только что писал"},
       patterns={"ru": [SUBMIT_RX.pattern]}, examples={"ru": ["Ищи"]}, priority=1)
def submit_skill(ctx: Ctx):
    if not INPUT["hwnd"] or time.time() - INPUT["at"] > FRESH:
        return None                                     # Джарвис никуда не писал: «давай», «поиск» — чужие слова
    return send()


# ---- диктовка -----------------------------------------------------------------------------------------------------

@skill("app.dictate", title={"ru": "Диктовка в поле открытой программы до «ищи» / «отправь»"},
       patterns={"ru": [r"^(?:джарвис )?(?:пиши|диктуй|режим ввода|буду диктовать|пиши сюда|диктую|начни ввод|печатай под диктовку)$"]},
       examples={"ru": ["Режим ввода", "Пиши"]}, priority=0)
def dictate_skill(ctx: Ctx) -> str:
    hwnd = appctl.target_window()
    if not hwnd:
        return NO_WINDOW
    snap, c = _field(hwnd)
    if c is None:
        return f"В окне «{snap.title[:40]}» не вижу поля для ввода. Щёлкните в поле поиска и повторите."
    INPUT.update(hwnd=hwnd, at=time.time(), dictate=True, typed=0, ai=bool(AI_TITLE.search(snap.title)))
    core.FOLLOWUP.set()
    return "Диктуйте. «Ищи» или «отправь» — Enter, «стоп» — закончить."


def _intercept(text: str, lang: str, source: str):
    if not INPUT["dictate"]:
        return None
    if time.time() - INPUT["at"] > IDLE:
        INPUT.update(dictate=False)
        return None
    n = core.normalize(text, "ru").strip(" .!?")
    INPUT["at"] = time.time()
    if END_RX.match(n):
        INPUT.update(dictate=False, hwnd=0)
        return "Ввод закончил."
    if SUBMIT_RX.match(n):
        return send()
    if CLEAR_RX.match(n):
        hwnd = INPUT["hwnd"]
        _, c = _field(hwnd) if hwnd else (None, None)
        if c is not None:
            appctl.type_into(hwnd, c, "", replace=True)
            import keyboard
            keyboard.send("backspace")
        INPUT["typed"] = 0
        core.FOLLOWUP.set()
        return "Очистил."
    if UNDO_RX.match(n):
        import keyboard
        appctl.focus(INPUT["hwnd"])
        keyboard.send("ctrl+backspace")
        core.FOLLOWUP.set()
        return ""
    phrase = text.strip()
    tail = bool(TAIL_SUBMIT.search(phrase))
    phrase = TAIL_SUBMIT.sub("", phrase).strip()
    if INPUT["typed"] and phrase:
        phrase = " " + phrase
    ok, why = write(phrase, replace=False) if phrase else (True, "")
    if not ok:
        INPUT.update(dictate=False)
        return why
    INPUT["typed"] += 1
    INPUT["dictate"] = True
    if tail:
        return send()
    core.FOLLOWUP.set()
    return ""


core.INTERCEPTS.append(_intercept)
core._LONG_OK.update({"app.type", "app.ask", "app.submit", "app.dictate"})
