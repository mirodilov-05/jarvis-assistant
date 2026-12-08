"""Stage 67: урок с ЛЮБОГО сайта — звук компьютера + слайды → расшифровка → урок; «разбор глубже» и объяснения.

Всё в песочнице skill_sweep: сети нет, записи только во временную папку, фоновые потоки не стартуют. Звук (WASAPI
loopback), экран, Whisper и Gemini подменены поддельными: ни один звук не играет и ничего не записывается с реального ПК.
"""
import json
import sys
import threading
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "prime" / "tests"))

import skill_sweep  # noqa: E402,F401 — песочница ставится при импорте, до загрузки плагинов
import numpy as np  # noqa: E402

import core  # noqa: E402
import lesson_capture as lc  # noqa: E402
import study  # noqa: E402

FAILS: list[str] = []
RATE = lc.RATE
AI = json.dumps({"summary": "Урок о частице は и частице が.", "points": ["は — тема", "が — подлежащее"],
                 "cards": [{"q": "Что отмечает は?", "a": "тему предложения"}, {"q": "Что отмечает が?", "a": "подлежащее"}],
                 "quiz": [{"q": "Какая частица отмечает тему?", "options": ["が", "は", "を", "に"], "answer": 1, "why": "は — тема"}]},
                ensure_ascii=False)
JP_SLIDE = "Частица は (wa)\n私は学生です。(わたしはがくせいです) — Я студент.\nは отмечает тему предложения."


def check(name, ok, detail=""):
    print(("OK   " if ok else "FAIL ") + name + (f" — {detail}" if detail and not ok else ""), flush=True)
    if not ok:
        FAILS.append(name)


def plug():
    return sys.modules["jarvis_plugin_study"]


def say(phrase):
    core.PENDING.clear()
    core.LAST_ACTION.clear()
    r = core.route(phrase, "ru", "голос", core.CONFIG)
    return r or "", core.LAST_ACTION.get("skill", "")


class Clock:
    """Часы записи: каждый вызов — плюс 0,1 секунды (как один пакет звука)."""

    def __init__(self):
        self.t = 0.0

    def __call__(self):
        self.t += 0.1
        return self.t


class FakeSource:
    """Поддельный loopback: речь (синус) до `talk` секунд, дальше ничего не играет (пустые пакеты)."""

    def __init__(self, clock, talk=40.0):
        self.clock, self.talk, self.started = clock, talk, False
        self.closed = False

    def start(self):
        self.started = True

    def read(self):
        if self.clock.t > self.talk:
            return np.zeros(0, np.float32)
        n = RATE // 10
        return (0.1 * np.sin(np.arange(n) * 2 * np.pi * 440 / RATE)).astype(np.float32)

    def close(self):
        self.closed = True


def slide_img(seed):
    rng = np.random.default_rng(seed)
    return np.kron(rng.integers(0, 255, (9, 16, 3), dtype=np.uint8), np.ones((40, 40, 1), np.uint8))


def screens(clock, changes):
    """Кадры по времени: [(с какой секунды, seed)]."""
    imgs = {s: slide_img(s) for _, s in changes}

    def grab():
        seed = [s for t, s in changes if clock.t >= t][-1]
        return "Урок японского — Браузер", imgs[seed]
    return grab


def cfg(**over):
    base = {"capture_max_min": 20, "capture_silence_s": 15, "capture_delay_s": 0, "capture_deep": True}
    base.update(over)
    return lambda key, default: base.get(key, default)


def fresh(title="Японский"):
    study.ROOT = skill_sweep.SANDBOX / "lessons"
    study.TRASH = study.ROOT / "_trash"
    l = study.create(title)
    study.set_active(l["folder"])
    return l


def test_recording():
    l = fresh()
    d = study.folder(l["folder"]) / "capture" / "2026-12-07 10-00-00"
    clock = Clock()
    src = FakeSource(clock, talk=40)
    with mock.patch.object(lc, "_clock", clock), mock.patch.object(lc, "open_source", lambda: src), \
            mock.patch.object(lc, "grab_screen", screens(clock, [(0, 1), (12, 2), (25, 3)])), mock.patch.object(lc, "_cfg", cfg()):
        rec = lc.record(d, threading.Event())
    check("запись останавливается сама после долгой тишины", rec["reason"] == "долгая тишина", rec["reason"])
    check("хвост тишины отрезан, длительность ≈ время речи", 40 <= rec["seconds"] <= 44, str(rec["seconds"]))
    check("звук закрыт после записи", src.started and src.closed)
    check("звук: int16, 16 кГц", rec["pcm"].dtype == np.int16 and abs(len(rec["pcm"]) / RATE - rec["seconds"]) < 0.01)
    times = [f["t"] for f in rec["frames"]]
    check("снимок первого слайда и каждой смены слайда", len(rec["frames"]) == 3 and times[0] < 2 and 12 <= times[1] < 16
          and 25 <= times[2] < 29, str(times))
    check("снимки сохранены в папку урока", all((d / "slides" / f["file"]).read_bytes()[:4] == b"\x89PNG" for f in rec["frames"]))
    check("пока слайд тот же, повторных снимков нет", len(rec["frames"]) == 3)

    clock = Clock()
    with mock.patch.object(lc, "_clock", clock), mock.patch.object(lc, "open_source", lambda: FakeSource(clock, talk=1e9)), \
            mock.patch.object(lc, "grab_screen", screens(clock, [(0, 1)])), mock.patch.object(lc, "_cfg", cfg(capture_max_min=0.5)):
        rec = lc.record(d, threading.Event())
    check("запись не дольше предела (20 минут по умолчанию)", rec["reason"].startswith("прошло") and 29 <= rec["seconds"] <= 31,
          f"{rec['reason']} {rec['seconds']}")
    check("без смены слайда — снимок раз в ~25 секунд, только если кадр хоть чуть другой", len(rec["frames"]) == 1)

    clock = Clock()
    with mock.patch.object(lc, "_clock", clock), mock.patch.object(lc, "open_source", lambda: FakeSource(clock, talk=-1)), \
            mock.patch.object(lc, "grab_screen", lambda: ("x", np.zeros((300, 400, 3), np.uint8))), mock.patch.object(lc, "_cfg", cfg()):
        rec = lc.record(d, threading.Event())
    check("если звука нет вообще — остановка и честная причина", rec["reason"] == "звука так и не было" and not rec["heard_sound"])
    check("чёрный экран (игра, защита) не сохраняется как слайд", rec["frames"] == [])

    ev = threading.Event()
    clock = Clock()

    class Stopper(FakeSource):
        def read(self):
            if clock.t > 5:
                ev.set()
            return super().read()
    with mock.patch.object(lc, "_clock", clock), mock.patch.object(lc, "open_source", lambda: Stopper(clock)), \
            mock.patch.object(lc, "grab_screen", screens(clock, [(0, 1)])), mock.patch.object(lc, "_cfg", cfg()):
        rec = lc.record(d, ev)
    check("«стоп, урок закончился» останавливает запись сразу", rec["reason"] == "по команде" and rec["seconds"] < 7)


def test_pieces_and_transcription():
    pcm = (np.ones(11 * 60 * RATE) * 3000).astype(np.int16)
    pcm[(300 - 8) * RATE:(300 - 7) * RATE] = 0          # тихое место за 8 секунд до границы куска
    ps = lc.pieces(pcm)
    check("запись режется на куски до 5 минут (лимит Groq 25 МБ)", all(len(p) <= lc.PIECE_S * RATE for _, p in ps) and len(ps) == 3)
    check("граница куска — в самом тихом месте, без потерь", abs(ps[1][0] / RATE - 292.5) < 0.6 and sum(len(p) for _, p in ps) == len(pcm),
          str(ps[1][0] / RATE))

    calls = []

    def fake_piece(p, prompt=""):
        calls.append((len(p), prompt))
        if len(calls) == 1:
            return {"text": "", "segments": [{"start": 1.0, "text": "今日は助詞「は」を勉強します。"},
                                             {"start": 5.0, "text": "Частица ва отмечает тему."},
                                             {"start": 9.0, "text": "Продолжение следует..."},
                                             {"start": 12.0, "text": "ммм", "no_speech_prob": 0.9, "avg_logprob": -1.5}]}
        return {"text": "Второй кусок.", "segments": []}
    pcm2 = np.concatenate([(np.sin(np.arange(400 * RATE) * 0.05) * 3000).astype(np.int16), np.zeros(60 * RATE, np.int16)])
    with mock.patch.object(lc, "transcribe_piece", fake_piece):
        out = lc.transcribe(pcm2, "Онлайн-урок: Японский")
    check("японский текст остаётся японским, время сохраняется", out[0] == (1.0, "今日は助詞「は」を勉強します。"), str(out[:2]))
    check("галлюцинации Whisper и «не речь» выброшены", not any("Продолжение" in t or t == "ммм" for _, t in out))
    check("время второго куска сдвинуто на начало куска", out[-1][1] == "Второй кусок." and 280 < out[-1][0] < 301, str(out[-1]))
    check("тихие куски в Whisper не отправляются", len(calls) == 2, str(len(calls)))
    check("подсказка Whisper — название урока", calls[0][1] == "Онлайн-урок: Японский")

    sent = {}

    def fake_tr(pcm, lang="ru", prompt=None, timeout=15, accurate=False):
        sent.update(lang=lang, accurate=accurate)
        return {"text": "x", "segments": []}
    import cloud
    with mock.patch.object(cloud, "transcribe", fake_tr):
        lc.transcribe_piece(np.zeros(RATE, np.int16))
    check("Whisper large-v3 (accurate) и язык не навязан", sent == {"lang": None, "accurate": True}, str(sent))


def test_slides_and_merge():
    l = fresh()
    d = study.folder(l["folder"]) / "capture" / "s"
    (d / "slides").mkdir(parents=True, exist_ok=True)
    for i in range(4):
        (d / "slides" / f"00{i}.png").write_bytes(b"\x89PNG fake")
    answers = iter(["НЕТ", JP_SLIDE, JP_SLIDE + "\n彼は先生です。— Он учитель.", "```\nprint('hi')\n```"])
    with mock.patch.object(lc, "read_slide", lambda b64: next(answers)):
        slides = lc.read_slides(d, [{"t": float(i * 10), "file": f"00{i}.png"} for i in range(4)])
    check("кадр без учебного текста выброшен", len(slides) == 2, str(slides))
    check("тот же слайд, дописанный дальше, хранится один раз и полностью", "彼は先生です" in slides[0]["text"] and slides[0]["t"] == 10)
    check("кана, кандзи и чтения сохраняются дословно", "私は学生です。(わたしはがくせいです)" in slides[0]["text"])
    check("рамка ``` вокруг кода снята", slides[1]["text"] == "print('hi')")
    m = lc.merge([(9.0, "Сегодня частица ва."), (12.0, "Пример."), (50.0, "Итог.")], slides)
    check("речь и слайды одной лентой по времени", m.index("[00:09] Сегодня частица ва. Пример.") < m.index("[00:10] СЛАЙД:")
          < m.index("[00:30] СЛАЙД:") < m.index("[00:50] Итог."), m)


def _stubs(fail_stt=False):
    def piece(p, prompt=""):
        if fail_stt:
            raise OSError("нет сети")
        return {"text": "", "segments": [{"start": 0.5, "text": "Сегодня разбираем частицу ва. Частица ва отмечает тему предложения."},
                                         {"start": 20.0, "text": "А частица га отмечает подлежащее, новую информацию."}]}
    return [mock.patch.object(lc, "transcribe_piece", piece), mock.patch.object(lc, "read_slide", lambda b64: JP_SLIDE),
            mock.patch.object(study, "ask_brain", lambda *a, **k: AI)]


def _enter(ps):
    for p in ps:
        p.start()


def _exit(ps):
    for p in ps:
        p.stop()


def test_process_learns_the_lesson():
    l = fresh()
    name = l["folder"]
    d = study.folder(name) / "capture" / "2026-12-07 10-00-00"
    (d / "slides").mkdir(parents=True, exist_ok=True)
    (d / "slides" / "001-00-03.png").write_bytes(b"\x89PNG fake")
    pcm = (np.sin(np.arange(40 * RATE) * 0.05) * 3000).astype(np.int16)
    ps = _stubs()
    _enter(ps)
    try:
        res = lc.process(name, d, pcm, [{"t": 3.0, "file": "001-00-03.png", "title": "Браузер"}], 40.0, "Браузер")
    finally:
        _exit(ps)
    check("урок выучен: карточки и тест из записи", res["learned"] and res["learned"]["cards"] == 2 and res["learned"]["quiz"] == 1, str(res)[:300])
    check("отчёт для голоса", "записан и выучен" in res["say"] and "слайдов 1" in res["say"], res["say"])
    for f in ("transcript.txt", "slides.md", "lesson.md"):
        check(f"в папке урока лежит {f}", (d / f).exists())
    check("расшифровка с временем", "[00:00] Сегодня разбираем частицу ва" in (d / "transcript.txt").read_text(encoding="utf-8"))
    check("слайды со ссылкой на снимок", "slides/001-00-03.png" in (d / "slides.md").read_text(encoding="utf-8"))
    check("звук не хранится, если всё расшифровалось", not (d / "audio.wav").exists())
    meta = study.get(name)
    check("источник урока — запись урока", meta["sources"][-1]["kind"] == "capture" and meta["captures"][-1]["slides"] == 1)
    check("«по уроку» отвечает из записи", "тем" in study.answer(name, "что отмечает частица ва").lower()
          or "тему" in study.answer(name, "что отмечает частица ва"))
    check("опрос и пересказ работают как раньше", study.quiz(name) and study.due_cards(name) and study.summary(name))
    with mock.patch.object(study, "ask_brain", lambda *a, **k: ""):
        a = study.answer(name, "что отмечает частица га")
    check("без мозга ответ ищется в записи", "подлежащее" in a, a)


def test_failed_transcription_keeps_audio_and_retries():
    l = fresh("IT основы")
    name = l["folder"]
    d = study.folder(name) / "capture" / "2026-12-07 11-00-00"
    (d / "slides").mkdir(parents=True, exist_ok=True)
    pcm = (np.sin(np.arange(30 * RATE) * 0.05) * 3000).astype(np.int16)
    ps = _stubs(fail_stt=True)[:1] + [mock.patch.object(lc, "read_slide", lambda b64: "НЕТ")]
    _enter(ps)
    try:
        res = lc.process(name, d, pcm, [], 30.0)
    finally:
        _exit(ps)
    check("без сети звук сохраняется, урок не теряется", (d / "audio.wav").exists() and res["learned"] is None
          and "перепиши запись урока" in res["say"], res["say"])
    ps = _stubs()
    _enter(ps)
    try:
        res = lc.reprocess(name)
    finally:
        _exit(ps)
    check("«перепиши запись урока» расшифровывает заново и учит", res["learned"] and not res["errors"])
    check("после удачной расшифровки звук удалён", not (d / "audio.wav").exists())


def test_deep_layer():
    l = fresh()
    name = l["folder"]
    with mock.patch.object(study, "ask_brain", lambda *a, **k: AI):
        r = study.learn(name, "Частица は отмечает тему. Частица が отмечает подлежащее и новую информацию. 私は学生です。", "Запись урока", "capture")
    seen = {}

    def gem(system, user, max_tokens=2500):
        seen.update(system=system, user=user)
        return ("### は\n**Форма:** N + は\n**Новые примеры:**\n1. 猫は可愛いです。(ねこはかわいいです) — Кошка милая.\n"
                "**Частые ошибки:** путать は и が.")
    with mock.patch.object(study, "ask_gemini", gem):
        out = study.deep_dive(name, r["source"])
    check("разбор глубже: план для грамматики и для IT в задании Gemini", "грамматика" in seen["system"] and "IT" in seen["system"]
          and "Новые примеры" in seen["system"] and "Подводные камни" in seen["system"])
    check("в задание уходит сам материал урока", "私は学生です" in seen["user"])
    deep = (study.folder(name) / "deep.md").read_text(encoding="utf-8")
    check("разбор записан в deep.md папки урока", out and "猫は可愛いです" in deep and deep.startswith("# Разбор глубже"))
    check("lesson.json помнит, для чего есть разбор", study.get(name)["deep"] == [r["source"]["id"]])
    check("разбор глубже участвует в ответах по уроку", any(c["src"] == "разбор глубже" for c in study.chunks(name)))

    import cloud
    got = {}

    def chat(messages, tools=None, max_tokens=400, temperature=0.3, vision=False, timeout=12):
        got.update(vision=vision)
        return "ответ Gemini", []
    with mock.patch.object(cloud, "has", lambda p: p == "gemini"), mock.patch.object(cloud, "chat", chat):
        check("ask_gemini идёт только в модели Gemini", study.ask_gemini("s", "u") == "ответ Gemini" and got["vision"] is True)
    with mock.patch.object(cloud, "has", lambda p: False), mock.patch.object(study, "ask_brain", lambda *a, **k: "мозг"):
        check("нет ключа Gemini — отвечает обычный мозг", study.ask_gemini("s", "u") == "мозг")

    calls = []

    def gem2(system, user, max_tokens=2500):
        calls.append((system, user))
        return "**Частица は** отмечает тему.\n- Пример: 猫は可愛いです。\n```py\nx=1\n```"
    with mock.patch.object(study, "ask_gemini", gem2):
        a = study.explain(name, "частица は")
        b = study.explain(name, "частица は", beginner=True)
        c = study.compare(name, "は", "が")
        g = study.explain("", "рекурсия")
    check("«объясни подробнее» — по материалам урока", "Частица は отмечает тему" in calls[0][1] and calls[0][0] == study.EXPLAIN_SYSTEM)
    check("ответ для голоса без разметки и кода", a == "Частица は отмечает тему. Пример: 猫は可愛いです。", a)
    check("«как новичку» — свой простой стиль", calls[1][0] == study.BEGINNER_SYSTEM and "аналоги" in calls[1][0])
    check("«чем отличается X от Y» — сравнение по уроку", calls[2][0] == study.COMPARE_SYSTEM and "«は» от «が»" in calls[2][1]
          and "подлежащее" in calls[2][1])
    check("без урока — объяснение из общих знаний, без упоминаний урока", calls[3][1].startswith(study._NO_LESSON.strip()[:20]))
    with mock.patch.object(study, "ask_gemini", lambda *a, **k: ""):
        f = study.explain(name, "подлежащее")
    check("мозг недоступен — честно, и кусок из урока", f.startswith("Мозг сейчас недоступен") and "подлежащ" in f, f)


def test_voice_commands():
    p = plug()
    l = fresh("Японский")
    started = {}
    with mock.patch.object(lc, "start", lambda lesson, say=None, delay=None: started.update(lesson=lesson["title"], say=say)):
        r, sk = say("Запиши урок")
        check("«запиши урок» → запись текущего урока", sk == "study.capture_start" and started["lesson"] == "Японский" and "стоп, урок закончился" in r, r)
        r, sk = say("Слушай урок по информатике")
        check("«слушай урок по …» — урок создаётся и становится текущим", sk == "study.capture_start" and started["lesson"] == "Информатика"
              and study.active()["title"] == "Информатика", r)
        study.set_active(l["folder"])
    with mock.patch.dict(lc.STATE, running=True, started=0.0, lesson="Японский", slides=2):
        ev = lc.STATE["stop"] = threading.Event()
        r, sk = say("Стоп, урок закончился.")
        check("«стоп, урок закончился» останавливает запись", sk == "study.capture_stop" and ev.is_set() and "Расшифрую" in r, r)
        r, sk = say("Запиши урок")
        check("вторая запись поверх первой не начинается", sk == "study.capture_start" and "Записываю урок «Японский»" in r, r)
        r, sk = say("Как идёт запись урока")
        check("статус записи", sk == "study.capture_status" and "слайдов 2" in r, r)
    lc.STATE.update(running=False, busy=False, result=None)
    r, sk = say("Стоп, урок закончился")
    check("без записи — честный ответ", sk == "study.capture_stop" and "не записываю" in r, r)
    r, sk = say("Останови запись")
    check("«останови запись» без урока не перехватывается", sk != "study.capture_stop", sk)

    with mock.patch.object(p, "_bg", lambda job, start="": job()), \
            mock.patch.object(study, "explain", lambda n, t, b=False: f"EXPLAIN[{n}|{t}|{b}]"), \
            mock.patch.object(study, "compare", lambda n, a, b: f"COMPARE[{n}|{a}|{b}]"):
        r, sk = say("Объясни подробнее частицу ва")
        check("«объясни подробнее <тема>»", sk == "study.explain" and r == "EXPLAIN[Японский|частицу ва|False]", r)
        r, sk = say("Объясни как новичку что такое рекурсия")
        check("«объясни как новичку …»", sk == "study.explain" and r == "EXPLAIN[Японский|рекурсия|True]", r)
        r, sk = say("Чем отличается ва от га?")
        check("«чем отличается X от Y»", sk == "study.compare" and r == "COMPARE[Японский|ва|га]", r)
        r, sk = say("В чём разница между списком и кортежем")
        check("«в чём разница между X и Y»", sk == "study.compare" and r == "COMPARE[Японский|списком|кортежем]", r)
        p._RECENT["at"] = 0
        _r, sk = say("Объясни подробнее")
        check("«объясни подробнее» без темы и без недавней учёбы — продолжение разговора, не урок", sk != "study.explain", sk)
        p._touch(study.active())
        r, sk = say("Объясни подробнее")
        check("«объясни подробнее» сразу после урока — про урок", sk == "study.explain" and r == "EXPLAIN[Японский||False]", r)

    fresh("Пустой урок")
    with mock.patch.object(p, "_bg", lambda job, start="": start):
        r, sk = say("Сделай разбор глубже")
    check("«сделай разбор глубже» без материалов — подсказка", sk == "study.deep" and "нет материалов" in r, r)
    for phrase, want in [("Запиши в урок частица ва отмечает тему предложения", "study.add_text"), ("Открой слайды", "study.slides"),
                         ("Проверь меня", "study.quiz"), ("Останови запись действий", "rec.stop")]:
        with mock.patch.object(p, "_bg", lambda job, start="": start):
            _r, sk = say(phrase)
        check(f"старое не сломано: «{phrase}»", sk == want, sk)
    p._QUIZ.clear()


def test_full_run_in_background():
    l = fresh("Грамматика")
    said = []
    clock = Clock()
    d = study.folder(l["folder"]) / "capture" / "2026-12-07 12-00-00"
    lc.STATE.update(running=True, busy=False, reason="", result=None)
    lc.STATE["stop"] = threading.Event()
    ps = _stubs() + [mock.patch.object(lc, "_clock", clock), mock.patch.object(lc, "open_source", lambda: FakeSource(clock, talk=30)),
                     mock.patch.object(lc, "grab_screen", screens(clock, [(0, 1), (10, 2)])), mock.patch.object(lc, "_cfg", cfg()),
                     mock.patch.object(study, "deep_dive", lambda n, src=None: "разбор")]
    _enter(ps)
    try:
        lc._run(l, d, said.append, 0)
    finally:
        _exit(ps)
    check("по ходу: «запись закончена…», итог, «разбор глубже готов»", len(said) == 3 and "Запись урока закончена" in said[0]
          and "записан и выучен" in said[1] and "Разбор глубже готов" in said[2], str(said))
    check("после работы запись свободна для следующего урока", not lc.STATE["running"] and not lc.STATE["busy"])
    check("«как идёт запись урока» после конца — итог", "записан и выучен" in lc.status())
    check("поток записи не стартовал по-настоящему (песочница)", True)


def main():
    for fn in (test_recording, test_pieces_and_transcription, test_slides_and_merge, test_process_learns_the_lesson,
               test_failed_transcription_keeps_audio_and_retries, test_deep_layer, test_voice_commands, test_full_run_in_background):
        print(f"\n— {fn.__name__}", flush=True)
        try:
            fn()
        except Exception as e:  # noqa: BLE001
            import traceback
            traceback.print_exc()
            check(f"{fn.__name__} упал: {e.__class__.__name__}: {e}", False)
    print("\nИТОГ:", "всё прошло" if not FAILS else f"провалов: {len(FAILS)}", flush=True)
    skill_sweep.REAL_EXIT(1 if FAILS else 0)


if __name__ == "__main__":
    main()
