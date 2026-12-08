"""Самообучение по-взрослому: «ты ошибся, надо было X» — и урок сохранён.

Встроенный детектор поправок записывает, ЧТО вы поправили. Этот модуль добавляет
вторую половину: ЧТО нужно было сделать. Вы говорите «ты ошибся, надо было включить
Яндекс Музыку» — Джарвис связывает фразу, свой неправильный ответ и правильное
действие в один урок. Дальше урок попадает в промпт мозгу (learning/reflection
уже умеет подмешивать их) и в список «мои уроки».

Команды:
  «ты ошибся, надо было X»        — урок целиком, одной фразой
  «ты не так понял»               — Джарвис спросит «а что нужно было сделать?»
  «надо было X»                   — ответ на этот вопрос (запоминает до 10 минут)
  «запомни правило: X»            — правило без конкретной фразы
  «мои уроки»                     — список
  «забудь урок про X»             — урок закрыт
"""

from __future__ import annotations

import re
import time

import core
from core import Ctx, skill

AWAIT_S = 600          # сколько минут Джарвис держит в голове «а что надо было сделать?»
_AWAIT: dict = {}      # {"at": ts} — ждём «надо было …»


def _last_exchange() -> tuple[str, str]:
    h = core.read_history(1)
    if not h:
        return "", ""
    return h[-1].get("user", ""), h[-1].get("reply", "")


def store_lesson(trigger: str, wrong: str, right: str) -> int:
    from learning import store
    return store.add_lesson(trigger, wrong, right, context="поправка владельца", severity=0.7)


_INF = (("ить", ("и", "ь")), ("ать", ("ай",)), ("ять", ("яй",)), ("ыть", ("ой",)), ("еть", ("и",)), ("уть", ("и",)))


def command_forms(right: str) -> list[str]:
    """«включить яндекс музыку» → [«включи …», «включь …», «включить …»]: поправку говорят инфинитивом, команды —
    повелительным наклонением."""
    words = right.strip().split()
    out = []
    if words:
        w = words[0].lower()
        for end, subs in _INF:
            if w.endswith(end):
                out += [" ".join([w[: -len(end)] + sub] + words[1:]) for sub in subs]
    return out + [right.strip()]                 # повелительная форма — первой: так звучат команды


def teach_rule(trigger: str, right: str, lang: str = "ru") -> str:
    """Поправка → проверенное правило (learning/rules): фраза сразу делает правильное, если проверки прошли."""
    if not trigger or lang != "ru":
        return ""
    try:
        import tool_registry
        from learning import rules
        forms = command_forms(right)
        means = next((f for f in forms if tool_registry.match(f)), forms[0])
        h = core.read_history(1)
        wrong_skill = h[-1].get("skill", "") if h else ""
        return rules.say(rules.propose(trigger, means, wrong_skill=wrong_skill, source="correction"))
    except Exception:  # noqa: BLE001 — урок уже сохранён; правило — дополнительно
        import logging
        logging.getLogger("jarvis.corrections").exception("rule from correction")
        return ""


def forget_lesson(word: str) -> bool:
    """Закрыть урок, в котором встречается слово. Вернуло ли что-то."""
    from learning import store
    hit = False
    with store._LOCK, store._conn() as con:
        for row in con.execute("SELECT id, trigger_text, right_action FROM lessons WHERE resolved = 0").fetchall():
            blob = (row["trigger_text"] + " " + row["right_action"]).lower()
            if word.lower() in blob:
                con.execute("UPDATE lessons SET resolved = 1 WHERE id = ?", (row["id"],))
                hit = True
    return hit


def lesson_from_correction(trigger: str, wrong: str, right: str, lang: str = "ru") -> str:
    """Готовая реплика Джарвиса на сохранённый урок (чистая функция для тестов)."""
    return core.pick(lang,
        ru=(f"Понял, виноват: в следующий раз «{right}». Урок сохранён: «{trigger}» → {right}." if trigger
            else f"Понял: в следующий раз «{right}». Урок сохранён."),
        en=(f"Got it, my fault: next time I'll do \"{right}\". Lesson saved: \"{trigger}\" → {right}." if trigger
            else f"Got it: next time I'll do \"{right}\". Lesson saved."),
        ja=(f"分かりました。次回は「{right}」にします。レッスン保存： 「{trigger}」→ {right}。" if trigger
            else f"分かりました。次回は「{right}」にします。レッスンを保存しました。"),
    )


# ---------------------------------------------------------------------------
# Skills
# ---------------------------------------------------------------------------

@skill(
    "corrections.wrong",
    title={"ru": "Ты ошибся (начать урок)", "uz": "Xato qilding",
           "en": "You got it wrong (start a lesson)", "ja": "間違えた（レッスン開始）"},
    patterns={"ru": [r"^(?:джарвис,? )?ты (?:ошибся|не так понял|неправильно|сделал не то|опять ошибся)",
                     r"^(?:джарвис,? )?нет,? ты (?:не так понял|ошибся)"],
              "uz": [r"sen (?:xato|notogri)"],
              "en": [r"^(?:jarvis,? )?you (?:got it wrong|got that wrong|misunderstood|made a mistake|got it wrong again)",
                     r"^no,? you (?:got it wrong|misunderstood)",
                     r"^that(?: s| is) not what i (?:said|meant|asked for)"],
              "ja": [r"^(?:ジャービス[、,]?\s*)?(?:間違|ちが)えた(?:よ)?(?:ね)?$",
                     r"^(?:違|ちが)う(?:よ|ね)?$",
                     r"^(?:聞|き)き(?:違|ちが)えた(?:よ)?$",
                     r"^(?:理解|りかい)が(?:違|ちが)う(?:よ)?$",
                     r"^それ違う(?:よ|ね)?$"]},
    examples={"ru": ["Ты ошибся", "Ты не так понял"], "uz": ["Sen xato qilding"],
              "en": ["You got it wrong", "That's not what I asked for"], "ja": ["間違えた", "違うよ", "それ違う"]},
    priority=4,
)
def wrong_skill(ctx: Ctx) -> str:
    trigger, was = _last_exchange()
    right = ""
    m = re.search(r"надо было (.+)$", ctx.norm)
    m = m or re.search(r"you (?:should have|were supposed to|needed to) (.+)$", ctx.norm)
    m = m or re.search(r"(.+?)(?:する|やる)べきだった", ctx.norm)
    if m:
        right = m.group(1)
    elif ctx.match:
        pass
    _AWAIT.clear()
    if right and trigger:
        store_lesson(trigger, was, right)
        return lesson_from_correction(trigger, was, right, ctx.lang) + teach_rule(trigger, right, ctx.lang)
    _AWAIT["at"] = time.time()
    _AWAIT["trigger"] = trigger
    _AWAIT["wrong"] = was
    return ctx.t("Да, мой косяк. Что нужно было сделать? Скажите «надо было …»",
                 "Ha, xato qildim. Nima qilish kerak edi?",
                 "Yes, my bad. What should I have done? Say \"you should have …\"",
                 "はい、私のミスです。何をすべきでしたか？「〜するべきだった」と言ってください。")


@skill(
    "corrections.right",
    title={"ru": "Надо было X (закончить урок)", "uz": "Kerak edi …",
           "en": "You should have X (finish the lesson)", "ja": "〜するべきだった（レッスン完了）"},
    patterns={"ru": [r"^(?:надо было|нужно было|я имел в виду) (.+)$"],
              "uz": [r"^(?:kerak edi|nazarda tutdim) (.+)$"],
              "en": [r"^you (?:should have|were supposed to|needed to) (.+)$",
                     r"^i (?:meant|wanted) (?:you to )?(.+)$"],
              "ja": [r"^(.+?)べきだった(?:よ|ね)?$"]},
    examples={"ru": ["Надо было включить Яндекс Музыку"], "uz": ["Kerak edi Yandex musiqani yoqish"],
              "en": ["You should have turned on Yandex Music"], "ja": ["ヤンデックスミュージックをつけるべきだった"]},
    priority=4,
)
def right_skill(ctx: Ctx) -> str:
    right = ctx.group(1)
    if _AWAIT and time.time() - _AWAIT.get("at", 0) < AWAIT_S:
        trigger, was = _AWAIT.get("trigger", ""), _AWAIT.get("wrong", "")
        _AWAIT.clear()
    else:
        trigger, was = _last_exchange()
        _AWAIT.clear()
    store_lesson(trigger, was, right)
    return lesson_from_correction(trigger, was, right, ctx.lang) + teach_rule(trigger, right, ctx.lang)


@skill(
    "corrections.rule",
    title={"ru": "Запомнить правило", "uz": "Qoidani eslab qol",
           "en": "Remember a rule", "ja": "ルールを覚えて"},
    patterns={"ru": [r"^запомни правило[,:]?\s*(.+)$", r"^правило[,:]?\s*(.+)$"],
              "uz": [r"^qoida[:]? (.+)$"],
              "en": [r"^remember (?:the )?rule[:]??\s*(.+)$"],
              "ja": [r"^(?:ルール|決まり)を?(?:覚えて|記憶して)[：:]?\s*(.+)$"]},
    examples={"ru": ["Запомни правило: громкость только в плеере"], "uz": ["Qoida: ovoz faqat pleyerda"],
              "en": ["Remember the rule: volume only in the player"], "ja": ["ルールを覚えて：音量はプレーヤーだけ"]},
    priority=4,
)
def rule_skill(ctx: Ctx) -> str:
    rule = ctx.group(1)
    store_lesson("правило", "", rule)
    return ctx.t(f"Запомнил правило: {rule}.", f"Qoidani eslab qoldim: {rule}.",
                 f"I've memorised the rule: {rule}.", f"ルールを覚えました：{rule}。")


@skill(
    "corrections.list",
    title={"ru": "Мои уроки (что Джарвис запомнил)", "uz": "Mening saboqlarim",
           "en": "My lessons (what Jarvis memorised)", "ja": "私のレッスン（ジャーヴィスが覚えたこと）"},
    patterns={"ru": [r"^мои уроки$", r"какие уроки (?:у тебя|ты запомнил)", r"покажи уроки"],
              "uz": [r"qanday saboqlar"],
              "en": [r"^my lessons$", r"what lessons (?:do you|have you) (?:memorised|learned|remember)",
                     r"^show (?:me )?(?:your |the )?lessons$"],
              "ja": [r"^(?:私|わたし)の?(?:レッスン|教訓)$", r"^(?:何|どんな)(?:レッスン|教訓)を?(?:覚えた|覚えて)(?:いる|います)?(?:か)?$"]},
    examples={"ru": ["Мои уроки"], "uz": ["Qanday saboqlar bor?"],
              "en": ["My lessons"], "ja": ["私のレッスン"]},
    priority=4,
)
def list_skill(ctx: Ctx) -> str:
    from learning import store
    rows = store.lessons(8)
    if not rows:
        return ctx.t("Уроков пока нет: ошибок не было или вы их не поправляли.",
                     "Saboqlar hozircha yo'q.",
                     "No lessons yet: there were no mistakes, or you didn't correct them.",
                     "まだレッスンはありません：間違いがなかったか、訂正されませんでした。")
    lines = [f"«{r['trigger_text'][:60]}» → {r['right_action'][:60]}"
             f"{' (' + str(r['occurrence_count']) + ' раз)' if r['occurrence_count'] > 1 else ''}"
             for r in rows]
    return ctx.t("Мои уроки: ", "Saboqlarim: ", "My lessons: ", "私のレッスン：") + ". ".join(lines) + "."


@skill(
    "corrections.forget",
    title={"ru": "Забыть урок", "uz": "Saboqni unutish", "en": "Forget a lesson", "ja": "レッスンを忘れて"},
    patterns={"ru": [r"^(?:забудь|отмени) урок(?: про|) ?(.*)$"],
              "uz": [r"^saboqni unut (.+)$"],
              "en": [r"^forget (?:the )?lesson(?: about| on|:)? ?(.*)$"],
              "ja": [r"^(?:レッスン|教訓)を?(?:忘れて|削除して)(?:について|:|\s)\s*(.*)$"]},
    examples={"ru": ["Забудь урок про громкость"], "uz": ["Saboqni unut yandex musiqa"],
              "en": ["Forget the lesson about the volume"], "ja": ["レッスンを忘れて：音量"]},
    priority=4,
)
def forget_skill(ctx: Ctx) -> str:
    word = ctx.group(1).strip()
    if not word:
        return ctx.t("Про что забыть? Скажите «забудь урок про громкость».",
                     "Nimani unutish kerak?",
                     "Forget what? Say \"forget the lesson about the volume\".",
                     "何を忘れますか？「〇〇のレッスンを忘れて」と言ってください。")
    if forget_lesson(word):
        return ctx.t(f"Забыл урок про «{word}».", f"«{word}» saboqini unutdim.",
                     f"I've forgotten the lesson about \"{word}\".", f"「{word}」のレッスンを忘れました。")
    return ctx.t(f"Урока про «{word}» и не было.", f"«{word}» saboqi yo'q edi.",
                 f"There was no lesson about \"{word}\".", f"「{word}」のレッスンはありませんでした。")
