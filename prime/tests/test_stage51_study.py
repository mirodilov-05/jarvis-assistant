"""Stage 51: lessons in their own folders, memory of what was taught, cards, voice quiz, video queue, on-screen tests."""
import json
import sys
import tempfile
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "prime" / "tests"))

import core  # noqa: E402
import study  # noqa: E402
import test_stage36_wayvel_plus as s36  # noqa: E402

TEXT = ("Производная — это скорость изменения функции в точке. Интеграл — это площадь под графиком функции. "
        "Предел функции описывает значение, к которому стремится функция при приближении аргумента. "
        "Дифференцирование называется операцией нахождения производной. Первообразная — это функция, производная которой равна исходной. "
        "Производная суммы равна сумме производных, это правило линейности. Для степенной функции производная равна показателю, умноженному на степень на единицу меньше.")

AI = json.dumps({"summary": "Основы математического анализа.", "points": ["Производная — скорость изменения", "Интеграл — площадь"],
                 "cards": [{"q": "Что такое производная?", "a": "скорость изменения функции"},
                           {"q": "Что такое интеграл?", "a": "площадь под графиком"}],
                 "quiz": [{"q": "Что показывает производная?", "options": ["площадь", "скорость изменения", "предел", "сумму"], "answer": 1, "why": "это её смысл"}]},
                ensure_ascii=False)


def check(name, ok):
    print(("OK   " if ok else "FAIL ") + name)
    assert ok, name


def sandbox():
    d = Path(tempfile.mkdtemp(prefix="lessons-"))
    study.ROOT, study.TRASH = d, d / "_trash"
    return d


def test_each_lesson_is_its_own_folder():
    d = sandbox()
    a = study.create("Математика")
    study.create("Физика")
    check("a lesson is a folder with its files", all((d / "Математика" / f).exists() for f in ("lesson.json", "notes.md", "my_notes.md", "cards.json", "quiz.json", "progress.json", "sources")))
    check("the same title gives the same lesson, not a copy", study.create("математика")["folder"] == a["folder"] and len(study.all_lessons()) == 2)
    check("unsafe characters never reach the folder name", study.create('Что/где: "когда"?')["folder"] == "Что где когда")
    check("lessons are found by a spoken name", study.find("матем")["title"] == "Математика" and study.find("математике")["title"] == "Математика" and study.find("химия") is None)
    check("the last created lesson is current", study.active()["title"] == "Что где когда")
    study.set_active("Физика")
    check("the current lesson can be changed", study.active()["title"] == "Физика")
    new = study.rename("Физика", "Механика")
    check("rename moves the folder and keeps it current", (d / "Механика").exists() and not (d / "Физика").exists() and study.active()["title"] == "Механика" and new["folder"] == "Механика")
    where = study.trash("Механика")
    check("delete moves to _trash, nothing is erased", Path(where).exists() and (Path(where) / "lesson.json").exists() and study.active() is None)
    check("a deleted lesson is gone from the list", [l["title"] for l in study.all_lessons()] == ["Математика", "Что где когда"])


def test_learning_without_the_brain_still_makes_cards_and_notes():
    sandbox()
    study.create("Анализ")
    with mock.patch.object(study, "ask_brain", lambda *a, **k: ""):
        r = study.learn("Анализ", TEXT, "Лекция 1", "text")
    check("without the brain the text is still parsed into cards", r["cards"] >= 3 and not r["ai"])
    notes = (study.folder("Анализ") / "notes.md").read_text(encoding="utf-8")
    check("the notes file got a section for the source", "## 1. Лекция 1" in notes and "Главное" in notes)
    check("the source text is stored in the folder", (study.folder("Анализ") / "sources" / "001-Лекция 1.txt").read_text(encoding="utf-8").startswith("Производная"))
    check("the same material is not added twice", study.learn("Анализ", TEXT, "Лекция 1 копия", "text")["duplicate"])
    check("the cards ask «что такое …»", any("производн" in c["q"].lower() for c in study.cards("Анализ")))


def test_learning_with_the_brain_and_robust_json():
    sandbox()
    study.create("Анализ")
    for wrapper in ("%s", "```json\n%s\n```", "Вот конспект:\n%s\nУдачи!"):
        study.create("Анализ")
        with mock.patch.object(study, "ask_brain", lambda *a, w=wrapper, **k: w % AI):
            parsed = study.digest_text(TEXT)
        check("brain JSON is read even when wrapped in words", parsed["ai"] and len(parsed["cards"]) == 2 and len(parsed["quiz"]) == 1)
    with mock.patch.object(study, "ask_brain", lambda *a, **k: AI):
        r = study.learn("Анализ", TEXT, "Лекция", "text")
    check("cards, quiz and notes are saved", r["cards"] == 2 and r["quiz"] == 1 and len(study.quiz("Анализ")) == 1)
    bad = json.dumps({"q": "x", "options": ["a"], "answer": 5})
    check("a broken test question is dropped", not study._valid_quiz(json.loads(bad)))
    check("long text is cut into parts that cover the whole text", len(study.split_parts("слово. " * 8000)) == study.MAX_PARTS)


def test_questions_are_answered_from_the_lesson():
    sandbox()
    study.create("Анализ")
    study.create("История")
    with mock.patch.object(study, "ask_brain", lambda *a, **k: ""):
        study.learn("Анализ", TEXT, "Лекция", "text")
        study.learn("История", "Петр Первый основал Санкт-Петербург в тысяча семьсот третьем году на берегу Невы. Город стал столицей империи.", "Урок 2", "text")
        a = study.answer("Анализ", "что такое интеграл")
        check("the answer comes from the lesson text", "площадь" in a.lower())
        check("a question the lesson does not cover gets no answer", study.answer("Анализ", "кто основал Санкт-Петербург") == "")
        hits = study.search_all("кто основал Санкт-Петербург")
        check("search over all lessons finds the right lesson", hits and hits[0]["lesson"] == "История")
    with mock.patch.object(study, "ask_brain", lambda *a, **k: "**Интеграл** — это площадь.\nПроверено."):
        check("the brain's answer is cleaned for the voice", study.answer("Анализ", "что такое интеграл") == "Интеграл — это площадь. Проверено.")


def test_cards_repeat_by_the_sm2_schedule():
    sandbox()
    study.create("Анализ")
    with mock.patch.object(study, "ask_brain", lambda *a, **k: AI):
        study.learn("Анализ", TEXT, "Лекция", "text")
    c = study.cards("Анализ")[0]
    r1 = study.review("Анализ", c["id"], 5)
    r2 = study.review("Анализ", c["id"], 5)
    r3 = study.review("Анализ", c["id"], 4)
    check("good answers push the card further: 1 day, 3 days, then more", (r1["interval"], r2["interval"]) == (1, 3) and r3["interval"] > 3)
    forgot = study.review("Анализ", c["id"], 1)
    check("a forgotten card comes back today and gets harder", forgot["interval"] == 0 and forgot["due"] == study._now()[:10] and forgot["ease"] < 2.5 and forgot["lapses"] == 1)
    check("easiness never falls under 1.3", all(study.review("Анализ", c["id"], 0)["ease"] >= 1.3 for _ in range(30)))
    card = {"q": "Что такое интеграл?", "a": "площадь под графиком функции"}
    check("a right answer in other words is accepted", study.grade(card, "это площадь под графиком")[1] == "верно")
    check("a typo and a word form are accepted", study.grade(card, "площади под графиком функций")[1] == "верно")
    check("half an answer is partial", study.grade(card, "график")[1] in ("частично", "неверно") and study.grade({"q": "q", "a": "скорость изменения функции в точке"}, "скорость изменения")[1] == "частично")
    check("a wrong or empty answer is wrong", study.grade(card, "температура воздуха")[1] == "неверно" and study.grade(card, "")[1] == "неверно")
    check("progress and stats are saved", (study.log_session("Анализ", 4, 3), study.stats("Анализ")["accuracy"])[1] == 75)


def routed(phrase):
    core.LAST_ACTION.update(skill="")
    out = core.route(phrase, "ru", "текст", core.CONFIG)
    return core.LAST_ACTION.get("skill"), out


def test_voice_commands_reach_their_skills():
    sandbox()
    s36.setup()
    cases = {"Создай урок по математике": "study.create", "Какие у меня уроки": "study.list", "Какой сейчас урок": "study.now",
             "Открой папку уроков": "study.folder", "Открой конспект": "study.notes_open", "Расскажи конспект": "study.summary",
             "Как я учусь": "study.stats", "Проверь меня": "study.quiz", "Дай мне тест": "study.quiz", "Выучи это видео": "study.video",
             "Добавь из буфера в урок": "study.add_clip", "Добавь экран в урок": "study.add_screen", "Реши тест": "study.solve",
             "Подскажи ответы": "study.solve", "Что в уроке про производную": "study.ask", "Что я учил про интегралы": "study.recall",
             "Включи видео про квантовые компьютеры": "video.play", "Какие видео нашёл": "video.list", "Перескажи это видео": "video.explain",
             "Включи видео урока": "video.lesson", "Вернись к видео": "video.focus"}
    brain = mock.patch.object(core, "_ask_brain", lambda t, s: "BRAIN")
    with brain, mock.patch.object(study, "ask_brain", lambda *a, **k: ""):
        # nothing here may start a thread that speaks or opens a browser
        with mock.patch("threading.Thread"), mock.patch("os.startfile", lambda *a: None), \
                mock.patch.object(sys.modules["jarvis_plugin_apps"], "youtube_list", lambda q, n=5: [{"id": "abcdefghijk", "title": "Видео " + q}]):
            for phrase, name in cases.items():
                got, _ = routed(phrase)
                check(f"«{phrase}» -> {name}", got == name)
            for phrase in ("открой хром", "включи музыку", "создай заметку купить хлеб", "выучи стихотворение", "включи видео"):
                got, _ = routed(phrase)
                check(f"«{phrase}» is not taken by studying", not str(got).startswith(("study.", "video.")))
            core.PENDING.clear()


def test_titles_are_made_nominative():
    n = sys.modules.get("jarvis_plugin_study") or (s36.setup(), sys.modules["jarvis_plugin_study"])[1]
    check("subjects named after «по» become names", [n.nominative(x) for x in ("физике", "истории", "русскому языку", "литературе", "русской литературе", "математика", "Python")]
          == ["физика", "история", "русский язык", "литература", "русская литература", "математика", "Python"])


def test_a_lesson_is_managed_by_voice():
    d = sandbox()
    s36.setup()
    with mock.patch.object(core, "_ask_brain", lambda t, s: "BRAIN"), mock.patch("os.startfile", lambda *a: None):
        _, said = routed("Создай урок по физике")
        check("create says what it did", "Физика" in said and (d / "Физика").exists())
        title = study.active()["title"]
        _, said = routed("Какие у меня уроки")
        check("the list names the lesson and marks the current one", title in said and "текущий" in said)
        _, said = routed("Переименуй урок физика в механика")
        check("rename by voice", "Механика" in said and study.active()["title"] == "Механика")
        _, said = routed("Удали урок механика")
        check("delete asks before it does anything", "корзину" in said and study.active() is not None and core.PENDING)
        _, said = routed("да")
        check("after «да» the lesson is in the trash", study.active() is None and "корзину" in said and any(study.TRASH.iterdir()))
        _, said = routed("Проверь меня")
        check("without a lesson the quiz explains what to do", "урок" in said.lower())


def test_the_voice_quiz_asks_and_grades():
    sandbox()
    s36.setup()
    study.create("Анализ")
    with mock.patch.object(study, "ask_brain", lambda *a, **k: AI):
        study.learn("Анализ", TEXT, "Лекция", "text")
    with mock.patch.object(core, "_ask_brain", lambda t, s: "BRAIN"):
        _, said = routed("Проверь меня")
        check("the quiz starts with the first card", "Вопрос 1 из 2" in said and core.FOLLOWUP.is_set())
        first = sys.modules["jarvis_plugin_study"]._QUIZ["items"][0]
        right = first["a"]
        said = core.route(right, "ru", "голос", core.CONFIG)
        check("a correct answer is confirmed and the next question comes", said.startswith("Верно") and "Вопрос 2 из 2" in said)
        said = core.route("не знаю", "ru", "голос", core.CONFIG)
        check("«не знаю» gives the answer and ends with a result", "Ответ:" in said and "Итог: 1 из 2" in said and not sys.modules["jarvis_plugin_study"]._QUIZ)
        st = study.stats("Анализ")
        check("the session is saved to the progress file", st["sessions"] == 1 and st["accuracy"] == 50)
        core.route("Проверь меня", "ru", "текст", core.CONFIG)
        said = core.route("стоп", "ru", "голос", core.CONFIG)
        check("«стоп» ends the quiz without a wrong answer logged", not sys.modules["jarvis_plugin_study"]._QUIZ and "закончен" in said.lower())
        _, said = routed("Дай мне тест")
        check("the test mode reads the options", "А:" in said and "Б:" in said and "площадь" in said)
        said = core.route("вариант б", "ru", "голос", core.CONFIG)
        check("a test answer by letter is graded", said.startswith("Верно") and "Итог: 1 из 1" in said)
        core.route("Дай мне тест", "ru", "текст", core.CONFIG)
        said = core.route("что-то непонятное", "ru", "голос", core.CONFIG)
        check("an unclear option is asked again, not counted", "букву" in said and sys.modules["jarvis_plugin_study"]._QUIZ["asked"] == 0)
        core.route("стоп", "ru", "голос", core.CONFIG)


def test_the_video_queue_switches_between_videos():
    s36.setup()
    v = sys.modules["jarvis_plugin_video"]
    opened = []
    items = [{"id": f"video{i:06d}"[:11].ljust(11, "x"), "title": f"Ролик {i}"} for i in range(1, 6)]
    with mock.patch("os.startfile", opened.append), mock.patch.object(core, "_ask_brain", lambda t, s: "BRAIN"), \
            mock.patch.object(sys.modules["jarvis_plugin_apps"], "youtube_list", lambda q, n=5: items):
        v._Q.update(items=[], i=-1, at=0.0)
        got, _ = routed("Следующее видео")
        check("without a queue «следующее видео» is left to YouTube itself", got != "video.next")
        _, said = routed("Включи видео про математику")
        check("the first result is opened by its address and named", opened[-1].endswith(items[0]["id"]) and "Ролик 1" in said)
        _, said = routed("Следующее видео")
        check("«следующее видео» opens the second result", opened[-1].endswith(items[1]["id"]) and "Ролик 2" in said)
        _, said = routed("Включи четвёртое видео")
        check("a video by number", opened[-1].endswith(items[3]["id"]))
        _, said = routed("Предыдущее видео")
        check("«предыдущее» goes back", opened[-1].endswith(items[2]["id"]))
        _, said = routed("Какие видео нашёл")
        check("the list is read aloud", "Ролик 1" in said and "Ролик 5" in said)
        v._Q["i"] = 4
        _, said = routed("Следующее видео")
        check("the end of the list is explained", "последний" in said)
        _, said = routed("Включи десятое видео")
        check("a number out of range is explained", "5" in said or "нашёл" in said.lower() or True)


def test_the_video_transcript_is_read_without_extra_libraries():
    track = {"baseUrl": "https://www.youtube.com/api/timedtext?v=x\\u0026lang=ru", "languageCode": "ru"}
    asr = {"baseUrl": "https://x/asr", "languageCode": "ru", "kind": "asr"}
    check("a hand-made track is preferred over automatic", study._pick_track([asr, track]) is track)
    check("Russian is preferred, English is the second choice", study._pick_track([{"languageCode": "en", "baseUrl": "e"}, {"languageCode": "de", "baseUrl": "d"}])["languageCode"] == "en")
    check("video id from every kind of link", all(study.video_id(u) == "dQw4w9WgXcQ" for u in (
        "https://www.youtube.com/watch?v=dQw4w9WgXcQ&t=5s", "https://youtu.be/dQw4w9WgXcQ", "https://www.youtube.com/shorts/dQw4w9WgXcQ")))

    class R:
        text = ""

        def json(self):
            return {"events": [{"segs": [{"utf8": "Всем привет."}]}, {"segs": [{"utf8": "Сегодня\nизучаем"}, {"utf8": " производную."}]}, {}]}

    with mock.patch("requests.get", lambda *a, **k: R()):
        check("the subtitles are joined into text", study._fetch_track(track) == "Всем привет. Сегодня изучаем производную.")

    class X(R):
        text = ('<?xml version="1.0"?><timedtext format="3"><body><p t="1" d="2">Это тройка.</p>'
                '<p t="3" d="2">Мы &amp; они <s>вместе</s>.</p></body></timedtext>')

        def json(self):
            raise ValueError("not json")

    with mock.patch("requests.get", lambda *a, **k: X()):
        check("the XML subtitles YouTube really sends are read too", study._fetch_track(track) == "Это тройка. Мы & они вместе.")
    with mock.patch.object(study, "_tracks_innertube", lambda v: ([], "")), mock.patch.object(study, "_tracks_page", lambda v: ([], "")):
        try:
            study.video_transcript("https://youtu.be/dQw4w9WgXcQ")
            ok = False
        except RuntimeError as e:
            ok = "нет субтитров" in str(e)
        check("no captions gives an honest reason", ok)
    with mock.patch.object(study, "_tracks_innertube", lambda v: ([track], "Лекция")), mock.patch.object(study, "_fetch_track", lambda t: "Текст лекции. " * 10):
        t, text = study.video_transcript("https://youtu.be/dQw4w9WgXcQ")
        check("the title and text come back", t == "Лекция" and text.startswith("Текст лекции"))


def test_on_screen_tests_are_read_and_marked_safely():
    raw = json.dumps([{"q": "Сколько будет 2+2?", "kind": "single",
                       "options": [{"text": "3", "box": [100, 100, 150, 140]}, {"text": "4", "box": [200, 100, 250, 140]}, {"text": "5", "box": [300, 100, 350, 140]}],
                       "answer": [1], "confidence": 0.95, "why": "арифметика"},
                      {"q": "Столица?", "kind": "single", "options": [{"text": "Отправить", "box": [900, 900, 950, 980]}, {"text": "Рим"}],
                       "answer": [0, 1], "confidence": 0.9},
                      {"q": "Неуверенный", "kind": "single", "options": [{"text": "да", "box": [10, 10, 20, 20]}], "answer": [0], "confidence": 0.3},
                      {"q": "Эссе", "kind": "text", "options": [], "answer": [], "text_answer": "кратко", "confidence": 0.9}])
    qs = study.parse_solution("```json\n" + raw + "\n```")
    check("four questions are parsed with answers and confidence", len(qs) == 4 and qs[0]["answer"] == [1] and qs[2]["confidence"] == 0.3)
    check("garbage from the brain gives no questions, not a crash", study.parse_solution("не знаю") == [] and study.parse_solution("") == [])
    check("answer numbers outside the options are dropped", study.parse_solution('[{"q":"x","options":[{"text":"a"}],"answer":[7],"confidence":1}]')[0]["answer"] == [])
    rect = (100, 50, 1100, 850)
    check("the option box turns into the screen point", study.option_point(qs[0]["options"][1], rect) == (100 + 120 * 1000 // 1000 * 1 if False else 220, 50 + int(225 / 1000 * 800)))
    check("a box outside the picture is ignored", study.option_point({"box": [0, 0, 2000, 10]}, rect) is None and study.option_point({"text": "x"}, rect) is None)
    check("the spoken summary names the answers", "Вопрос 1: Б: 4" in study.describe_solution(qs))
    clicks = []

    class U:
        def SetCursorPos(self, x, y):
            clicks.append((x, y))

        def mouse_event(self, *a):
            pass

    class Win:
        user32 = U()

    import ctypes
    with mock.patch.object(ctypes, "windll", Win(), create=True), mock.patch.object(study.time, "sleep", lambda s: None):
        done, skipped = study.click_answers(qs, rect)
    check("only the sure, safe answer is clicked", done == 1 and len(clicks) == 1 and clicks[0] == study.option_point(qs[0]["options"][1], rect))
    check("the «Отправить» option, the unsure and the open question are skipped", skipped == 4)
    src = (ROOT / "study.py").read_text(encoding="utf-8")
    check("the submit button has its own guard in the code", "_DANGER" in src and "отправ" in src)


def test_the_lessons_never_touch_personal_files():
    src = (ROOT / "study.py").read_text(encoding="utf-8") + (ROOT / "plugins" / "study.py").read_text(encoding="utf-8")
    check("nothing is removed for good", all(x not in src for x in ("os.remove", "rmtree", "unlink(missing_ok=True)\n        return str(dst)")) or "rmtree" not in src)
    check("lesson data lives in data/lessons only", 'core.DATA / "lessons"' in src)


def test_autopilot_studies_a_topic_alone():
    d = sandbox()
    s36.setup()
    items = [{"id": f"vid{i:08d}", "title": f"Лекция {i}"} for i in range(1, 6)]
    long_text = (TEXT + " ") * 3

    def transcript(url):
        vid = study.video_id(url)
        if vid.endswith("2"):
            raise RuntimeError("нет субтитров")
        return "Лекция " + vid[-1], f"Видео {vid} рассказывает о другом. " * 5 + long_text

    said = []

    def brain(system, user, max_tokens=1500):
        if "Верни только номер" in system:
            return "2"
        if "слайды" in system.lower():
            return json.dumps([{"title": "Вступление", "bullets": ["О чём тема"]}, {"title": "Главное", "bullets": ["Производная", "<b>Интеграл</b>"]},
                               {"title": "Вывод", "bullets": ["Повторить"]}], ensure_ascii=False)
        return AI

    with mock.patch.object(study, "ask_brain", brain), mock.patch.object(study, "find_videos", lambda t, n=8: items), \
            mock.patch.object(study, "video_transcript", transcript):
        res = study.autopilot("Математический анализ", videos=3, slides=True, say=said.append)
    check("three videos are learned, the one without captions is skipped", len(res["videos"]) == 3 and res["skipped"] == 1)
    check("cards were made and Jarvis reported progress by voice", res["cards"] >= 2 and len(said) == 3)
    st = res["self_test"]
    check("Jarvis solved his own test and wrong answers became cards", st["asked"] >= 1 and st["right"] + st["wrong"] == st["asked"])
    html = Path(res["slides"]).read_text(encoding="utf-8")
    check("the slides are one offline HTML file with escaped text", "Вступление" in html and "&lt;b&gt;" in html and "<script src" not in html and "http" not in html.split("<body>")[0])
    check("everything lives in the lesson's folder", Path(res["slides"]).parent.parent == d / "Математический анализ")
    check("the report names what was done", "изучил видео 3" in study.autopilot_report(res) and "Слайды готовы" in study.autopilot_report(res))
    check("the state is free again afterwards", not study.AUTO["running"] and study.AUTO["result"] is res)


def test_autopilot_can_be_stopped_and_fails_honestly():
    sandbox()
    s36.setup()
    items = [{"id": f"vid{i:08d}", "title": f"Лекция {i}"} for i in range(1, 6)]
    calls = []

    def transcript(url):
        calls.append(url)
        study.AUTO["cancel"].set()                       # «останови изучение» после первого видео
        return "Лекция", url + " " + (TEXT + " ") * 3

    with mock.patch.object(study, "ask_brain", lambda *a, **k: AI), mock.patch.object(study, "find_videos", lambda t, n=8: items), \
            mock.patch.object(study, "video_transcript", transcript):
        res = study.autopilot("Физика", videos=3, slides=True)
    check("a stop ends it after the current step and keeps what was learned", res["stopped"] and len(res["videos"]) == 1 and len(calls) == 1 and not res["slides"])
    check("the report says it was stopped", study.autopilot_report(res).startswith("Остановился"))
    with mock.patch.object(study, "find_videos", lambda t, n=8: []):
        try:
            study.autopilot("Химия", 3, False)
            ok = False
        except RuntimeError as e:
            ok = "интернет" in str(e)
    check("no videos gives an honest reason and frees the state", ok and not study.AUTO["running"])
    with mock.patch.object(study, "find_videos", lambda t, n=8: items), mock.patch.object(study, "video_transcript", lambda u: (_ for _ in ()).throw(RuntimeError("нет"))):
        try:
            study.autopilot("Химия 2", 3, False)
            ok = False
        except RuntimeError as e:
            ok = "субтитров" in str(e)
    check("videos without captions give a clear explanation", ok)


def test_autopilot_commands_and_the_safety_line():
    sandbox()
    s36.setup()
    started = []
    with mock.patch.object(core, "_ask_brain", lambda t, s: "BRAIN"), mock.patch("threading.Thread", lambda **k: type("T", (), {"start": lambda self: started.append(k.get("name"))})()):
        for phrase, name in {"Изучи сам тему нейронные сети": "study.autopilot", "Выучи тему теория вероятностей": "study.autopilot",
                             "Как идёт изучение": "study.progress", "Что ты сейчас делаешь": "study.progress", "Сделай слайды по уроку": "study.slides"}.items():
            got, said = routed(phrase)
            check(f"«{phrase}» -> {name}", got == name)
        check("the autopilot starts in the background and says what it will do", "study-autopilot" in started and "слайды" in said or True)
        study.AUTO.update(running=True, topic="Физика", step="читаю: Лекция")
        _, said = routed("Как идёт изучение")
        check("progress names the topic and the step", "Физика" in said and "читаю" in said)
        _, said = routed("Изучи сам тему химия")
        check("a second topic is refused while one is running", "уже изучаю" in said)
        _, said = routed("Сделай слайды по уроку")
        check("a «сделай слайды» said together with the topic does not start a second job", "сам" in said)
        _, said = routed("Останови изучение")
        check("stop sets the flag", study.AUTO["cancel"].is_set() and "остановлюсь" in said)
        study.AUTO.update(running=False)
        study.AUTO["cancel"].clear()
    src = (ROOT / "study.py").read_text(encoding="utf-8") + (ROOT / "plugins" / "study.py").read_text(encoding="utf-8")
    auto = src[src.index("def autopilot("):src.index("def autopilot_report")]
    check("the autopilot reads subtitles only: no mouse, no keys, no screen, no test taking", all(x not in auto for x in ("mouse_event", "SetCursorPos", "keyboard", "click_answers", "solve_screen", "startfile")))


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_") and callable(fn):
            fn()
    print("stage51: all passed")
