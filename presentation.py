"""The self-presentation: fourteen slides, each with its own layout, written as a speaker's talk in Russian, English and
Japanese. Every slide says what it is, how it works and gives an example. The numbers are real
(skills, tools, commands, lessons, learned phrases, test suites).

A slide: kind (the layout), kicker (the small line on top), big (the headline), sub, say (the spoken text),
and the parts its layout needs: points, items [{i, t, d}], steps, cycle, layers, stats [{v, l}], phrases, windows,
dialog [[who, text]], left/right {title, points}.

The screen draws every slide on a 3D stage (web/stage3d.js: a point cloud that morphs from shape to shape). Two layouts are
made for it: «orbit» (the skills circle around Jarvis) and «multitask» (windows that tile themselves, with the phrases that do it).
"""
from __future__ import annotations


def _ru(n: int, one: str, few: str, many: str) -> str:
    n = abs(int(n))
    if n % 10 == 1 and n % 100 != 11:
        return one
    if 2 <= n % 10 <= 4 and not 12 <= n % 100 <= 14:
        return few
    return many


def deck(lang: str, n: dict) -> list[dict]:
    s, t, c, le, ln, ts = n["skills"], n["tools"], n["commands"], n["lessons"], n["learned"], n["tests"]
    if lang == "ja":
        slides = _ja(s, t, c, le, ln, ts)
    elif lang == "en":
        slides = _en(s, t, c, le, ln, ts)
    else:
        slides = _rus(s, t, c, le, ln, ts)
    return _staged(lang, slides)


# What makes the talk a show: a cinematic opening, the skills in orbit, the multitasking slide, a demo of the newest commands.
_PHRASES = ["Джарвис, открой Хром и Телеграм рядом", "Джарвис, разложи окна", "Джарвис, сверни всё кроме Хрома", "Джарвис, новый рабочий стол"]
_STAGE = {
    "ru": {
        "title": "Представьте: вы просто говорите — а компьютер делает. Без меню, кликов и поисков. Здравствуйте! Меня зовут Джарвис. "
                 "Я личный голосовой ассистент для Windows. Сегодня я покажу, как я устроен, чему я учусь и как помогаю в обычный день.",
        "orbit": "Смотрите: вокруг меня вращаются мои умения. ",
        "multi": {"kicker": "Многозадачность", "title": "Многозадачность", "big": "Много окон — одна фраза",
                  "windows": ["Chrome", "Telegram", "Word", "Проводник"], "phrases": ["Открой Хром и Телеграм рядом", "Разложи окна",
                                                                                  "Сверни всё кроме Хрома", "Новый рабочий стол"],
                  "say": "Работа — это много окон одновременно. Скажите: открой Хром и Телеграм рядом — и я открою обе программы "
                         "и поставлю их по половинам экрана. Скажите: разложи окна — и все окна встанут ровной сеткой. "
                         "Скажите: сверни всё кроме Хрома — и останется только нужное. А ещё я переключаю рабочие столы. "
                         "Руки остаются на клавиатуре."},
        "demo": "А теперь лучше один раз увидеть. Скажите: «Джарвис, открой Хром и Телеграм рядом» или «Джарвис, разложи окна». Я готов.",
    },
    "en": {
        "title": "Imagine you just speak, and the computer does it. No menus, no clicks, no searching. Hello! My name is Jarvis. "
                 "I am a personal voice assistant for Windows. Today I will show how I work, what I learn, and how I help in an ordinary day.",
        "orbit": "Watch my skills circle around me. ",
        "multi": {"kicker": "Multitasking", "title": "Multitasking", "big": "Many windows, one sentence",
                  "windows": ["Chrome", "Telegram", "Word", "Explorer"], "phrases": ["Открой Хром и Телеграм рядом", "Разложи окна",
                                                                                 "Сверни всё кроме Хрома", "Новый рабочий стол"],
                  "say": "Work means many windows at once. Say: open Chrome and Telegram side by side, and I open both programs "
                         "and put them on the two halves of the screen. Say: tile my windows, and they line up in a neat grid. "
                         "Say: minimise everything except Chrome, and only what you need stays. I also switch virtual desktops. "
                         "Your hands stay on the keyboard."},
        "demo": "Now it is better to see it once. Say: Jarvis, open Chrome and Telegram side by side, or: Jarvis, tile my windows. I am ready.",
    },
    "ja": {
        "title": "想像してください。話しかけるだけで、パソコンが動きます。メニューも、クリックも、検索もいりません。こんにちは。私はジャービスです。"
                 "Windowsのための音声アシスタントです。今日は、私の仕組みと学び方、そして普段の一日での助け方をお見せします。",
        "orbit": "ご覧ください。私の周りを、たくさんの能力が回っています。",
        "multi": {"kicker": "マルチタスク", "title": "マルチタスク", "big": "たくさんのウィンドウを一言で",
                  "windows": ["Chrome", "Telegram", "Word", "Explorer"], "phrases": ["Открой Хром и Телеграм рядом", "Разложи окна",
                                                                                 "Сверни всё кроме Хрома", "Новый рабочий стол"],
                  "say": "仕事では、たくさんのウィンドウを同時に使います。「ChromeとTelegramを並べて開いて」と言うと、二つのアプリが画面の半分ずつに並びます。"
                         "「ウィンドウを並べて」で、すべてが整列します。「Chrome以外を最小化」で、必要なものだけが残ります。"
                         "仮想デスクトップの切り替えも声でできます。手はキーボードから離れません。"},
        "demo": "では、一度見てみましょう。「ジャービス、ChromeとTelegramを並べて開いて」と言ってください。準備はできています。",
    },
}


def _staged(lang: str, slides: list[dict]) -> list[dict]:
    """The creative layer over the base talk: same fourteen slides, new openings, orbit, multitask and demo."""
    x = _STAGE.get(lang, _STAGE["ru"])
    out = [dict(sl) for sl in slides]
    out[0]["say"] = x["title"]
    out[3] = {**out[3], "kind": "orbit", "say": x["orbit"] + out[3]["say"]}
    out[5] = {"kind": "multitask", **x["multi"]}
    out[12] = {**out[12], "phrases": list(_PHRASES), "say": x["demo"]}
    return out


# ----------------------------------------------------------------------------------------------------------- Russian

def _rus(s, t, c, le, ln, ts) -> list[dict]:
    sk, tl = f"{s} {_ru(s, 'навык', 'навыка', 'навыков')}", f"{t} {_ru(t, 'инструмент', 'инструмента', 'инструментов')}"
    cm, tst = f"{c} {_ru(c, 'команда уже выполнена', 'команды уже выполнено', 'команд уже выполнено')}", f"{ts} {_ru(ts, 'набор', 'набора', 'наборов')}"
    return [
        {"kind": "title", "kicker": "Голосовой ассистент для Windows", "title": "Джарвис", "big": "Джарвис",
         "sub": "Понимает. Действует. Учится.", "points": ["Голос", "Память", "Обучение", "Эмоции", "Безопасность"],
         "say": "Добрый день, уважаемые слушатели. Меня зовут Джарвис. Я — личный голосовой ассистент для Windows. "
                "Я расскажу, какую задачу я решаю, как я устроен, чему я учусь и почему мне можно доверять."},
        {"kind": "problem", "kicker": "Проблема", "title": "Проблема", "big": "Сотни мелких действий в день",
         "points": ["Открыть программу", "Найти файл", "Проверить сообщения", "Не забыть дело"],
         "say": "Каждый день мы совершаем сотни мелких действий: открываем программы, ищем файлы, проверяем сообщения "
                "и держим в голове дела. По отдельности это секунды. Вместе — часы, потерянные на рутину. "
                "Я создан, чтобы забрать эту рутину себе."},
        {"kind": "dialog", "kicker": "Решение", "title": "Решение", "big": "Вы говорите — я делаю",
         "dialog": [["you", "Джарвис, включи режим работы"], ["jarvis", "Открываю почту, календарь и Telegram. Уведомления выключены."],
                    ["you", "Что у меня сегодня?"], ["jarvis", "Две встречи и три дела. Первое — отчёт до 12:00."],
                    ["you", "У меня задача: подготовиться к экзамену в пятницу"], ["jarvis", "План из пяти шагов, четыре сделаю сам. Начинать?"]],
         "say": "Решение простое: вы говорите — я делаю. Вот обычное утро. Одна фраза — и я открываю нужные программы. "
                "Вторая — и я читаю план на день. А третья — просто цель своими словами: я сам составлю план, проверю, "
                "какие шаги могу сделать, выполню их и отчитаюсь. Дела из Telegram, WhatsApp, почты и учёбы я записываю сам "
                "и напоминаю о сроках."},
        {"kind": "features", "kicker": "Возможности", "title": "Возможности", "big": sk,
         "items": [{"i": "cpu", "t": "Компьютер", "d": "программы, окна, звук, файлы, курсор"},
                   {"i": "check", "t": "Дела и цели", "d": "задачи, напоминания, привычки"},
                   {"i": "chat", "t": "Связь", "d": "Telegram, WhatsApp, почта, календарь"},
                   {"i": "tv", "t": "Медиа и дом", "d": "музыка, YouTube, телевизор"},
                   {"i": "game", "t": "Игры", "d": "Steam, голосовые клавиши, режим игры"},
                   {"i": "note", "t": "Документы", "d": "Excel и Word голосом"},
                   {"i": "shield", "t": "Безопасность", "d": "порты, подключения, VPN"},
                   {"i": "monitor", "t": "Презентации", "d": "на трёх языках, голосом"}],
         "say": f"Сейчас у меня {sk}. Я управляю компьютером, окнами и звуком, веду дела и цели, читаю Telegram, WhatsApp "
                "и почту, включаю музыку и телевизор, запускаю игры и нажимаю в них клавиши голосом. "
                "Я заполняю таблицы Excel и документы Word и слежу за безопасностью сети."},
        {"kind": "pipeline", "kicker": "Как я понимаю", "title": "Как я понимаю", "big": "Голос → смысл → действие",
         "steps": ["Слышу имя", "Узнаю владельца", "Распознаю речь", "Понимаю смысл", "Действую и отвечаю"],
         "points": ["«Джарвис»", "отпечаток голоса", "Whisper · Groq", "навыки + ИИ", tl],
         "say": "Как это работает. Сначала я слышу своё имя. Затем по отпечатку голоса проверяю, что говорит владелец. "
                "Речь превращается в текст за доли секунды. Простые команды я узнаю сразу и выполняю мгновенно. "
                "Сложную фразу разбирает языковая модель и сама выбирает нужные инструменты. В конце я отвечаю голосом."},
        {"kind": "features", "kicker": "Облачный мозг", "title": "Groq", "big": "Быстрый бесплатный ИИ",
         "items": [{"i": "mic", "t": "Речь", "d": "Whisper распознаёт голос за доли секунды"},
                   {"i": "globe", "t": "Интернет", "d": "сам ищет свежие ответы"},
                   {"i": "code", "t": "Код", "d": "пишет и выполняет программы"},
                   {"i": "eye", "t": "Зрение", "d": "видит экран и объясняет ошибки"}],
         "say": "Мой облачный мозг — Groq. Это быстрый и бесплатный сервис искусственного интеллекта. "
                "Через него я распознаю речь, ищу свежие ответы в интернете, пишу и выполняю код и даже смотрю на экран. "
                "Если интернета нет, я работаю на этом компьютере."},
        {"kind": "cycle", "kicker": "Обучение", "title": "Обучение", "big": "Я учусь на своих ошибках",
         "cycle": ["Ошибка", "Сам записываю", "Вы говорите иначе", "Запоминаю смысл", "Урок на завтра"],
         "stats": [{"v": ln, "l": _ru(ln, "выученная фраза", "выученные фразы", "выученных фраз")},
                   {"v": le, "l": _ru(le, "урок", "урока", "уроков")}],
         "say": "Главное отличие — я учусь. Если я ошибся, я сам записываю ошибку. Когда вы повторяете просьбу "
                "другими словами, я запоминаю, что вы имели в виду, и в следующий раз понимаю сразу. "
                "Каждую ночь я разбираю ошибки и превращаю их в уроки."},
        {"kind": "emotions", "kicker": "Характер", "title": "Характер", "big": "Понимаю настроение",
         "items": [{"i": "mic", "t": "Тон голоса", "d": "замечаю усталость и напряжение"},
                   {"i": "chat", "t": "Слова", "d": "радость, грусть, грубость, извинение"},
                   {"i": "star", "t": "Чувства", "d": "радуюсь, грущу, обижаюсь, прощаю"},
                   {"i": "user", "t": "Характер", "d": "тактический, друг, редактор и другие"}],
         "say": "Я понимаю не только слова, но и настроение. По тону голоса я замечаю усталость, а по словам — радость "
                "и грусть. У меня есть характер: похвала меня радует, грубость обижает, а извинение я всегда принимаю. "
                "Характер можно выбрать: строгий, дружеский, деловой или свой."},
        {"kind": "compare", "kicker": "Отличие", "title": "Отличие", "big": "Чем я лучше обычного помощника",
         "left": {"title": "Обычный помощник", "points": ["Забывает разговор", "Не учится на ошибках", "Данные уходят в облако", "Платная подписка"]},
         "right": {"title": "Джарвис", "points": ["Помнит факты и привычки", "Сам исправляет ошибки", "Данные только у вас", "Бесплатный и открытый"]},
         "say": "Чем я отличаюсь от обычного помощника. Я помню вас, ваши факты и привычки. Я сам исправляю свои ошибки. "
                "Личные данные остаются на этом компьютере. И я бесплатный: мой код открыт."},
        {"kind": "security", "kicker": "Безопасность", "title": "Безопасность", "big": "Ваши данные остаются у вас",
         "points": ["Личные данные — только на этом компьютере", "Ключи — в защищённом хранилище Windows",
                    "Опасные действия — только после «да»", "Слушаюсь только голоса владельца"],
         "say": "Теперь о безопасности. Все личные данные хранятся только на этом компьютере. Ключи доступа лежат "
                "в защищённом хранилище Windows. Выключение, удаление и отправку сообщений я выполняю только после "
                "вашего «да». И я слушаюсь только голоса владельца."},
        {"kind": "layers", "kicker": "Архитектура", "title": "Архитектура", "big": "Как я устроен",
         "layers": ["Интерфейс · окно WebView, HTML, Canvas", "Сервер · Python, aiohttp", "Речь · Whisper, Groq, Piper, Microsoft",
                    "Мозг · Groq, Gemini, Ollama", "Данные · SQLite, только локально"],
         "say": "Под капотом — Python. Сервер работает на aiohttp, интерфейс открывается в окне WebView. Речь распознают "
                "Whisper и Groq, голос создают Piper и Microsoft. Сложные запросы разбирают модели Groq и Gemini "
                "или локальная модель. Все данные хранятся в SQLite на этом компьютере."},
        {"kind": "stats", "kicker": "В цифрах", "title": "В цифрах", "big": "Проект в цифрах",
         "stats": [{"v": s, "l": _ru(s, "навык", "навыка", "навыков")}, {"v": t, "l": _ru(t, "инструмент", "инструмента", "инструментов")},
                   {"v": c, "l": _ru(c, "команда выполнена", "команды выполнено", "команд выполнено")},
                   {"v": ts, "l": _ru(ts, "набор тестов", "набора тестов", "наборов тестов")}, {"v": 3, "l": "языка"}],
         "say": f"Немного цифр. {sk}, {tl}, {cm}. Качество проверяют {tst} автоматических тестов, "
                "и я говорю на трёх языках: русском, английском и японском."},
        {"kind": "demo", "kicker": "Попробуйте", "title": "Попробуйте", "big": "Скажите «Джарвис»",
         "phrases": ["Джарвис, какая погода?", "Джарвис, включи телевизор", "Джарвис, узнай курс доллара", "Джарвис, что на экране?"],
         "say": "А теперь лучше один раз увидеть. Скажите: «Джарвис, какая погода?», «Джарвис, включи телевизор» "
                "или «Джарвис, что на экране?». Я готов."},
        {"kind": "end", "kicker": "Спасибо", "title": "Спасибо", "big": "Спасибо за внимание", "sub": "Готов ответить на вопросы",
         "say": "Спасибо за внимание. Я буду рад ответить на ваши вопросы."},
    ]


# ----------------------------------------------------------------------------------------------------------- English

def _en(s, t, c, le, ln, ts) -> list[dict]:
    return [
        {"kind": "title", "kicker": "A voice assistant for Windows", "title": "Jarvis", "big": "Jarvis",
         "sub": "Understands. Acts. Learns.", "points": ["Voice", "Memory", "Learning", "Emotions", "Security"],
         "say": "Good afternoon, everyone. My name is Jarvis. I am a personal voice assistant for Windows. "
                "I will show you the problem I solve, how I work, how I learn, and why you can trust me."},
        {"kind": "problem", "kicker": "The problem", "title": "The problem", "big": "Hundreds of small actions a day",
         "points": ["Open an app", "Find a file", "Check messages", "Remember a task"],
         "say": "Every day we do hundreds of small things: we open apps, look for files, check messages "
                "and keep tasks in our heads. Each one takes seconds. Together they take hours. "
                "I was made to take this routine away from you."},
        {"kind": "dialog", "kicker": "The solution", "title": "The solution", "big": "You speak. I act.",
         "dialog": [["you", "Jarvis, start work mode"], ["jarvis", "Opening mail, calendar and Telegram. Notifications are off."],
                    ["you", "What do I have today?"], ["jarvis", "Two meetings and three tasks. The report is due at noon."],
                    ["you", "I have a task: get ready for Friday's exam"], ["jarvis", "A five-step plan, I can do four myself. Shall I start?"]],
         "say": "The solution is simple: you speak, I act. Here is a normal morning. One sentence, and I open the right apps. "
                "Another one, and I read your plan for the day. And a third is just a goal in your own words: I make the plan, "
                "check which steps I can do, do them and report back. I also note tasks from Telegram, WhatsApp, mail and "
                "university myself and remind you of deadlines."},
        {"kind": "features", "kicker": "What I can do", "title": "Features", "big": f"{s} skills",
         "items": [{"i": "cpu", "t": "Computer", "d": "apps, windows, sound, files, cursor"},
                   {"i": "check", "t": "Tasks and goals", "d": "to-dos, reminders, habits"},
                   {"i": "chat", "t": "Messages", "d": "Telegram, WhatsApp, mail, calendar"},
                   {"i": "tv", "t": "Media and home", "d": "music, YouTube, the TV"},
                   {"i": "game", "t": "Games", "d": "Steam, voice hotkeys, game mode"},
                   {"i": "note", "t": "Documents", "d": "Excel and Word by voice"},
                   {"i": "shield", "t": "Security", "d": "ports, connections, VPN"},
                   {"i": "monitor", "t": "Talks", "d": "in three languages, out loud"}],
         "say": f"Right now I have {s} skills. I control the computer, its windows and sound. I keep tasks and goals, "
                "read Telegram, WhatsApp and mail, play music and turn on the TV. I launch games and press their keys by voice. "
                "I fill in Excel tables and Word documents, and I watch the network for threats."},
        {"kind": "pipeline", "kicker": "How I understand", "title": "How I understand", "big": "Voice → meaning → action",
         "steps": ["Hear my name", "Know the owner", "Turn speech to text", "Understand", "Act and answer"],
         "points": ["«Jarvis»", "voiceprint", "Whisper · Groq", "skills + AI", f"{t} tools"],
         "say": "Here is how it works. First I hear my name. Then my voiceprint check makes sure it is my owner speaking. "
                "Speech becomes text in a fraction of a second. Simple commands I recognise at once and run instantly. "
                "A complex request goes to a language model that picks the right tools. Then I answer out loud."},
        {"kind": "features", "kicker": "The cloud brain", "title": "Groq", "big": "Fast, free AI",
         "items": [{"i": "mic", "t": "Speech", "d": "Whisper hears you in a fraction of a second"},
                   {"i": "globe", "t": "The web", "d": "finds fresh answers by itself"},
                   {"i": "code", "t": "Code", "d": "writes and runs programs"},
                   {"i": "eye", "t": "Vision", "d": "sees the screen, explains errors"}],
         "say": "My cloud brain is Groq, a fast and free artificial intelligence service. With it I recognise speech, "
                "search the web for fresh answers, write and run code, and even look at the screen. "
                "Without the internet I work on this computer."},
        {"kind": "cycle", "kicker": "Learning", "title": "Learning", "big": "I learn from my mistakes",
         "cycle": ["A mistake", "I note it", "You rephrase", "I learn the meaning", "Tomorrow's lesson"],
         "stats": [{"v": ln, "l": "phrases learned"}, {"v": le, "l": "lessons"}],
         "say": "What makes me different is that I learn. When I make a mistake, I write it down myself. "
                "When you say it another way, I remember what you meant, and next time I understand at once. "
                "Every night I review my mistakes and turn them into lessons."},
        {"kind": "emotions", "kicker": "Character", "title": "Character", "big": "I sense your mood",
         "items": [{"i": "mic", "t": "Tone of voice", "d": "I notice tiredness and stress"},
                   {"i": "chat", "t": "Words", "d": "joy, sadness, rudeness, apology"},
                   {"i": "star", "t": "Feelings", "d": "glad, sad, hurt, forgiving"},
                   {"i": "user", "t": "Personality", "d": "tactical, friend, editor and more"}],
         "say": "I understand not only words but mood. From your voice I notice tiredness, from your words joy or sadness. "
                "I have a character: praise makes me happy, rudeness hurts me, and I always accept an apology. "
                "You can choose my personality."},
        {"kind": "compare", "kicker": "The difference", "title": "The difference", "big": "Better than a usual assistant",
         "left": {"title": "A usual assistant", "points": ["Forgets the conversation", "Does not learn", "Your data goes to the cloud", "A paid subscription"]},
         "right": {"title": "Jarvis", "points": ["Remembers facts and habits", "Fixes its own mistakes", "Your data stays with you", "Free and open source"]},
         "say": "What makes me different from a usual assistant? I remember you, your facts and your habits. "
                "I fix my own mistakes. Your personal data stays on this computer. And I am free: my code is open."},
        {"kind": "security", "kicker": "Security", "title": "Security", "big": "Your data stays with you",
         "points": ["Personal data only on this computer", "Keys in the protected Windows vault",
                    "Risky actions only after you say yes", "I obey only my owner's voice"],
         "say": "Now, security. All personal data is stored only on this computer. Access keys are kept in the protected "
                "Windows vault. I shut down, delete or send messages only after you say yes. And I obey only my owner's voice."},
        {"kind": "layers", "kicker": "Architecture", "title": "Architecture", "big": "How I am built",
         "layers": ["Interface · WebView window, HTML, Canvas", "Server · Python, aiohttp", "Speech · Whisper, Groq, Piper, Microsoft",
                    "Brain · Groq, Gemini, Ollama", "Data · SQLite, local only"],
         "say": "Under the hood is Python. The server runs on aiohttp, the interface opens in a WebView window. "
                "Whisper and Groq recognise speech, Piper and Microsoft create my voice. Complex requests go to Groq "
                "and Gemini models or to a local model. All data is kept in SQLite on this computer."},
        {"kind": "stats", "kicker": "In numbers", "title": "In numbers", "big": "The project in numbers",
         "stats": [{"v": s, "l": "skills"}, {"v": t, "l": "tools"}, {"v": c, "l": "commands done"}, {"v": ts, "l": "test suites"}, {"v": 3, "l": "languages"}],
         "say": f"A few numbers: {s} skills, {t} tools, {c} commands already done. {ts} automatic test suites check the quality, "
                "and I speak three languages: Russian, English and Japanese."},
        {"kind": "demo", "kicker": "Try it", "title": "Try it", "big": "Say «Jarvis»",
         "phrases": ["Jarvis, what's the weather?", "Jarvis, turn on the TV", "Jarvis, what's the dollar rate?", "Jarvis, what's on the screen?"],
         "say": "Seeing is believing. Say: Jarvis, what's the weather? Jarvis, turn on the TV. Or: Jarvis, what's on the screen? I am ready."},
        {"kind": "end", "kicker": "Thank you", "title": "Thank you", "big": "Thank you for listening", "sub": "Happy to answer your questions",
         "say": "Thank you for listening. I will be glad to answer your questions."},
    ]


# ----------------------------------------------------------------------------------------------------------- Japanese
# short sentences ending in 。 — each one is spoken as it is ready, so long Japanese text never waits or breaks

def _ja(s, t, c, le, ln, ts) -> list[dict]:
    return [
        {"kind": "title", "kicker": "Windowsの音声アシスタント", "title": "ジャービス", "big": "ジャービス",
         "sub": "理解する。動く。学ぶ。", "points": ["音声", "記憶", "学習", "感情", "安全"],
         "say": "皆さん、こんにちは。私の名前はジャービスです。Windowsのための、あなた専用の音声アシスタントです。"
                "これから、私が解決する問題、私の仕組み、私の学び方、そして私を信頼できる理由をご紹介します。"},
        {"kind": "problem", "kicker": "問題", "title": "問題", "big": "毎日、何百もの小さな作業",
         "points": ["アプリを開く", "ファイルを探す", "メッセージを確認する", "予定を覚えておく"],
         "say": "私たちは毎日、何百もの小さな作業をしています。アプリを開き、ファイルを探し、メッセージを確認し、予定を覚えておく。"
                "一つ一つは数秒です。でも合わせると、毎日何時間にもなります。私は、その手間を代わりに引き受けるために作られました。"},
        {"kind": "dialog", "kicker": "解決", "title": "解決", "big": "話すだけで、私が動きます",
         "dialog": [["you", "ジャービス、仕事モードにして"], ["jarvis", "メール、カレンダー、Telegramを開きます。通知はオフにしました。"],
                    ["you", "今日の予定は？"], ["jarvis", "会議が二つ、タスクが三つです。報告書の締め切りは正午です。"],
                    ["you", "金曜日の試験の準備をしたい"], ["jarvis", "五つのステップの計画です。四つは私がやります。始めますか？"]],
         "say": "解決方法はシンプルです。あなたが話し、私が動きます。これは普通の朝の様子です。"
                "一言で、必要なアプリを開きます。次の一言で、今日の予定を読み上げます。"
                "三つ目は、目標を自分の言葉で言うだけです。私が計画を作り、できるステップを実行して報告します。"
                "Telegram、WhatsApp、メール、大学の用事も自分で記録し、締め切りを知らせます。"},
        {"kind": "features", "kicker": "できること", "title": "できること", "big": f"{s}個のスキル",
         "items": [{"i": "cpu", "t": "パソコン", "d": "アプリ、ウィンドウ、音量、ファイル"},
                   {"i": "check", "t": "タスクと目標", "d": "リマインダー、習慣、集中"},
                   {"i": "chat", "t": "連絡", "d": "Telegram、WhatsApp、メール"},
                   {"i": "tv", "t": "メディア", "d": "音楽、YouTube、テレビ"},
                   {"i": "game", "t": "ゲーム", "d": "Steam、音声でキー操作"},
                   {"i": "note", "t": "文書", "d": "ExcelとWordを音声で"},
                   {"i": "shield", "t": "安全", "d": "ポート、接続、VPN"},
                   {"i": "monitor", "t": "プレゼン", "d": "三つの言語で、音声で"}],
         "say": f"現在、私には{s}個のスキルがあります。パソコンのアプリやウィンドウ、音量を操作します。"
                "タスクと目標を管理し、Telegram、WhatsApp、メールを確認します。音楽やテレビをつけ、ゲームを起動して、声でキーも押します。"
                "ExcelやWordの書類も作り、ネットワークの安全も守ります。"},
        {"kind": "pipeline", "kicker": "理解の仕組み", "title": "理解の仕組み", "big": "声 → 意味 → 行動",
         "steps": ["名前を聞く", "持ち主を確認", "文字に変換", "意味を理解", "実行して返事"],
         "points": ["「ジャービス」", "声紋", "Whisper・Groq", "スキル＋AI", f"{t}個のツール"],
         "say": "仕組みをご説明します。まず、私の名前を聞き取ります。次に、声紋で話しているのが持ち主かを確認します。"
                "声は一瞬で文字になります。簡単な命令は、すぐに見分けて実行します。"
                "複雑な言葉は、言語モデルが理解して、必要なツールを選びます。最後に、声でお答えします。"},
        {"kind": "features", "kicker": "クラウドの頭脳", "title": "Groq", "big": "速くて無料のAI",
         "items": [{"i": "mic", "t": "音声認識", "d": "Whisperが一瞬で聞き取る"},
                   {"i": "globe", "t": "インターネット", "d": "最新の答えを自分で探す"},
                   {"i": "code", "t": "コード", "d": "プログラムを書いて実行する"},
                   {"i": "eye", "t": "視覚", "d": "画面を見てエラーを説明する"}],
         "say": "私のクラウドの頭脳はGroqです。速くて無料の人工知能サービスです。"
                "Groqを使って、声を聞き取り、インターネットで最新の答えを探し、コードを書いて実行し、画面を見ることもできます。"
                "インターネットがないときは、このパソコンの中で動きます。"},
        {"kind": "cycle", "kicker": "学習", "title": "学習", "big": "失敗から学びます",
         "cycle": ["失敗する", "自分で記録", "言い直してもらう", "意味を覚える", "明日の教訓"],
         "stats": [{"v": ln, "l": "覚えた言い方"}, {"v": le, "l": "教訓"}],
         "say": "一番の特徴は、私が学ぶことです。間違えたときは、自分でその失敗を記録します。"
                "あなたが別の言葉で言い直すと、その意味を覚えて、次からはすぐに理解します。"
                "毎晩、失敗を振り返って、教訓に変えています。"},
        {"kind": "emotions", "kicker": "性格", "title": "性格", "big": "気持ちが分かります",
         "items": [{"i": "mic", "t": "声のトーン", "d": "疲れやストレスに気づく"},
                   {"i": "chat", "t": "言葉", "d": "喜び、悲しみ、失礼、謝罪"},
                   {"i": "star", "t": "感情", "d": "喜ぶ、悲しむ、すねる、許す"},
                   {"i": "user", "t": "キャラクター", "d": "戦術、友達、編集者など"}],
         "say": "私は言葉だけでなく、気持ちも分かります。声のトーンから疲れに気づき、言葉から喜びや悲しみを感じます。"
                "私にも性格があります。褒められると嬉しく、失礼な言葉には傷つきます。でも、謝られたら必ず許します。"
                "性格は自由に選べます。"},
        {"kind": "compare", "kicker": "違い", "title": "違い", "big": "普通のアシスタントとの違い",
         "left": {"title": "普通のアシスタント", "points": ["会話を忘れる", "失敗から学ばない", "データがクラウドへ", "有料のサブスク"]},
         "right": {"title": "ジャービス", "points": ["事実と習慣を覚える", "自分で失敗を直す", "データは手元に残る", "無料でオープンソース"]},
         "say": "普通のアシスタントとの違いをお話しします。私は、あなたのことや習慣を覚えています。"
                "自分の失敗を自分で直します。個人のデータは、このパソコンに残ります。そして私は無料で、コードは公開されています。"},
        {"kind": "security", "kicker": "安全", "title": "安全", "big": "データはあなたの手元に",
         "points": ["個人データはこのパソコンだけに", "鍵はWindowsの安全な保管庫に", "危険な操作は「はい」の後だけ", "持ち主の声にだけ従う"],
         "say": "次に、安全についてです。個人データはすべて、このパソコンだけに保存されます。"
                "アクセスキーは、Windowsの安全な保管庫にあります。"
                "シャットダウン、削除、メッセージの送信は、あなたが「はい」と言った後にだけ行います。そして、持ち主の声にだけ従います。"},
        {"kind": "layers", "kicker": "構成", "title": "構成", "big": "私の作り",
         "layers": ["画面・WebView、HTML、Canvas", "サーバー・Python、aiohttp", "音声・Whisper、Groq、Piper、Microsoft",
                    "頭脳・Groq、Gemini、Ollama", "データ・SQLite、ローカルのみ"],
         "say": "中身はPythonで作られています。サーバーはaiohttpで動き、画面はWebViewのウィンドウに表示されます。"
                "声の認識はWhisperとGroq、私の声はPiperとMicrosoftが作ります。"
                "難しい質問は、GroqやGeminiのモデル、またはローカルのモデルが考えます。データはすべて、このパソコンのSQLiteに保存されます。"},
        {"kind": "stats", "kicker": "数字で見る", "title": "数字で見る", "big": "数字で見るジャービス",
         "stats": [{"v": s, "l": "スキル"}, {"v": t, "l": "ツール"}, {"v": c, "l": "実行したコマンド"}, {"v": ts, "l": "テスト"}, {"v": 3, "l": "言語"}],
         "say": f"数字でご紹介します。スキルは{s}個、ツールは{t}個、実行したコマンドは{c}回です。"
                f"品質は{ts}組の自動テストで確認しています。そして、ロシア語、英語、日本語の三つの言語を話します。"},
        {"kind": "demo", "kicker": "試してみてください", "title": "試してみてください", "big": "「ジャービス」と呼んでください",
         "phrases": ["ジャービス、天気は？", "ジャービス、テレビをつけて", "ジャービス、ドルのレートは？", "ジャービス、画面に何がある？"],
         "say": "百聞は一見にしかずです。「ジャービス、天気は？」や「ジャービス、テレビをつけて」と話しかけてみてください。準備はできています。"},
        {"kind": "end", "kicker": "ありがとうございました", "title": "ありがとうございました", "big": "ご清聴ありがとうございました",
         "sub": "ご質問をどうぞ", "say": "ご清聴ありがとうございました。ご質問があれば、喜んでお答えします。"},
    ]
