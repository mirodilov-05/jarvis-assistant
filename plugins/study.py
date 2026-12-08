"""Учёба голосом: уроки в отдельных папках, конспект из видео и файлов, вопросы по уроку, опрос, тесты на экране.

Всё хранится в data/lessons/<урок>/ (см. study.py). Долгие дела (конспект, субтитры) идут в фоне: Джарвис сразу
отвечает «принял» и сам скажет, когда готово.
"""

from __future__ import annotations

import glob
import os
import re
import sys
import threading
import time

import core
import study
from core import Ctx, ask_confirm, skill

NEED = "Сначала выберите урок: «создай урок …» или «открой урок …»."
_QUIZ: dict = {}            # идёт опрос: {lesson, items, i, right, asked, at, mode}
_LAST_TEST: dict = {}       # последний разобранный тест на экране (для «отметь ответы»)
_ORD = {"перв": 0, "втор": 1, "трет": 2, "четв": 3, "пят": 4, "один": 0, "два": 1, "три": 2, "четыре": 3, "пять": 4,
        "а": 0, "б": 1, "в": 2, "г": 3, "д": 4, "1": 0, "2": 1, "3": 2, "4": 3, "5": 4}


def _bg(job, start: str = "") -> str:
    """Долгое дело в фоне: сразу ответ, результат озвучим сами."""
    def run():
        try:
            core.speak(job() or "Готово.", "ru")
        except Exception as e:  # noqa: BLE001
            core.log.exception("study job failed")
            core.speak(str(e) or "Не получилось.", "ru")
    threading.Thread(target=run, daemon=True, name="study-job").start()
    return start


def _lesson(ctx: Ctx, name: str = "") -> dict | None:
    return study.find(name) if name else study.active()


def _pc():
    return sys.modules.get("jarvis_plugin_pc_plus")


def _yt():
    return sys.modules.get("jarvis_plugin_youtube_plus")


def _n(x: int, one: str, few: str, many: str) -> str:
    x = abs(x)
    return one if x % 10 == 1 and x % 100 != 11 else few if 2 <= x % 10 <= 4 and not 12 <= x % 100 <= 14 else many


def _report(r: dict) -> str:
    if r.get("duplicate"):
        return "Этот материал уже есть в уроке, второй раз не добавляю."
    bits = [f"{r['cards']} {_n(r['cards'], 'карточка', 'карточки', 'карточек')}"]
    if r.get("quiz"):
        bits.append(f"{r['quiz']} {_n(r['quiz'], 'вопрос', 'вопроса', 'вопросов')} теста")
    how = "" if r.get("ai") else " Мозг сейчас недоступен, поэтому конспект простой; позже можно пересобрать."
    return "Готово: конспект записан, " + ", ".join(bits) + "." + how + (" " + r["summary"][:240] if r.get("summary") else "")


# ---------------------------------------------------------------- уроки: создать, список, выбрать

_CASE = [(re.compile(r"ике$"), "ика"), (re.compile(r"ии$"), "ия"), (re.compile(r"(тур|ратур)е$"), r"\g<1>а"),
         (re.compile(r"(ск|н)ой$"), r"\g<1>ая"), (re.compile(r"(ск|н)ому$"), r"\g<1>ий"), (re.compile(r"языку$"), "язык"),
         (re.compile(r"(ск|н)ом$"), r"\g<1>ий")]


def nominative(phrase: str) -> str:
    """«по физике» -> «физика», «по русскому языку» -> «русский язык»: название папки — в именительном падеже."""
    out = []
    for w in phrase.split():
        for rx, to in _CASE:
            if rx.search(w.lower()):
                w = rx.sub(to, w, count=1)
                break
        out.append(w)
    return " ".join(out)


@skill("study.create", title={"ru": "Создать урок (папка с конспектом и карточками)"},
       patterns={"ru": [r"^(?:джарвис )?(?:создай|создать|заведи|начни|добавь|сделай) (?:новый )?урок(?: по| про| на тему| о| об)? (?P<n>.+)$",
                        r"^(?:джарвис )?новый урок(?: по| про| на тему| о| об)? (?P<n>.+)$"]},
       examples={"ru": ["Создай урок по математике"]}, priority=3)
def create(ctx: Ctx) -> str:
    name = nominative(ctx.group("n"))
    have = study.find(name, exact=True)
    l = study.create(name[:1].upper() + name[1:])
    study.set_active(l["folder"])
    if have:
        return f"Урок «{l['title']}» уже есть, он теперь текущий."
    return (f"Создал урок «{l['title']}», это отдельная папка. Теперь можно говорить «выучи это видео», "
            "«добавь в урок …» или «добавь файл» — я всё запомню.")


@skill("study.list", title={"ru": "Какие у меня уроки"},
       patterns={"ru": [r"^(?:джарвис )?(?:какие у меня|перечисли|назови|покажи мои|покажи список) (?:все )?уроки(?: у меня есть)?$",
                        r"^(?:джарвис )?(?:список уроков|уроки у меня|какие уроки у меня(?: есть)?)$"]},
       examples={"ru": ["Какие у меня уроки"]}, priority=3)
def lst(ctx: Ctx) -> str:
    ls = study.all_lessons()
    if not ls:
        return "Уроков пока нет. Скажите «создай урок по …»."
    cur = (study.active() or {}).get("folder")
    parts = [f"«{l['title']}»" + (" (текущий)" if l["folder"] == cur else "") + f", карточек {l['cards']}" for l in ls[:8]]
    return f"Уроков {len(ls)}: " + "; ".join(parts) + "."


@skill("study.open", title={"ru": "Открыть урок и сделать текущим"},
       patterns={"ru": [r"^(?:джарвис )?(?:открой|выбери|включи|перейди к|переключись на|давай|продолжим|продолжи) урок\w* (?P<n>.+)$",
                        r"^(?:джарвис )?(?:учим|учи|занимаемся) урок\w* (?P<n>.+)$"]},
       examples={"ru": ["Открой урок математика"]}, priority=3)
def open_lesson(ctx: Ctx) -> str:
    l = study.find(ctx.group("n"))
    if not l:
        return f"Не нашёл урок «{ctx.group('n')}». Скажите «какие у меня уроки»."
    study.set_active(l["folder"])
    st = study.stats(l["folder"])
    return f"Урок «{l['title']}» открыт. Карточек {st['cards']}, к повторению {st['due']}."


@skill("study.now", title={"ru": "Какой сейчас урок"},
       patterns={"ru": [r"^(?:джарвис )?(?:какой|что за) (?:сейчас |у нас )?(?:текущий )?урок(?: сейчас)?$",
                        r"^(?:джарвис )?(?:текущий|активный) урок$"]},
       examples={"ru": ["Какой сейчас урок"]}, priority=3)
def now(ctx: Ctx) -> str:
    l = study.active()
    return f"Сейчас урок «{l['title']}»." if l else NEED


@skill("study.folder", title={"ru": "Открыть папку урока или всех уроков"},
       patterns={"ru": [r"^(?:джарвис )?(?:открой|покажи) папк\w+ (?:всех )?уроков$",
                        r"^(?:джарвис )?(?:открой|покажи) папк\w+ урока(?: (?P<n>.+))?$"]},
       examples={"ru": ["Открой папку уроков"]}, priority=3)
def folder(ctx: Ctx) -> str:
    n = ctx.match.groupdict().get("n")
    if "уроков" in ctx.norm and not n:
        study.open_folder()
        return "Открываю папку со всеми уроками."
    l = study.find(n) if n else study.active()
    if not l:
        return NEED if not n else f"Не нашёл урок «{n}»."
    study.open_folder(l["folder"])
    return f"Открываю папку урока «{l['title']}»."


@skill("study.notes_open", title={"ru": "Открыть конспект урока"},
       patterns={"ru": [r"^(?:джарвис )?(?:открой|покажи) конспект(?: урока)?(?: (?P<n>.+))?$"]},
       examples={"ru": ["Открой конспект"]}, priority=3)
def notes_open(ctx: Ctx) -> str:
    l = _lesson(ctx, ctx.group("n"))
    if not l:
        return NEED
    p = study.folder(l["folder"]) / "notes.md"
    try:
        os.startfile(str(p))      # type: ignore[attr-defined]
    except Exception:  # noqa: BLE001
        return "Не получилось открыть конспект."
    return f"Открываю конспект урока «{l['title']}»."


@skill("study.rename", title={"ru": "Переименовать урок"},
       patterns={"ru": [r"^(?:джарвис )?переименуй урок (?P<a>.+?) в (?P<b>.+)$"]},
       examples={"ru": ["Переименуй урок математика в алгебра"]}, priority=3)
def rename(ctx: Ctx) -> str:
    l = study.find(ctx.group("a"))
    if not l:
        return f"Не нашёл урок «{ctx.group('a')}»."
    try:
        new = study.rename(l["folder"], ctx.group("b"))
    except ValueError as e:
        return str(e)
    return f"Переименовал: теперь урок называется «{new['title']}»."


@skill("study.delete", title={"ru": "Удалить урок (уходит в корзину уроков)"},
       patterns={"ru": [r"^(?:джарвис )?(?:удали|убери|сотри) урок\w* (?P<n>.+)$"]},
       examples={"ru": ["Удали урок физика"]}, priority=3)
def delete(ctx: Ctx):
    l = study.find(ctx.group("n"))
    if not l:
        return f"Не нашёл урок «{ctx.group('n')}»."

    def go() -> str:
        study.trash(l["folder"])
        return f"Урок «{l['title']}» убрал в корзину уроков. Папка _trash, оттуда его можно вернуть руками."
    return ask_confirm(ctx, f"Убрать урок «{l['title']}» с карточками и конспектом в корзину?", go)


# ---------------------------------------------------------------- материал: текст, буфер, файл, экран, видео

def _deep_later(l: dict, r: dict) -> dict:
    """После того как материал выучен — «разбор глубже» тихо в фоне (study.auto_deep, по умолчанию да)."""
    if r.get("duplicate") or not r.get("source") or not core.setting("study", "auto_deep", True):
        return r

    def run():
        try:
            study.deep_dive(l["folder"], r["source"])
        except Exception:  # noqa: BLE001
            core.log.warning("study: разбор глубже не получился", exc_info=True)
    threading.Thread(target=run, daemon=True, name="study-deep").start()
    return r


def _learn(l: dict, text: str, label: str, kind: str, url: str = "") -> str:
    return _bg(lambda: _report(_deep_later(l, study.learn(l["folder"], text, label, kind, url))),
               f"Принял, разбираю материал для урока «{l['title']}». Скажу, когда конспект будет готов.")


@skill("study.add_text", title={"ru": "Добавить текст в урок"},
       patterns={"ru": [r"^(?:джарвис )?(?:запомни|добавь|запиши) в урок[еу]? (?P<t>.{20,})$"]},
       examples={"ru": ["Запомни в уроке производная показывает скорость изменения функции"]}, priority=3)
def add_text(ctx: Ctx) -> str:
    l = study.active()
    if not l:
        return NEED
    return _learn(l, ctx.group("t"), "Заметка голосом", "text")


@skill("study.add_clip", title={"ru": "Добавить в урок то, что в буфере обмена"},
       patterns={"ru": [r"^(?:джарвис )?(?:добавь|запомни|выучи|законспектируй) (?:это |то )?(?:из буфера|что в буфере|текст из буфера)(?: в урок)?$",
                        r"^(?:джарвис )?(?:добавь|выучи) буфер обмена в урок$"]},
       examples={"ru": ["Добавь из буфера в урок"]}, priority=3)
def add_clip(ctx: Ctx) -> str:
    l = study.active()
    if not l:
        return NEED
    pc = _pc()
    text = (pc.clip_get() if pc else "") or ""
    if len(text.strip()) < 20:
        return "В буфере обмена нет текста. Выделите его, нажмите Ctrl+C и повторите."
    if re.match(r"https?://\S+$", text.strip()) and study.video_id(text):
        return _video(l, text.strip())
    return _learn(l, text, "Из буфера обмена", "text")


@skill("study.add_file", title={"ru": "Добавить файл (PDF, Word, текст) в урок"},
       patterns={"ru": [r"^(?:джарвис )?(?:добавь|выучи|законспектируй|прочитай) (?:последний |новый )?(?:скачанный |загруженный )?файл(?: из загрузок)?(?: в урок)?$",
                        r"^(?:джарвис )?(?:добавь|выучи|законспектируй) (?:файл )?(?P<p>[a-zA-Z]:[\\/].+)$"]},
       examples={"ru": ["Добавь последний файл из загрузок в урок"]}, priority=3)
def add_file(ctx: Ctx) -> str:
    l = study.active()
    if not l:
        return NEED
    path = ctx.match.groupdict().get("p")
    if not path:
        dl = os.path.join(os.path.expanduser("~"), "Downloads")
        files = [f for f in glob.glob(os.path.join(dl, "*")) if f.lower().endswith((".pdf", ".docx", ".txt", ".md"))]
        if not files:
            return "В загрузках нет PDF, Word или текстовых файлов."
        path = max(files, key=os.path.getmtime)
    name = os.path.basename(path)

    def job() -> str:
        text = study.read_file(path)
        if len(text.strip()) < 20:
            return f"В файле «{name}» не нашёл текста (возможно, это скан-картинка)."
        return f"Файл «{name}»: " + _report(study.learn(l["folder"], text, name, "file"))
    return _bg(job, f"Читаю файл «{name}» для урока «{l['title']}».")


@skill("study.add_screen", title={"ru": "Прочитать экран и добавить в урок (слайд, страница, доска)"},
       patterns={"ru": [r"^(?:джарвис )?(?:добавь|запиши|законспектируй|прочитай и запомни) (?:этот )?(?:экран|слайд|страницу|окно)(?: в урок)?$",
                        r"^(?:джарвис )?(?:прочитай экран и добавь в урок)$"]},
       examples={"ru": ["Добавь экран в урок"]}, priority=3)
def add_screen(ctx: Ctx) -> str:
    l = study.active()
    if not l:
        return NEED

    def job() -> str:
        import base64

        import cloud
        import vision
        title, img = vision.capture()
        if vision._is_blank(img):
            return "Экран для меня чёрный, прочитать не могу."
        data = base64.b64encode(vision.png(vision.shrink(img))).decode()
        text = cloud.look("Перепиши весь осмысленный текст со снимка дословно, по порядку, без комментариев. "
                          "Формулы и схемы опиши словами.", "Что написано на экране?", data, max_tokens=1800)
        return _report(study.learn(l["folder"], text, f"Экран: {title}"[:60], "screen"))
    return _bg(job, "Читаю экран.")


def _video(l: dict, url: str) -> str:
    def job() -> str:
        title, text = study.video_transcript(url)
        return f"Видео «{title[:60]}». " + _report(_deep_later(l, study.learn(l["folder"], text, title, "video", url)))
    return _bg(job, f"Смотрю видео и конспектирую в урок «{l['title']}». Это займёт меньше минуты.")


@skill("study.video", title={"ru": "Выучить видео с YouTube (конспект, карточки, тест)"},
       patterns={"ru": [r"^(?:джарвис )?(?:выучи|учи|законспектируй|конспектируй|изучи|посмотри и запомни|добавь в урок) (?:это |текущее |открытое )?(?:видео|ролик)(?: в урок)?$",
                        r"^(?:джарвис )?посмотри (?:это )?видео и (?:выучи|законспектируй|запомни)$"]},
       examples={"ru": ["Выучи это видео"]}, priority=3)
def video(ctx: Ctx) -> str:
    l = study.active()
    if not l:
        return NEED
    y = _yt()
    url = y.current_url() if y else ""
    if not url or not study.video_id(url):
        return "Не вижу открытого видео YouTube. Откройте его или скопируйте ссылку и повторите."
    return _video(l, url)


# ---------------------------------------------------------------- вопросы и повторение

@skill("study.ask", title={"ru": "Ответить по материалам урока"},
       patterns={"ru": [r"^(?:джарвис )?(?:по уроку|по конспекту|спроси урок|спроси у урока) (?P<q>.+)$",
                        r"^(?:джарвис )?что (?:в уроке|в конспекте|у меня в уроке) (?:про|о|об) (?P<q>.+)$"]},
       examples={"ru": ["Что в уроке про производную"]}, priority=3)
def ask(ctx: Ctx) -> str:
    l = study.active()
    if not l:
        return NEED
    q = ctx.group("q")

    def job() -> str:
        a = study.answer(l["folder"], q)
        return a or f"В уроке «{l['title']}» об этом ничего не нашёл."
    return _bg(job, "")


@skill("study.recall", title={"ru": "Что я учил про … (поиск по всем урокам)"},
       patterns={"ru": [r"^(?:джарвис )?что (?:я )?(?:учил|изучал|проходили|мы проходили|записано) (?:про|о|об) (?P<q>.+)$"]},
       examples={"ru": ["Что я учил про интегралы"]}, priority=3)
def recall(ctx: Ctx) -> str:
    q = ctx.group("q")
    hits = study.search_all(q, 2)
    if not hits:
        return f"Ни в одном уроке про «{q}» ничего нет."
    h = hits[0]
    sents = re.split(r"(?<=[.!?…])\s+", h["text"])
    qw = set(study.words(q))
    sents.sort(key=lambda s: -len(qw & set(study.words(s))))
    return f"В уроке «{h['lesson']}»: " + " ".join(sents[:2])


@skill("study.summary", title={"ru": "Кратко пересказать урок"},
       patterns={"ru": [r"^(?:джарвис )?(?:расскажи|перескажи|повтори|скажи)(?: мне)? (?:кратко )?(?:про |о |об )?(?:урок|конспект)(?: (?P<n>.+))?$",
                        r"^(?:джарвис )?о ч[её]м (?:этот )?урок$"]},
       examples={"ru": ["О чём урок"]}, priority=3)
def summary(ctx: Ctx) -> str:
    l = _lesson(ctx, ctx.match.groupdict().get("n") or "")
    if not l:
        return NEED
    s = study.summary(l["folder"])
    return f"Урок «{l['title']}»: " + s if s else f"В уроке «{l['title']}» пока нет материалов. Добавьте видео или файл."


@skill("study.stats", title={"ru": "Как я учусь: карточки, повторения, точность"},
       patterns={"ru": [r"^(?:джарвис )?(?:как (?:мои )?успехи|как я учусь|сколько (?:у меня )?карточек|мой прогресс в учёбе|прогресс по уроку)$"]},
       examples={"ru": ["Как я учусь"]}, priority=3)
def stats(ctx: Ctx) -> str:
    l = study.active()
    if not l:
        return NEED
    s = study.stats(l["folder"])
    acc = f", точность ответов {s['accuracy']} процентов" if s["accuracy"] is not None else ""
    return f"Урок «{l['title']}»: карточек {s['cards']}, к повторению сегодня {s['due']}, выучено {s['learned']}, опросов {s['sessions']}{acc}."


# ---------------------------------------------------------------- опрос: карточки и тест, голосом

def _say_item() -> str:
    it = _QUIZ["items"][_QUIZ["i"]]
    head = f"Вопрос {_QUIZ['i'] + 1} из {len(_QUIZ['items'])}. "
    if _QUIZ["mode"] == "test":
        opts = " ".join(f"{k}: {o}." for k, o in zip("АБВГД", it["options"]))
        return head + it["q"] + " " + opts
    return head + it["q"]


def _finish(why: str = "") -> str:
    if not _QUIZ:
        return ""
    l, asked, right = _QUIZ["lesson"], _QUIZ["asked"], _QUIZ["right"]
    _QUIZ.clear()
    if asked:
        study.log_session(l["folder"], asked, right)
        pct = round(100 * right / asked)
        mark = "отлично" if pct >= 85 else "хорошо" if pct >= 60 else "стоит повторить"
        return f"{why}Итог: {right} из {asked}, {pct} процентов, {mark}."
    return why + "Опрос закончен."


@skill("study.quiz", title={"ru": "Проверить меня по уроку (опрос карточками или тестом)"},
       patterns={"ru": [r"^(?:джарвис )?(?:проверь меня|устрой(?: мне)? (?:опрос|экзамен)|опроси меня|давай повторим|повторим урок|карточки)(?: по уроку (?P<n>.+))?$",
                        r"^(?:джарвис )?(?:дай|устрой|проведи) (?:мне )?(?P<t>тест)(?: по уроку (?P<n2>.+))?$"]},
       examples={"ru": ["Проверь меня"]}, priority=3)
def quiz(ctx: Ctx) -> str:
    g = ctx.match.groupdict()
    l = _lesson(ctx, g.get("n") or g.get("n2") or "")
    if not l:
        return NEED
    if g.get("t"):
        items = study.quiz(l["folder"])[:8]
        mode = "test"
    else:
        items = study.due_cards(l["folder"], 8)
        mode = "cards"
    if not items:
        return f"В уроке «{l['title']}» пока нечего спрашивать. Добавьте материал: видео, файл или текст."
    _QUIZ.clear()
    _QUIZ.update(lesson=l, items=items, i=0, right=0, asked=0, mode=mode, at=time.time())
    core.FOLLOWUP.set()
    return ("Начинаю тест по уроку. Отвечайте буквой или номером варианта; «стоп» — закончить. " if mode == "test"
            else "Начинаю опрос. Отвечайте своими словами; «не знаю» — подсказка, «стоп» — закончить. ") + _say_item()


_STOP = re.compile(r"^(?:стоп|хватит|закончи|заканчивай|выйди|выход|отмена|всё|все|достаточно)\b")
_SKIP = re.compile(r"^(?:не знаю|пропусти|дальше|не помню|следующий)\b")
_REPEAT = re.compile(r"^(?:повтори(?: вопрос| ещё раз| еще раз)?|ещё раз|еще раз|не расслышал|что)$")


def _pick_option(norm: str, n: int) -> int | None:
    for w in norm.split():
        w = w.strip()
        for k, v in _ORD.items():
            if (len(k) > 1 and w.startswith(k)) or w == k:
                return v if v < n else None
    return None


def _intercept(text: str, lang: str, source: str):
    """Пока идёт опрос, ответы на вопросы забирает он. Любой другой длинный разговор опрос не держит."""
    if not _QUIZ:
        return None
    if time.time() - _QUIZ["at"] > 600:
        _QUIZ.clear()
        return None
    norm = core.normalize(text, "ru").replace("джарвис", "").strip()
    if not norm:
        return ""
    _QUIZ["at"] = time.time()
    core.FOLLOWUP.set()
    if _STOP.search(norm):
        return _finish()
    if _REPEAT.search(norm):
        return _say_item()
    it = _QUIZ["items"][_QUIZ["i"]]
    lid = _QUIZ["lesson"]["folder"]
    _QUIZ["asked"] += 1
    if _QUIZ["mode"] == "test":
        pick = None if _SKIP.search(norm) else _pick_option(norm, len(it["options"]))
        if pick is None and not _SKIP.search(norm):
            _QUIZ["asked"] -= 1
            return "Не понял вариант. Скажите букву или номер: А, Б, В или Г."
        ok = pick == it["answer"]
        verdict = "Верно." if ok else f"Нет. Правильно: {'АБВГД'[it['answer']]}, {it['options'][it['answer']]}."
        if it.get("why") and not ok:
            verdict += " " + it["why"]
    else:
        if _SKIP.search(norm):
            q, verdict = 0, f"Ответ: {it['a']}"
            ok = False
        else:
            q, word = study.grade(it, norm)
            ok = q >= 4
            verdict = ("Верно." if ok else f"Частично. Полный ответ: {it['a']}" if word == "частично" else f"Нет. Ответ: {it['a']}")
        study.review(lid, it["id"], q)
    _QUIZ["right"] += 1 if ok else 0
    _QUIZ["i"] += 1
    if _QUIZ["i"] >= len(_QUIZ["items"]):
        return _finish(verdict + " ")
    return verdict + " " + _say_item()


core.INTERCEPTS.append(_intercept)


# ---------------------------------------------------------------- тесты на экране

@skill("study.solve", title={"ru": "Решить тест на экране: назвать ответы или отметить самому"},
       patterns={"ru": [r"^(?:джарвис )?(?:реши|разбери|прочитай) (?:этот )?тест(?: на экране)?$",
                        r"^(?:джарвис )?(?:подскажи|скажи|покажи) (?:мне )?ответы(?: на тест(?:е)?| на экране)?$",
                        r"^(?:джарвис )?(?P<c>отметь ответы|реши тест сам|отметь ответы сам|пройди тест сам)$"]},
       examples={"ru": ["Реши тест"]}, priority=3)
def solve(ctx: Ctx) -> str:
    click = bool(ctx.match.groupdict().get("c"))
    l = study.active()
    lesson = l["folder"] if l else ""

    def job() -> str:
        qs, rect, title = study.solve_screen(lesson)
        _LAST_TEST.clear()
        _LAST_TEST.update(qs=qs, rect=rect, title=title, at=time.time())
        said = study.describe_solution(qs)
        low = sum(1 for q in qs if q["confidence"] < 0.6)
        if low:
            said += f" В {low} {_n(low, 'ответе', 'ответах', 'ответах')} я не уверен, проверьте их сами."
        if click and qs:
            said += " Чтобы я отметил их на странице, скажите «отметь ответы». Кнопку отправки я не нажимаю."
        return said
    if click and _LAST_TEST and time.time() - _LAST_TEST["at"] < 300:
        return _mark(ctx)
    return _bg(job, "Читаю тест на экране.")


def _mark(ctx: Ctx):
    qs, rect = _LAST_TEST["qs"], _LAST_TEST["rect"]
    n = sum(1 for q in qs if q["answer"] and q["kind"] != "text" and q["confidence"] >= 0.6)
    if not n:
        return "Нет ответов, в которых я уверен настолько, чтобы их отмечать."

    def go() -> str:
        import vision
        title, _img = vision.capture()
        if title != _LAST_TEST["title"] and "весь экран" not in (title, _LAST_TEST["title"]):
            return "Окно с тестом сменилось. Откройте тест и повторите «реши тест»."
        done, skipped = study.click_answers(qs, rect)
        return f"Отметил ответов: {done}." + (f" Пропустил {skipped}: не уверен или не нашёл вариант." if skipped else "") + \
            " Проверьте и отправьте сами."
    return ask_confirm(ctx, f"Отметить {n} {_n(n, 'ответ', 'ответа', 'ответов')} на странице? Кнопку отправки не нажму.", go)


# ---------------------------------------------------------------- автопилот: сам изучает тему

@skill("study.autopilot", title={"ru": "Изучить тему самому: найти видео, выучить, проверить себя, сделать слайды"},
       patterns={"ru": [r"^(?:джарвис )?(?:выучи|изучи|освой|разберись в|разберись с) (?:сам |самостоятельно )?тему (?P<t>.+)$",
                        r"^(?:джарвис )?(?:сам |самостоятельно )(?:выучи|изучи) (?:тему )?(?P<t>.+)$"]},
       examples={"ru": ["Изучи сам тему нейронные сети"]}, priority=2)
def autopilot(ctx: Ctx) -> str:
    if study.AUTO["running"]:
        return f"Я уже изучаю тему «{study.AUTO['topic']}». Скажите «как идёт изучение» или «останови изучение»."
    topic = nominative(ctx.group("t")).strip()
    if len(topic) < 3:
        return "Какую тему изучить?"

    def job():
        try:
            res = study.autopilot(topic, 3, True, say=lambda t: core.speak(t, "ru"))
            core.speak(study.autopilot_report(res), "ru")
        except Exception as e:  # noqa: BLE001
            core.log.exception("autopilot failed")
            core.speak(str(e) or "Не получилось изучить тему.", "ru")
    threading.Thread(target=job, daemon=True, name="study-autopilot").start()
    return (f"Берусь за тему «{topic}». Найду видео, прочитаю их, сам себя проверю и сделаю слайды. "
            "Можете заниматься своими делами, я скажу, когда закончу.")


@skill("study.progress", title={"ru": "Как идёт самостоятельное изучение"},
       patterns={"ru": [r"^(?:джарвис )?(?:как идёт|как идет|что с) (?:изучение|учёба|учеба)(?: темы)?$",
                        r"^(?:джарвис )?(?:что ты (?:сейчас )?делаешь|что ты изучил)$"]},
       examples={"ru": ["Как идёт изучение"]}, priority=2)
def progress(ctx: Ctx) -> str:
    a = study.AUTO
    if a["running"]:
        return f"Тема «{a['topic']}»: сейчас {a['step']}."
    if a["result"]:
        return study.autopilot_report(a["result"])
    return "Сейчас я ничего не изучаю. Скажите «изучи тему …»."


@skill("study.autopilot_stop", title={"ru": "Остановить самостоятельное изучение"},
       patterns={"ru": [r"^(?:джарвис )?(?:останови|прекрати|хватит|отмени) (?:изучение|учёбу|учебу)(?: темы)?$"]},
       examples={"ru": ["Останови изучение"]}, priority=2)
def autopilot_stop(ctx: Ctx) -> str:
    if not study.AUTO["running"]:
        return "Я ничего не изучаю."
    study.AUTO["cancel"].set()
    return "Хорошо, закончу текущий шаг и остановлюсь."


@skill("study.slides", title={"ru": "Сделать и открыть слайды урока"},
       patterns={"ru": [r"^(?:джарвис )?(?:сделай|подготовь|составь) слайды(?: по уроку| по теме)?(?: (?P<n>.+))?$",
                        r"^(?:джарвис )?(?:открой|покажи) слайды(?: урока)?(?: (?P<o>.+))?$"]},
       examples={"ru": ["Сделай слайды по уроку"]}, priority=2)
def slides(ctx: Ctx) -> str:
    if study.AUTO["running"]:                          # «изучи тему … и сделай слайды»: слайды он и так сделает в конце
        return "Слайды сделаю сам, когда закончу изучение."
    g = ctx.match.groupdict()
    l = study.find(g.get("n") or g.get("o")) if (g.get("n") or g.get("o")) else study.active()
    if not l:
        return NEED
    path = study.folder(l["folder"]) / "slides" / "index.html"
    if re.match(r"^(?:джарвис )?(?:открой|покажи)", ctx.norm) and path.exists():
        os.startfile(str(path))      # type: ignore[attr-defined]
        return f"Открываю слайды урока «{l['title']}»."

    def job() -> str:
        p = study.make_slides(l["folder"])
        os.startfile(str(p))             # type: ignore[attr-defined]
        return f"Слайды урока «{l['title']}» готовы и открыты. Листайте стрелками, F — на весь экран."
    return _bg(job, f"Делаю слайды по уроку «{l['title']}».")


# ---------------------------------------------------------------- запись урока с любого сайта (звук + слайды)

import lesson_capture  # noqa: E402

_RECENT = {"at": 0.0, "lesson": ""}          # когда учились в последний раз: «объясни подробнее» без темы — про этот урок


def _touch(l: dict | None) -> None:
    _RECENT.update(at=time.time(), lesson=(l or {}).get("folder", ""))


def _say(text: str) -> None:
    _RECENT["at"] = time.time()
    core.speak(text, "ru")


@skill("study.capture_start", title={"ru": "Записать онлайн-урок с любого сайта: звук компьютера и слайды"},
       patterns={"ru": [r"^(?:джарвис )?(?:запиши|записывай|слушай|послушай|запоминай|законспектируй|конспектируй) "
                        r"(?:этот |мой |онлайн |онлайн-)?(?:видео ?)?урок(?: с экрана| со звуком| из видео| с видео| с сайта)?"
                        r"(?: (?:по|про) (?P<n>.+))?$",
                        r"^(?:джарвис )?(?:начни|включи|запусти) (?:запись|прослушивание) (?:урока|видеоурока|лекции с экрана)"
                        r"(?: (?:по|про) (?P<n2>.+))?$"]},
       examples={"ru": ["Запиши урок", "Слушай урок по японскому"]}, priority=3)
def capture_start(ctx: Ctx) -> str:
    g = ctx.match.groupdict()
    n = (g.get("n") or g.get("n2") or "").strip()
    if lesson_capture.STATE["running"]:
        return lesson_capture.status() + " Чтобы закончить, скажите «стоп, урок закончился»."
    if lesson_capture.STATE["busy"]:
        return "Я ещё разбираю прошлую запись, подождите немного."
    if n:
        name = nominative(n)
        l = study.find(name) or study.create(name[:1].upper() + name[1:])
    else:
        l = study.active() or study.create(f"Урок {time.strftime('%d.%m %H-%M')}")
    study.set_active(l["folder"])
    _touch(l)
    lesson_capture.start(l, say=_say)
    mx = int(core.setting("study", "capture_max_min", 20) or 20)
    return (f"Записываю урок «{l['title']}»: слушаю звук компьютера и смотрю на слайды. Включайте видео. "
            f"Когда закончится, скажите «стоп, урок закончился»; сам остановлюсь после долгой тишины или через {mx} минут.")


@skill("study.capture_stop", title={"ru": "Закончить запись урока и выучить его"},
       patterns={"ru": [r"^(?:джарвис )?(?:(?:стоп|хватит|все|так|ну все) )?урок (?:закончился|кончился|окончен|окончился|завершен|закончен|все)$",
                        r"^(?:джарвис )?(?:стоп|останови|закончи|заверши|хватит|прекрати|выключи) (?:запись урока|записывать урок|слушать урок|запись)$",
                        r"^(?:джарвис )?запись урока (?:стоп|хватит|все|закончи)$"]},
       examples={"ru": ["Стоп, урок закончился", "Останови запись урока"]}, priority=2)
def capture_stop(ctx: Ctx):
    if not lesson_capture.STATE["running"]:
        if re.search(r"запись$", ctx.norm) and "урок" not in ctx.norm:
            return None                    # «останови запись» без урока — это другой записи (голос, экран)
        return "Я сейчас не записываю урок." if not lesson_capture.STATE["busy"] else lesson_capture.status()
    lesson_capture.stop("по команде")
    _touch(study.active())
    return "Понял, урок закончился. Расшифрую речь, прочитаю слайды и составлю конспект, скажу, когда будет готово."


@skill("study.capture_status", title={"ru": "Как идёт запись урока"},
       patterns={"ru": [r"^(?:джарвис )?(?:как идет|что с|как там) (?:запись урока|записью урока|записи урока)$",
                        r"^(?:джарвис )?(?:ты )?(?:еще )?(?:записываешь|слушаешь) урок$"]},
       examples={"ru": ["Как идёт запись урока"]}, priority=3)
def capture_status(ctx: Ctx) -> str:
    return lesson_capture.status()


@skill("study.capture_retry", title={"ru": "Расшифровать запись урока заново (если не было интернета)"},
       patterns={"ru": [r"^(?:джарвис )?(?:перепиши|расшифруй|обработай|разбери)(?: заново| еще раз| снова)? (?:запись урока|урок из записи)(?: заново| еще раз| снова)?$"]},
       examples={"ru": ["Перепиши запись урока"]}, priority=3)
def capture_retry(ctx: Ctx) -> str:
    l = study.active()
    if not l:
        return NEED
    if lesson_capture.STATE["running"] or lesson_capture.STATE["busy"]:
        return lesson_capture.status()
    d = lesson_capture.latest_capture(l["folder"])
    if not d or not (d / "audio.wav").exists():
        return "Нет записи урока, которую надо расшифровать заново: прошлые расшифровались."
    return _bg(lambda: _report_capture(l, lesson_capture.reprocess(l["folder"])), "Расшифровываю запись урока заново.")


def _report_capture(l: dict, res: dict) -> str:
    _touch(l)
    if res.get("learned"):
        _deep_later(l, res["learned"])
    return res["say"]


@skill("study.capture_open", title={"ru": "Открыть расшифровку и слайды записанного урока"},
       patterns={"ru": [r"^(?:джарвис )?(?:открой|покажи) (?:запись|расшифровку|транскрипт|транскрипцию) урока(?: (?P<n>.+))?$"]},
       examples={"ru": ["Открой расшифровку урока"]}, priority=3)
def capture_open(ctx: Ctx) -> str:
    l = _lesson(ctx, ctx.match.groupdict().get("n") or "")
    if not l:
        return NEED
    d = lesson_capture.latest_capture(l["folder"])
    if not d:
        return f"В уроке «{l['title']}» записей ещё нет. Скажите «запиши урок», когда включите видео."
    f = d / "lesson.md" if (d / "lesson.md").exists() else d
    try:
        os.startfile(str(f))      # type: ignore[attr-defined]
    except Exception:  # noqa: BLE001
        return "Не получилось открыть запись урока."
    return f"Открываю расшифровку урока «{l['title']}». Слайды рядом, в папке slides."


# ---------------------------------------------------------------- разбор глубже и объяснения

@skill("study.deep", title={"ru": "Разбор урока глубже (Gemini): форма, нюансы, новые примеры, ошибки"},
       patterns={"ru": [r"^(?:джарвис )?(?:сделай|напиши|составь|подготовь) (?:разбор глубже|глубокий разбор|подробный разбор)(?: урока)?(?: (?P<n>.+))?$",
                        r"^(?:джарвис )?разбери (?:урок|тему|материал) (?:глубже|подробнее|подробно|поглубже)$",
                        r"^(?:джарвис )?(?P<o>открой|покажи) (?:разбор глубже|глубокий разбор|подробный разбор)(?: урока)?$"]},
       examples={"ru": ["Сделай разбор глубже", "Открой разбор глубже"]}, priority=3)
def deep(ctx: Ctx) -> str:
    g = ctx.match.groupdict()
    l = _lesson(ctx, g.get("n") or "")
    if not l:
        return NEED
    p = study.folder(l["folder"]) / "deep.md"
    if g.get("o"):
        if not p.exists():
            return f"Разбора глубже для урока «{l['title']}» ещё нет. Скажите «сделай разбор глубже»."
        try:
            os.startfile(str(p))      # type: ignore[attr-defined]
        except Exception:  # noqa: BLE001
            return "Не получилось открыть разбор."
        return f"Открываю разбор глубже урока «{l['title']}»."
    if not study.get(l["folder"]).get("sources"):
        return f"В уроке «{l['title']}» пока нет материалов. Добавьте видео, файл или запишите урок."
    _touch(l)

    def job() -> str:
        text = study.deep_dive(l["folder"])
        if not text:
            return "Разбор не получился: мозг сейчас недоступен. Попробуйте позже."
        return "Разбор глубже готов, он в папке урока, файл deep.md. Спрашивайте: «объясни подробнее …» или «чем отличается … от …»."
    return _bg(job, f"Делаю подробный разбор урока «{l['title']}».")


_SIMPLE = r"как новичку|как для новичка|как для чайника|как чайнику|попроще|проще|простыми словами|как ребенку|как для ребенка|как начинающему|как для начинающего"


@skill("study.explain", title={"ru": "Объясни подробнее / как новичку (по материалам урока)"},
       patterns={"ru": [r"^(?:джарвис )?(?:объясни|расскажи|разбери)(?: мне)?(?: еще)? (?:подробнее|подробно|глубже|поглубже|детальнее|детально)"
                        r"(?: (?:про|о|об|тему|что такое|что значит))?(?: (?P<t>.+))?$",
                        r"^(?:джарвис )?(?:объясни|расскажи)(?: мне)?(?: еще)? (?P<b>" + _SIMPLE + r")"
                        r"(?: (?:про|о|об|тему|что такое|что значит))?(?: (?P<t2>.+))?$"]},
       examples={"ru": ["Объясни подробнее частицу ва", "Объясни как новичку что такое рекурсия"]}, priority=3)
def explain(ctx: Ctx):
    g = ctx.match.groupdict()
    topic = (g.get("t") or g.get("t2") or "").strip()
    beginner = bool(g.get("b"))
    l = study.active()
    if not topic:
        # «объясни подробнее» без темы — про урок, только если учились только что; иначе это продолжение разговора
        if not l or time.time() - _RECENT["at"] > 1800:
            return None
    _touch(l)
    name = l["folder"] if l else ""

    def job() -> str:
        return study.explain(name, topic, beginner) or "Не получилось объяснить: мозг сейчас недоступен."
    return _bg(job, "")


@skill("study.compare", title={"ru": "Чем отличается X от Y (по материалам урока)"},
       patterns={"ru": [r"^(?:джарвис )?(?:а )?(?:чем|в чем) (?:отличается|отличаются|отличие) (?P<a>.+?) (?:от|и) (?P<b>.+)$",
                        r"^(?:джарвис )?(?:а )?(?:какая|в чем) разница между (?P<a2>.+?) и (?P<b2>.+)$"]},
       examples={"ru": ["Чем отличается ва от га", "В чём разница между списком и кортежем"]}, priority=3)
def compare(ctx: Ctx) -> str:
    g = ctx.match.groupdict()
    a, b = (g.get("a") or g.get("a2") or "").strip(), (g.get("b") or g.get("b2") or "").strip()
    l = study.active()
    _touch(l)
    name = l["folder"] if l else ""

    def job() -> str:
        return study.compare(name, a, b) or "Не получилось сравнить: мозг сейчас недоступен."
    return _bg(job, "")


core._LONG_OK.update({"study.create", "study.add_text", "study.ask", "study.recall", "study.rename", "study.open",
                      "study.delete", "study.add_file", "study.quiz", "study.summary", "study.notes_open", "study.folder",
                      "study.solve", "study.video", "study.autopilot", "study.slides", "study.add_clip", "study.add_screen",
                      "study.capture_start", "study.capture_stop", "study.capture_status", "study.capture_retry",
                      "study.capture_open", "study.deep", "study.explain", "study.compare"})
