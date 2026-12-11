"""Stage 81 (Jarvis 2.0, этап 1): единый слой понимания — understanding.understand / rank_candidates.

Тип реплики, намерение, сущности, ожидаемый результат, неопределённость, признак ошибки слуха (отдельно от «не понял»),
правило уточнения (один вопрос, только при высокой неопределённости и риске ≥ R1), кандидаты навыков, ИИ по желанию
(подделка cloud.chat: чужие имена из примеров не принимаются). Слой ничего не выполняет. Сеть подменена.
"""
import sys
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "prime" / "tests"))

import skill_sweep  # noqa: E402,F401 — песочница ставится при импорте
import cloud  # noqa: E402
import core  # noqa: E402
import understanding as un  # noqa: E402

FAILS: list[str] = []
RAN: list[str] = []
RECENT = "Последние команды (старые сверху):\n- «открой телеграм» → «Открываю Telegram.» (apps.open)"


def check(name, ok, detail=""):
    print(("OK   " if ok else "FAIL ") + name + (f" — {detail}" if detail and not ok else ""), flush=True)
    if not ok:
        FAILS.append(name)


@core.skill("test81.boom", patterns={"ru": [r"^тест81 взорви (?P<what>\w+)$"]}, priority=1)
def _boom(ctx):
    RAN.append(ctx.group("what"))
    return "Взорвал."


def u(text, **ctx):
    ctx.setdefault("source", "голос")
    return un.understand(text, "ru", ctx)


def kinds():
    cases = [
        ("открой телеграм", "command", "apps.open"),
        ("выключи компьютер", "command", "system.shutdown"),
        ("напомни через 10 минут выпить воды", "command", "reminders.in"),
        ("сколько времени", "question", "basics.time"),
        ("почему небо синее?", "question", "chat"),
        ("привет как дела", "chat", "chat"),
        ("а теперь громче", "followup", "system.volume_up"),
        ("стоп", "cancel", "cancel"),
        ("отмена", "cancel", "cancel"),
        ("останови все задачи", "cancel", "system.stop_all"),
        ("Продолжение следует...", "noise", ""),
        ("ммм", "noise", ""),
        ("стул", "noise", ""),
    ]
    for text, kind, intent in cases:
        r = u(text, recent=RECENT) if text.startswith("а ") else u(text)
        check(f"«{text}»: {kind}/{intent or '—'}", r.kind == kind and r.intent == intent, un.explain(r))
    r = u("да", pending=True)
    check("«да» при открытом вопросе — продолжение (ответ)", r.kind == "followup" and r.intent == "answer" and not r.clarify,
          un.explain(r))
    check("«да» без вопроса — разговор", u("да").kind == "chat")
    check("текстовый канал: одно слово — не шум", u("стул", source="текст").kind != "noise")


def entities():
    r = u("открой телеграм")
    p = r.entity("program")
    check("программа: телеграм → telegram (словарь apps)", p and p.value == "telegram" and p.known, r.entities)
    check("программа в падеже: «в ворде»", (u("напиши в ворде привет").entity("program") or un.Entity("", "", "")).value
          in ("word", "winword.exe"), u("напиши в ворде привет").entities)
    r = u("напомни через 10 минут выпить воды")
    check("время: через 10 минут = +600s", r.entity("time") and r.entity("time").value == "+600s", r.entities)
    check("время: через полчаса", u("напомни через полчаса позвонить").entity("time").value == "+1800s")
    r = u("разбуди меня в 7 вечера")
    check("время: в 7 вечера = 19:00", any(e.kind == "time" and e.value == "19:00" for e in r.entities), r.entities)
    check("время: завтра", any(e.value == "завтра" for e in u("напомни завтра купить хлеб").entities))
    r = u("поставь таймер на двадцать пять минут")
    check("число словами: двадцать пять = 25", any(e.kind == "number" and e.value == "25" for e in r.entities), r.entities)
    check("число цифрами", any(e.kind == "number" and e.value == "30" for e in u("сделай громкость 30").entities))
    r = u("открой документ отчёт.docx")
    check("файл: отчёт.docx", r.entity("file") and r.entity("file").value == "отчёт.docx", r.entities)
    r = u("напиши Руслану что опоздаю")
    check("человек: имя с большой буквы", r.entity("person") and r.entity("person").value == "Руслану", r.entities)
    check("человек: родство (маме → мама)", u("позвони маме").entity("person").value == "мама")
    check("параметры = сущности", r.params.get("person") == "Руслану", r.params)


def expected_and_risk():
    r = u("открой телеграм")
    check("ожидаемый результат: программа открыта", "telegram" in r.expected and "открыта" in r.expected, r.expected)
    check("справочное: ответ и есть результат", "ответ" in u("сколько времени").expected, u("сколько времени").expected)
    check("риск: время — R0", u("сколько времени").risk == "R0")
    check("риск: выключить ПК — R2", u("выключи компьютер").risk == "R2")
    check("риск: написать человеку — R3", u("напиши Руслану что опоздаю").risk == "R3")
    check("риск по глаголу: «удали это» без навыка — R2", u("удали это").risk == "R2", un.explain(u("удали это")))


def asr_vs_meaning():
    r = u("атпой телеграм")
    check("слух поправлен fix_hearing → признак ASR, понял верно", r.asr_suspect and r.intent == "apps.open"
          and r.text == "открой телеграм", un.explain(r))
    r = u("открой телеграмп")
    check("слово вне словаря, похоже на известное → ASR + подсказка", r.asr_suspect and r.entity("program").suggest == "телеграм",
          un.explain(r))
    r = u("открой квазимодо")
    check("незнакомое слово без похожего — не ASR, а «нет в словаре»", not r.asr_suspect
          and any("нет в словаре" in x for x in r.reasons), un.explain(r))
    r = u("открой ворд", asr_conf=0.3)
    check("низкая уверенность Whisper → ASR и выше неопределённость", r.asr_suspect and r.uncertainty >= 0.5, un.explain(r))
    r = u("открой ворд", avg_logprob=-0.05)
    check("высокая уверенность Whisper → не ASR", not r.asr_suspect and r.uncertainty < 0.3, un.explain(r))
    check("no_speech_prob высокий → шум", u("ну да", no_speech_prob=0.95).kind == "noise")
    r = u("атпой телеграм", source="текст")
    check("текстовый канал: fix_hearing не применяется", not r.asr_suspect)


def clarify_rule():
    r = u("открой телеграм")
    check("ясная команда — без вопроса", not r.clarify and r.uncertainty < 0.3, un.explain(r))
    r = u("открой его")
    check("«открой его» без контекста → один вопрос", r.clarify == "Что именно открыть?" and r.uncertainty >= 0.5,
          un.explain(r))
    r = u("закрой его", recent=RECENT)
    check("«закрой его» после «открой телеграм» → понял из контекста", not r.clarify
          and r.params.get("refers_to") in ("telegram", "telegram.exe"), un.explain(r))
    r = u("закрой это", window="Telegram (3)")
    check("«закрой это» при активном окне Telegram → из окна", r.params.get("refers_to") in ("telegram", "telegram.exe")
          and not r.clarify, un.explain(r))
    r = u("удали это")
    check("«удали это» (изменит данные) → вопрос", r.clarify == "Что именно удалить?", un.explain(r))
    r = u("открой телеграмп")
    check("похоже на телеграм → «Открыть телеграм?»", r.clarify == "Открыть телеграм?", un.explain(r))
    r = u("открой")
    check("голый глагол → «Что именно открыть?»", r.clarify == "Что именно открыть?", un.explain(r))
    r = u("сколько времени", asr_conf=0.2)
    check("справочное (R0) не уточняем даже при плохом слухе", not r.clarify and r.uncertainty >= 0.5, un.explain(r))
    r = u("позвони маме")
    check("нет навыка, но объект ясен — без вопроса (решит агент)", not r.clarify and r.intent == "", un.explain(r))
    r = u("почему небо синее?")
    check("вопрос — без уточнения", not r.clarify)
    check("ровно один вопрос (одно «?»)", u("удали это").clarify.count("?") == 1)


def candidates():
    c = un.rank_candidates("открой телеграм", context={"recent": RECENT})
    check("кандидаты: первый — apps.open", c and c[0].name == "apps.open", [(x.name, x.score) for x in c])
    check("кандидаты: причины (шаблон, слова, недавно)", c and {"шаблон", "берёт фразу", "недавно"} <= set(c[0].reasons),
          c and c[0].reasons)
    check("кандидаты: отсортированы по баллу", all(a.score >= b.score for a, b in zip(c, c[1:])))
    c2 = un.rank_candidates("поставь таймер на пять минут")
    check("таймер: навык таймера первым", c2 and "timer" in c2[0].name, [(x.name, x.score) for x in c2])
    c3 = un.rank_candidates("напиши привет", context={"window": "Telegram"})
    c4 = {x.name: x.score for x in un.rank_candidates("напиши привет")}
    won = [x for x in c3 if "окно" in x.reasons]
    check("активное окно Telegram поднимает навыки телеграма", won and all(x.score > c4.get(x.name, 0) for x in won),
          [(x.name, x.score, x.reasons) for x in c3])
    check("кандидаты есть у понимания", bool(u("открой телеграм").candidates))


def ai_optional():
    calls = []

    def fake_chat(messages, **kw):
        calls.append(messages[-1]["content"])
        return '{"kind": "command", "command": "открой телеграм", "confidence": 0.9}', []

    with mock.patch.object(cloud, "chat", side_effect=fake_chat):
        r = un.understand("открой его", "ru", {"source": "голос"})
        check("ИИ выключен по умолчанию — не зовётся", not calls and r.source == "rules")
        r = un.understand("открой его", "ru", {"source": "голос"}, use_ai=True)
        check("ИИ по желанию: один вызов, команда принята", len(calls) == 1 and r.source == "ai"
              and r.params.get("ai_command") == "открой телеграм" and r.uncertainty < 0.5, un.explain(r))
        calls.clear()
        un.understand("открой телеграм", "ru", {"source": "голос"}, use_ai=True)
        check("уверенная фраза — ИИ не зовётся", not calls)

    import interpreter
    names = sorted(interpreter._example_names())
    if names:
        borrowed = names[0]

        def fake_borrow(messages, **kw):
            return '{"kind": "command", "command": "напиши ' + borrowed.capitalize() + ' привет", "confidence": 0.95}', []

        with mock.patch.object(cloud, "chat", side_effect=fake_borrow):
            r = un.understand("удали это", "ru", {"source": "голос"}, use_ai=True)
        check(f"ИИ подставил имя из примеров («{borrowed}») — не принято", r.source == "rules"
              and any("не принято" in x for x in r.reasons), un.explain(r) + str(r.reasons))
    else:
        check("в примерах навыков есть имена для проверки", False, "пусто")

    with mock.patch.object(cloud, "chat", side_effect=cloud.CloudError("нет сети") if hasattr(cloud, "CloudError")
                           else RuntimeError("нет сети")):
        r = un.understand("удали это", "ru", {"source": "голос"}, use_ai=True)
    check("ИИ недоступен — остаёмся на правилах", r.source == "rules" and r.clarify == "Что именно удалить?")


def safety():
    RAN.clear()
    r = u("тест81 взорви склад")
    check("понимание не выполняет навык", not RAN and r.intent == "test81.boom", RAN)
    check("параметры из шаблона навыка", r.params.get("what") == "склад", r.params)
    ctx = un.gather_context()
    check("gather_context безопасен и возвращает словарь", isinstance(ctx, dict))
    with mock.patch.dict(sys.modules, {"interpreter": None}):
        check("без interpreter контекст пуст, но не падает", isinstance(un.gather_context(), dict))
    for t in ("", "   ", "?!", "123", "джарвис"):
        try:
            r = u(t)
            check(f"не падает на «{t}»", r.kind in un.KINDS)
        except Exception as e:  # noqa: BLE001
            check(f"не падает на «{t}»", False, repr(e))
    d = u("открой телеграм").to_dict()
    check("to_dict сериализуется", isinstance(d, dict) and d["kind"] == "command" and isinstance(d["entities"], list))


kinds()
entities()
expected_and_risk()
asr_vs_meaning()
clarify_rule()
candidates()
ai_optional()
safety()

if FAILS:
    print(f"stage 81: {len(FAILS)} FAIL")
else:
    print("stage 81: OK")
sys.exit(1 if FAILS else 0)
