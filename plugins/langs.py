"""Language switching: Jarvis answers in Russian, Uzbek, English or Japanese.

«Переключи на английский» · "switch to english" · 「日本語にして」 · "tilni inglizchaga"
In "auto" (the default) Jarvis answers in the language that was spoken — show it
to a teacher: speak English, get English; switch to Japanese, get Japanese,
with no settings touched. A switch fixes the reply language until «авто» /
"language auto" / 「言語を自動で」 turns it back. Switching also teaches the
microphone the new language (it is added to voice.languages), so it is both
spoken AND understood. See core.user_lang() — every reply goes through it.
"""

import re

import core
from core import Ctx, skill

# the language word in any of the four languages -> its code
_NAMED = [
    ("ru", r"русс\w*|по[- ]русски|по[- ]русском|на русском|russian|русском|ロシア語|ろしあご"),
    ("uz", r"узбек\w*|по[- ]узбекски|узбекском|o'?zbek\w*|ozbek\w*|uzbek|ウズベク語|うずべくご"),
    ("en", r"английск\w*|по[- ]английски|английском|на английском|english|ingliz\w*|英語|えいご"),
    ("ja", r"японск\w*|по[- ]японски|японском|на японском|japanese|yapon\w*|日本語|にほんご"),
]

# one alternation of every language word, for embedding into the command patterns themselves:
# a switch command must never swallow «включи музыку» / "switch on the tv" — the captured
# tail has to be an actual language word, otherwise the phrase belongs to another skill.
_LANG_ALT = "|".join(words for _c, words in _NAMED)


def _code(name: str) -> str | None:
    """«английский» / "english" / 「日本語」 / "inglizchaga" (uz suffixes included) -> the code."""
    low = name.lower().strip()
    for cand in (low, re.sub(r"(chaga|cha|ga|dan|da|ni|ta)$", "", low)):
        for code, words in _NAMED:
            if re.fullmatch(words, cand):
                return code
    return None


def _enable_stt(code: str) -> None:
    """A language you switched to must also be understood when it is spoken."""
    try:
        stt = [lg for lg in core.setting("voice", "languages", ["ru"]) or ["ru"]]
        if code not in stt:
            core.save_setting("voice", "languages", [*stt, code])
    except Exception:  # noqa: BLE001 — switching must never fail because of settings
        pass


@skill(
    "langs.set",
    title={"ru": "Переключить язык ответов (русский/английский/японский/узбекский)",
           "uz": "Javob tilini almashtirish", "en": "Switch the reply language",
           "ja": "応答言語を切り替える"},
    patterns={
        "ru": [rf"^(?:переключи|смени|поставь|установи|включи)(?: язык)?(?: на)? ({_LANG_ALT})(?: язык)?$",
               r"^(?:говори|отвечай)(?: только)? по[- ](?:русски|английски|японски|узбекски|русском|английском|японском|узбекском)(?: язык)?$"],
        "en": [rf"^(?:switch|change|set)(?: the)? ?(?:language )?(?:to )?({_LANG_ALT})(?: language)?$",
               rf"^(?:speak|talk|answer|reply)(?: only)? (?:in )?({_LANG_ALT})(?: only| language)?$"],
        "ja": [rf"^言語を?({_LANG_ALT})(?:に)?(?:切り替え|変更|にし)て?(?:ください|くれ)?$",
               rf"^({_LANG_ALT})(?:に)?(?:切り替えて|にして|で話してください)$"],
        "uz": [rf"^tilni ({_LANG_ALT})(?: tiliga| tilida)?(?: otkaz| ozgartir| qil)?$",
               rf"^({_LANG_ALT}) tilida(?: gapir| gapirish)$"],
    },
    examples={"ru": ["Переключи на английский", "Говори по-японски"],
              "uz": ["Tilni inglizchaga o'tkaz"],
              "en": ["Switch to Japanese", "Speak English"],
              "ja": ["日本語に切り替えて", "英語にして"]},
    priority=8,          # before the free-word skills: a language name is not an app to open
)
def set_lang(ctx: Ctx) -> str | None:
    code = _code(ctx.group(1))
    if not code and not ctx.group(1):                  # «говори по-японски»: the language is inside the phrase, not in a group
        for word in re.findall(r"[а-яa-z]+", ctx.norm):
            code = _code(re.sub(r"(ски|ском)$", "ский", word))
            if code:
                break
    if not code:
        return None            # «включи музыку» / "start music" goes on to the other skills
    core.set_reply_lang(code)
    _enable_stt(code)
    # the confirmation is spoken in the NEW language — that's how you hear it worked
    return core.pick(code,
                     ru=f"Теперь отвечаю {core.LANG_TITLES[code]['ru']}.",
                     uz=f"Endi {core.LANG_TITLES[code]['uz']}.",
                     en=f"Speaking {core.LANG_TITLES[code]['en']} from now on.",
                     ja=f"これから{core.LANG_TITLES[code]['ja']}話します。")


@skill(
    "langs.auto",
    title={"ru": "Язык — автоматически (отвечать на языке речи)",
           "uz": "Til — avtomatik", "en": "Language — auto", "ja": "言語 — 自動"},
    patterns={
        "ru": [r"^(?:язык )?авто(?:матически)?$", r"^определяй язык сам(?:остоятельно)?$",
               r"^(?:переключи|поставь) язык на авто(?:матически)?$"],
        "en": [r"^(?:switch|set) language (?:to )?auto(?:matic)?$", r"^language auto$", r"^auto language$"],
        "ja": [r"^言語を?自動(?:的に)?(?:に切り替えて|にして)$", r"^言語は?自動$"],
        "uz": [r"^til(?:ni)? avtomatik(?: qil| tarzda)?$"],
    },
    examples={"ru": ["Язык авто"], "uz": ["Til avtomatik"], "en": ["Language auto"], "ja": ["言語を自動にして"]},
    priority=8,
)
def auto_lang(ctx: Ctx) -> str:
    core.set_reply_lang("auto")
    return ctx.t(
        "Отвечаю на том языке, на котором вы говорите.",
        "Gapirgan tilingizda javob beraman.",
        "I'll answer in whatever language you speak.",
        "話された言語で答えます。")


@skill(
    "langs.status",
    title={"ru": "Какой сейчас язык", "uz": "Hozir qaysi til", "en": "What language is on", "ja": "今の言語は"},
    patterns={
        "ru": [r"^на каком языке (?:ты )?(?:сейчас )?(?:говоришь|отвечаешь)$", r"^какой (?:сейчас )?язык$"],
        "en": [r"^what language (?:are you )?(?:speaking|using|answering in)(?: now)?$",
               r"^(?:which|what) language is (?:this|on)$", r"^(?:which|what) language$"],
        "ja": [r"^今何語で話して(?:います|る)?(?:か)?$", r"^何語で話して(?:います|る)?(?:か)?$", r"^今?何語(?:ですか|かな)?$"],
        "uz": [r"^hozir qaysi tilda(?: gapirasan| javob berasan)?$"],
    },
    examples={"ru": ["Какой сейчас язык?"], "uz": ["Hozir qaysi tilda gapirasan"],
              "en": ["What language are you speaking?"], "ja": ["今何語で話していますか？"]},
    priority=8,
)
def status_lang(ctx: Ctx) -> str:
    fixed = core.reply_lang()
    if fixed in core.LANGS:
        return ctx.t(
            f"Сейчас отвечаю {core.LANG_TITLES[fixed]['ru']}. Скажите «язык авто», чтобы я следовал вашей речи.",
            f"Hozir {core.LANG_TITLES[fixed]['uz']}. «Til avtomatik» desangiz, gapirgan tilingizda javob beraman.",
            f"Answering in {core.LANG_TITLES[fixed]['en']} now. Say \"language auto\" to follow your speech.",
            f"今は{core.LANG_TITLES[fixed]['ja']}答えています。「言語を自動にして」で自動に戻ります。")
    return ctx.t(
        "Язык — автоматический: отвечаю на том, на котором вы говорите. Понимаю русский, узбекский, "
        "английский и японский. Скажите «переключи на английский» или「日本語にして」.",
        "Til avtomatik: gapirgan tilingizda javob beraman. Rus, o'zbek, ingliz va yapon tillarini tushunaman.",
        "Language is on auto: I answer in whatever you speak. I understand Russian, Uzbek, English and Japanese. "
        "Say \"switch to russian\" or 「日本語にして」.",
        "言語は自動です。話された言語で答えます。ロシア語・ウズベク語・英語・日本語が分かります。「英語にして」のように切り替えもできます。")


@skill(
    "langs.list",
    title={"ru": "Какие языки ты знаешь", "uz": "Qaysi tillarni bilasan",
           "en": "What languages do you know", "ja": "何語が話せますか"},
    patterns={
        "ru": [r"^какие? языки? (?:ты )?(?:знаешь|понимаешь|умеешь)$", r"^какими? языками? (?:ты )?владеешь$"],
        "en": [r"^what languages (?:do|can) you (?:know|speak|understand)$", r"^which languages (?:do|can) you know$"],
        "ja": [r"^何語(?:が|を)?(?:話せ|分かり|わかり)(?:ます|る)?(?:か)?$", r"^どんな言語が話せ(?:ます|る)?(?:か)?$"],
        "uz": [r"^qaysi tillarni (?:bilasan|tushunasan)$", r"^qanday tillarni bilasan$"],
    },
    examples={"ru": ["Какие языки ты знаешь?"], "uz": ["Qaysi tillarni bilasan?"],
              "en": ["What languages do you know?"], "ja": ["何語が話せますか？"]},
    priority=8,
)
def list_langs(ctx: Ctx) -> str:
    return ctx.t(
        "Понимаю и говорю на русском, узбекском, английском и японском. Отвечаю на языке вашей речи, "
        "а «переключи на английский» или「日本語にして」фиксирует язык ответов.",
        "Rus, o'zbek, ingliz va yapon tillarini tushunaman va gapiraman.",
        "I understand and speak Russian, Uzbek, English and Japanese. I follow the language you speak; "
        "\"switch to english\" or 「日本語にして」 fixes the reply language.",
        "ロシア語・ウズベク語・英語・日本語を理解して話せます。話された言語で答えます。「英語にして」で固定もできます。")
