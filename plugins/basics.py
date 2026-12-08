"""Basics: what can you do, time, date, calculator, reload skills."""

import ast
import operator
import re


# --- Hardened calculator: AST-whitelist instead of eval() (audit fix) ---
_ARITH_OPS = {
    ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul,
    ast.Div: operator.truediv, ast.Mod: operator.mod, ast.Pow: operator.pow,
    ast.USub: operator.neg, ast.UAdd: operator.pos,
}


def _safe_arith(expr: str):
    """Посчитать чистую арифметику без eval(): только числа и операции."""
    def _ev(node):
        if isinstance(node, ast.Expression):
            return _ev(node.body)
        if isinstance(node, ast.Constant) and isinstance(node.value, (int, float)):
            return node.value
        if isinstance(node, ast.BinOp) and type(node.op) in _ARITH_OPS:
            return _ARITH_OPS[type(node.op)](_ev(node.left), _ev(node.right))
        if isinstance(node, ast.UnaryOp) and type(node.op) in _ARITH_OPS:
            return _ARITH_OPS[type(node.op)](_ev(node.operand))
        raise ValueError("not arithmetic")
    return _ev(ast.parse(expr, mode="eval"))

import core
from core import Ctx, skill

_MONTHS_RU = ["января", "февраля", "марта", "апреля", "мая", "июня", "июля", "августа",
              "сентября", "октября", "ноября", "декабря"]
_MONTHS_UZ = ["yanvar", "fevral", "mart", "aprel", "may", "iyun", "iyul", "avgust",
              "sentabr", "oktabr", "noyabr", "dekabr"]
_MONTHS_EN = ["January", "February", "March", "April", "May", "June", "July", "August",
              "September", "October", "November", "December"]
_MONTHS_JA = ["1月", "2月", "3月", "4月", "5月", "6月", "7月", "8月", "9月", "10月", "11月", "12月"]
_WD_RU = ["понедельник", "вторник", "среда", "четверг", "пятница", "суббота", "воскресенье"]
_WD_UZ = ["dushanba", "seshanba", "chorshanba", "payshanba", "juma", "shanba", "yakshanba"]
_WD_EN = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]
_WD_JA = ["月曜日", "火曜日", "水曜日", "木曜日", "金曜日", "土曜日", "日曜日"]


@skill(
    "basics.help",
    title={"ru": "Рассказать, что я умею", "uz": "Nima qila olishimni aytish",
           "en": "Tell what I can do", "ja": "できることを教える"},
    patterns={
        "ru": [r"(что|чего) (ты )?(умеешь|можешь)", r"твои (возможности|функции|команды)",
               r"(какие|какая) (у тебя )?(есть )?(функции|возможности|команды)", r"^(помощь|команды|справка)$"],
        "uz": [r"nima(lar)? qila olasan", r"nima qila olasiz", r"(qanday|qaysi) buyruqlar", r"imkoniyatlaring", r"^yordam$"],
        "en": [r"what (can|could) you do", r"what do you know( how to do)?", r"^(your )?(capabilities|commands|skills)$",
               r"^(help|what else can you do)$", r"show (me )?(your )?commands"],
        "ja": [r"^何が出来ますか$", r"^何ができますか$", r"^(?:君|あなた)は何が(?:でき|出来)ますか$", r"^(ヘルプ|使い方|コマンド)$",
               r"^できること(?:は|を)?(?:何|教えて)(?:ですか)?$"],
    },
    examples={"ru": ["Что ты умеешь?"], "uz": ["Nima qila olasan?"],
              "en": ["What can you do?"], "ja": ["何ができますか？"]},
    priority=1,
)
def help_skill(ctx: Ctx) -> str:
    caps = core.capabilities(ctx.lang)
    if ctx.source in ("голос", "телеграм"):
        return ctx.t(
            "Я управляю компьютером голосом: открываю и закрываю программы, меняю громкость и яркость, ищу файлы. "
            "Веду дела, цели и напоминания. Управляю телевизором Samsung. Читаю и отправляю сообщения в Telegram "
            "и WhatsApp, читаю почту и календарь. Помню факты о вас, ищу в ваших документах и учусь на своих ошибках. "
            "Проверяю сеть и ускоряю ноутбук. Скажите «самопрезентация», и я подробно расскажу о себе на весь экран.",
            "Men kompyuterni ovoz bilan boshqaraman, vazifalar va eslatmalarni yuritaman, televizorni boshqaraman, "
            "Telegram va WhatsApp xabarlarini o'qiyman. To'liq ro'yxat CAPABILITIES.md faylida.",
            "I control the computer with my voice: I open and close programs, change volume and brightness, search "
            "files. I keep tasks, goals and reminders. I read and send messages in Telegram and WhatsApp, read mail "
            "and the calendar. I understand Russian, Uzbek, English and Japanese — say \"switch to russian\" or "
            "「日本語にして」. I remember facts about you, search your documents and learn from my mistakes.",
            "音声でパソコンを操作します。アプリの起動と終了、音量と明るさの変更、ファイル検索。タスク・目標・リマインダー管理。"
            "TelegramとWhatsAppのメッセージの読み書き、メールやカレンダーの確認。ロシア語・ウズベク語・英語・日本語が分かります。"
            "「日本語にして」と言うと切り替わります。")
    lines = [ctx.t("Я умею:", "Men qila olaman:", "I can:", "できること：")]
    for title, ex in caps:
        lines.append(f"• {title}" + (f" — «{ex[0]}»" if ex else ""))
    return "\n".join(lines)


@skill(
    "basics.time",
    title={"ru": "Сказать время", "uz": "Vaqtni aytish", "en": "Tell the time", "ja": "時刻を言う"},
    patterns={
        "ru": [r"(?!.*(?:компьютер|ноут|комп|пк))(который час|сколько (сейчас )?времени|какое (сейчас )?время)"],
        "uz": [r"soat (necha|nechchi|nechi)", r"hozir soat", r"vaqt (necha|qancha)"],
        "en": [r"what(?: s| is) the time", r"what time is it", r"(?:tell me|say) the time",
               r"^the time( please)?$"],
        "ja": [r"^(?:今|いま)(?:は|は)?何時(?:ですか|です|かな)?$", r"^何時(?:ですか|です)?$", r"^今何時$",
               r"^(?:時刻|時間)を?(?:教えて|言って)(?:ください|くれ)?$"],
    },
    examples={"ru": ["Который час?"], "uz": ["Soat necha?"], "en": ["What time is it?"], "ja": ["今何時ですか？"]},
    priority=5,
)
def time_skill(ctx: Ctx) -> str:
    n = core.now()
    return ctx.t(f"Сейчас {n:%H:%M}.", f"Hozir soat {n:%H:%M}.",
                 f"It's {n:%H:%M}.", f"今{n:%H}時{n:%M}分です。")


@skill(
    "basics.date",
    title={"ru": "Сказать дату и день недели", "uz": "Sana va hafta kunini aytish",
           "en": "Tell the date and weekday", "ja": "日付と曜日を言う"},
    patterns={
        "ru": [r"(какое|какой) (сегодня )?(число|день|дата)", r"какая сегодня дата", r"какой сегодня день"],
        "uz": [r"bugun (nechanchi|necha|qaysi kun|qanaqa kun)", r"(bugungi )?sana(ni)? (ayt|qanday)", r"qaysi kun"],
        "en": [r"what(?: s| is) (?:the |today s )?(date|day)( today)?", r"what day is it( today)?",
               r"^(?:tell me |say )(?:the )?(date|day|weekday)$"],
        "ja": [r"^(?:今日|きょう)(?:は|の)?(?:何日|何曜日|何年何月何日|日付)(?:ですか|です|かな)?$",
               r"^何曜日(?:ですか|です)?$", r"^(?:日付|曜日)を?(?:教えて|言って)(?:ください|くれ)?$"],
    },
    examples={"ru": ["Какое сегодня число?"], "uz": ["Bugun nechanchi sana?"],
              "en": ["What's the date?"], "ja": ["今日は何日ですか？"]},
    priority=5,
)
def date_skill(ctx: Ctx) -> str:
    n = core.now()
    return ctx.t(
        f"Сегодня {_WD_RU[n.weekday()]}, {n.day} {_MONTHS_RU[n.month - 1]} {n.year} года.",
        f"Bugun {_WD_UZ[n.weekday()]}, {n.year}-yil {n.day}-{_MONTHS_UZ[n.month - 1]}.",
        f"Today is {_WD_EN[n.weekday()]}, {_MONTHS_EN[n.month - 1]} {n.day}, {n.year}.",
        f"今日は{n.year}年{n.month}月{n.day}日、{_WD_JA[n.weekday()]}です。")


_OPS = {
    "плюс": "+", "минус": "-", "умножить на": "*", "умножить": "*", "разделить на": "/", "поделить на": "/",
    "разделить": "/", "в степени": "**", "qoshuv": "+", "plyus": "+", "ayiruv": "-", "minus": "-",
    "karra": "*", "kopaytir": "*", "kopaytirilgan": "*", "bolingan": "/", "bol": "/", "x": "*",
    # english + japanese
    "plus": "+", "minus": "-", "times": "*", "multiplied by": "*", "divided by": "/", "over": "/",
    "to the power of": "**", "power of": "**", "足す": "+", "足": "+", "引く": "-", "引き": "-",
    "掛ける": "*", "掛け": "*", "かける": "*", "割る": "/", "割り": "/", "わる": "/", "乗": "**",
}


@skill(
    "basics.calc",
    title={"ru": "Посчитать пример", "uz": "Misolni hisoblash", "en": "Calculate", "ja": "計算する"},
    patterns={
        "ru": [r"^(сколько будет|посчитай|вычисли) (.+)$"],
        "uz": [r"^(.+?) (necha boladi|qancha boladi|nechchi boladi)$", r"^hisobla (.+)$"],
        "en": [r"^(?:calculate|compute|what(?: s| is)|how much is) (.+)$"],
        "ja": [r"^計算して[:：]?\s*(.+)$", r"^(.+?)(?:の)?(?:答え|答えは)(?:何|なに)(?:ですか)?$"],
    },
    examples={"ru": ["Сколько будет 25 умножить на 4?"], "uz": ["25 karra 4 necha bo'ladi?"],
              "en": ["What is 25 times 4?"], "ja": ["25足す4の答えは何"]},
    priority=20,
)
def calc_skill(ctx: Ctx):
    expr = ctx.group(2) if ctx.lang == "ru" and ctx.match.lastindex and ctx.match.lastindex >= 2 else ctx.group(1)
    raw = re.search(r"(?:будет|посчитай|вычисли)\s+(.+)$", ctx.text, re.I)   # normalised text has lost * / ( )
    if raw and re.search(r"[*/×÷()]", raw.group(1)):
        expr = raw.group(1).strip(" ?!.=").replace("×", "*").replace("÷", "/").lower()
    # «15 процентов от 2000», «20% от 300» → (2000 * 15 / 100)
    expr = re.sub(r"(\d+(?:[.,]\d+)?)\s*(?:%|процент\w*|percent)\s*(?:от|из|of)\s*(\d+(?:[.,]\d+)?)",
                  r"(\2 * \1 / 100)", expr)
    for word, op in sorted(_OPS.items(), key=lambda kv: -len(kv[0])):
        expr = re.sub(rf"\b{word}\b", f" {op} ", expr)
    expr = expr.replace(",", ".")
    if not re.fullmatch(r"[\d\s.\-+*/()]+", expr) or not re.search(r"\d", expr):
        return None  # not arithmetic -> let other skills / LLM answer
    try:
        value = _safe_arith(expr)  # hardened: AST whitelist, no eval()
    except Exception:  # noqa: BLE001
        return None
    if isinstance(value, float):
        value = round(value, 6)
        if value.is_integer():
            value = int(value)
    return ctx.t(f"Получается {value}.", f"Natija {value}.",
                 f"The answer is {value}.", f"答えは{value}です。")


@skill(
    "basics.reload",
    title={"ru": "Перезагрузить навыки (после добавления плагина)", "uz": "Ko'nikmalarni qayta yuklash",
           "en": "Reload the skills (after adding a plugin)", "ja": "スキルを再読み込み"},
    patterns={
        "ru": [r"перезагрузи (навыки|плагины|умения)", r"обнови (навыки|плагины)"],
        "uz": [r"konikmalarni (qayta yukla|yangila)", r"plaginlarni (qayta yukla|yangila)"],
        "en": [r"^reload (?:the )?(?:skills|plugins)$", r"^refresh (?:the )?(?:skills|plugins)$"],
        "ja": [r"^(?:スキル|プラグイン)を?(?:再読み込み|再起動)して?(?:ください|くれ)?$"],
    },
    examples={"ru": ["Перезагрузи навыки"], "uz": ["Ko'nikmalarni qayta yukla"],
              "en": ["Reload the skills"], "ja": ["スキルを再読み込みして"]},
    priority=1,
)
def reload_skill(ctx: Ctx) -> str:
    errors = core.load_plugins()
    core.start_hooks()
    n = len(core.SKILLS)
    if errors:
        return ctx.t(f"Загружено навыков: {n}. Ошибки: ", f"{n} ta ko'nikma yuklandi. Xatolar: ",
                     f"Loaded {n} skills. Errors: ", f"{n}個のスキルを読み込みました。エラー：") + "; ".join(errors)
    return ctx.t(f"Готово, загружено навыков: {n}.", f"Tayyor, {n} ta ko'nikma yuklandi.",
                 f"Done, loaded {n} skills.", f"完了。{n}個のスキルを読み込みました。")
