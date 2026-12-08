"""Greeting when Jarvis starts (Windows logon) and when you say hello.

"Добрый вечер, сэр. У вас 3 открытых дела... В Ташкенте 10 градусов. Чем займёмся?"
Settings: [assistant] greet_on_start, greeting_lang, honorific_ru, honorific_uz.
"""

import random

import core
from core import Ctx, skill


def _part_of_day(lang: str) -> str:
    h = core.now().hour
    if lang == "ru":
        return "Доброй ночи" if h < 5 or h >= 23 else "Доброе утро" if h < 12 else "Добрый день" if h < 17 else "Добрый вечер"
    if lang == "en":
        return "Good night" if h < 5 or h >= 23 else "Good morning" if h < 12 else "Good afternoon" if h < 17 else "Good evening"
    if lang == "ja":
        return "おやすみなさい" if h < 5 or h >= 23 else "おはようございます" if h < 12 else "こんにちは" if h < 17 else "こんばんは"
    return "Xayrli tun" if h < 5 or h >= 23 else "Xayrli tong" if h < 12 else "Xayrli kun" if h < 17 else "Xayrli kech"


def _weather_line(lang: str) -> str:
    try:
        mod = __import__("jarvis_plugin_weather")
        city = core.CONFIG.get("weather", {}).get("city", "Tashkent")
        return " " + mod.short_weather(city, lang)
    except Exception:  # noqa: BLE001
        return ""


def greeting(lang: str, with_weather: bool = True) -> str:
    a = core.CONFIG.get("assistant", {})
    mode = core.mode()
    name = a.get("user_name", "")
    try:
        tasks = __import__("jarvis_plugin_tasks").summary(lang)
    except Exception:  # noqa: BLE001
        tasks = ""
    weather = _weather_line(lang) if with_weather and a.get("greeting_weather", True) else ""
    if mode == "work":   # just the facts
        return (f"На связи. {tasks}{weather}" if lang == "ru" else f"Aloqadaman. {tasks}{weather}" if lang == "uz"
                else f"Ready. {tasks}{weather}" if lang == "en" else f"準備できました。{tasks}{weather}").strip()
    if mode == "friend":
        if lang == "ru":
            hi = random.choice(["Привет", "Здорово", "Хей", "О, привет"]) + (f", {name}" if name else "")
            mood = random.choice(["У меня всё отлично, спасибо, что спросил.", "Всё супер, рад тебя слышать!",
                                  "Отлично! Как сам?", "Всё хорошо, на связи как всегда."])
            ask = random.choice(["Что делаем?", "Чем займёмся?", "Как твой день?", "Рассказывай, что нового?"])
            return f"{hi}! {mood} {tasks}{weather} {ask}"
        if lang == "en":
            hi = random.choice(["Hey", "Hi", "Hey there"]) + (f", {name}" if name else "")
            mood = random.choice(["I'm doing great, thanks for asking.", "All good, good to hear you!",
                                  "Great! How are you?", "All well, at your service as always."])
            ask = random.choice(["What are we doing?", "What's up?", "How is your day going?", "Tell me what's new."])
            return f"{hi}! {mood} {tasks}{weather} {ask}"
        if lang == "ja":
            hi = random.choice(["こんにちは", "やあ"]) + (f", {name}" if name else "")
            mood = random.choice(["絶好調です。", "順調です。", "良い感じです。"])
            ask = random.choice(["今日は何をしますか？", "何か手伝いましょうか？"])
            return f"{hi}! {mood} {tasks}{weather} {ask}"
        hi = "Salom" + (f", {name}" if name else "")
        return f"{hi}! Hammasi zo'r. {tasks}{weather} Nima qilamiz?"
    honor = a.get("honorific_ru", "сэр") if lang == "ru" else a.get("honorific_uz", "janob") if lang == "uz" \
        else "sir" if lang == "en" else "閣下"
    if lang == "ru":
        ask = random.choice(["Чем займёмся сегодня?", "Что будем делать?", "Чем могу помочь?", "Готов к работе."])
        return f"{_part_of_day('ru')}, {honor}. Рад Вас видеть. {tasks}{weather} {ask}"
    if lang == "en":
        ask = random.choice(["What shall we do today?", "What are we doing?", "How can I help?", "Ready to work."])
        return f"{_part_of_day('en')}, {honor}. Good to see you. {tasks}{weather} {ask}"
    if lang == "ja":
        ask = random.choice(["今日は何をしましょうか？", "何かお手伝いしましょうか？"])
        return f"{_part_of_day('ja')}。お会いできて嬉しいです。{tasks}{weather} {ask}"
    ask = random.choice(["Bugun nima qilamiz?", "Qanday yordam bera olaman?", "Ishga tayyorman."])
    return f"{_part_of_day('uz')}, {honor}. Sizni ko'rganimdan xursandman. {tasks}{weather} {ask}"


@skill(
    "greeting.hello",
    title={"ru": "Поздороваться и рассказать план на день", "uz": "Salomlashish va kun rejasini aytish",
           "en": "Say hello and tell the plan for the day", "ja": "挨拶して今日の予定を言う"},
    patterns={"ru": [r"^(привет|здравствуй\w*|доброе утро|добрый день|добрый вечер|хай)( джарвис)?$", r"^как дела"],
              "uz": [r"^(salom|assalomu alaykum|xayrli tong|xayrli kun|xayrli kech)( jarvis)?$", r"^qalaysan", r"^ishlar qalay"],
              "en": [r"^(hello|hi|hey there|hey|good morning|good afternoon|good evening)( jarvis)?$",
                     r"^how (?:are you|s it going)"],
              "ja": [r"^(こんにちは|こんばんは|おはよう(?:ございます)?|やあ|ハロー)( ジャービス)?$",
                     r"^(?:お元気|元気)(?:です)?(?:か)?$", r"^調子はどう(?:ですか)?$", r"^ごきげんいかが(?:ですか)?$"]},
    examples={"ru": ["Привет", "Как дела?"], "uz": ["Salom", "Qalaysan?"],
              "en": ["Hello", "How are you?"], "ja": ["こんにちは", "お元気ですか？"]},
    priority=3,
)
def hello(ctx: Ctx) -> str:
    return greeting(ctx.lang, with_weather=False)
