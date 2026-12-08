"""Stage 65: «Открой в телеграме чат X» — открывается именно этот чат, по имени, сказанному как угодно.

Из истории: «Открой в телеграме чат Оно Жоним.», «Открой чат, Telegram, он нашел ним.» — Джарвис только запускал
Telegram Desktop. Причины: фраза с «Telegram» посередине не узнавалась, имя в падеже («с мамой», «Ахмада») не совпадало
с подписью контакта («Мама ❤️», «Ахмад»), а «открой чат GPT» уходило в Telegram. Всё в песочнице skill_sweep:
аккаунт, окна, клавиатура и ссылки tg:// подменены.
"""
import sys
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "prime" / "tests"))

import skill_sweep  # noqa: E402,F401 — песочница ставится при импорте, до загрузки плагинов
import core  # noqa: E402
from cognition import action_verifier as av  # noqa: E402

FAILS: list[str] = []


def check(name, ok, detail=""):
    print(("OK   " if ok else "FAIL ") + name + (f" — {detail}" if detail and not ok else ""), flush=True)
    if not ok:
        FAILS.append(name)


def say(phrase):
    core.PENDING.clear()
    core.LAST_ACTION.clear()
    r = core.route(phrase, "ru", "голос", core.CONFIG)
    return r or "", core.LAST_ACTION.get("skill", "")


def mod(name):
    return sys.modules[f"jarvis_plugin_{name}"]


async def _ret(x):
    return x


def _drive(coro):
    """Без цикла событий (песочница не даёт ему сокет): корутина без настоящего ожидания доходит до конца за один шаг."""
    try:
        coro.send(None)
    except StopIteration as stop:
        return stop.value
    raise RuntimeError("корутина чего-то ждёт")


def main():
    d = mod("tg_dictate")
    asked = []
    with mock.patch.object(d, "open_chat_in", lambda app, who: asked.append((app, who)) or ""), \
            mock.patch.object(d, "LAST", {"outcome": None}):
        for phrase, want in [("Открой в телеграме чат Оно Жоним.", ("telegram", "Оно Жоним")),
                             ("Открой чат, Telegram, он нашел ним.", ("telegram", "Он Нашел Ним")),
                             ("Открой чат с мамой в телеграме", ("telegram", "Мам")),
                             ("Перейди в чат Работа", ("telegram", "Работ")),
                             ("Открой маму в телеграме", ("telegram", "Мам")),
                             ("Открой в телеграм Ахмада", ("telegram", "Ахмад")),
                             ("Открой переписку с Анваром", ("telegram", "Анвар")),
                             ("Открой чат с Зариной в ватсапе", ("whatsapp", "Зарин")),
                             ("Открой чат, Telegram, jarvis.", ("telegram", "Jarvis"))]:   # живая проверка 07.12: открылся чат «Telegram»
            asked.clear()
            r, sk = say(phrase)
            check(f"«{phrase}» → {want}", sk == "tg.dictate" and asked == [want], f"{sk} {asked} {r}")
        for phrase in ["Открой чат GPT", "Открой телеграм", "Открой чаты", "Открой в телеграме настройки"]:
            asked.clear()
            with mock.patch("os.startfile", lambda *a, **k: None):
                r, sk = say(phrase)
            check(f"«{phrase}» — не чат с человеком", sk != "tg.dictate" and not asked, f"{sk} {asked} {r}")
    with mock.patch.object(mod("multitask"), "open_many", lambda ctx: "рядом"):
        r, sk = say("Открой Яндекс и Телеграм пополам в экране. Ну-то...")
        check("«…пополам в экране. Ну-то…» — разложить рядом, хвост не мешает", sk == "multi.open", f"{sk} {r}")

    n = mod("tg_names")
    names = ["Мама ❤️", "Ахмад Каримов", "Anvar", "Работа чат", "Онажоним", "Избранное", "Shahzod aka"]
    for who, want in [("мамой", "Мама ❤️"), ("мам", "Мама ❤️"), ("ахмада", "Ахмад Каримов"), ("анваром", "Anvar"),
                      ("работ", "Работа чат"), ("телеграм джарвис", None), ("оно жоним", "Онажоним"), ("шахзода", "Shahzod aka"), ("петя", None)]:
        i = n.best_match(who, names)
        got = names[i] if i >= 0 else None
        check(f"имя «{who}» → {want}", got == want, str(got))

    # проверка открытого чата: падеж и эмодзи — тот же человек, «Ахмадали» — другой
    for want, seen, ok in [("Мам", "Мама ❤️", True), ("Ахмада", "Ахмад Каримов", True), ("Оно Жоним", "Онажоним", True),
                           ("Ахмад", "Ахмадали", False), ("Ахмад", "Ахмад Каримов", True), ("Алёна", "Алена", True),
                           ("Мама", "Марат", False)]:
        check(f"same_person({want!r}, {seen!r}) = {ok}", av.same_person(want, seen) is ok)

    # аккаунт подключён: ссылка tg://resolve и настоящее имя для проверки
    tg = mod("telegram")
    ents = [SimpleNamespace(name="Мама ❤️", entity=SimpleNamespace(username=None, phone="998901112233", is_self=False)),
            SimpleNamespace(name="Работа чат", entity=SimpleNamespace(username=None, phone=None, is_self=False)),
            SimpleNamespace(name="Ahmad", entity=SimpleNamespace(username="ahmad_k", phone=None, is_self=False))]
    client = SimpleNamespace(get_dialogs=lambda limit=300: _ret(ents))
    with mock.patch.object(tg, "connected", lambda: True), mock.patch.object(tg, "run", lambda fn, timeout=60: _drive(fn(client))):
        check("«Мам» → ссылка по телефону и имя «Мама ❤️»", d._deep_link("Мам") == ("tg://resolve?phone=998901112233", "Мама ❤️"),
              str(d._deep_link("Мам")))
        check("«Ахмад» → @username", d._deep_link("Ахмад") == ("tg://resolve?domain=ahmad_k", "Ahmad"), str(d._deep_link("Ахмад")))
        check("группа без ссылки → только точное имя для поиска", d._deep_link("Работ") == ("", "Работа чат"),
              str(d._deep_link("Работ")))
        check("нет такого — пусто, ищем в приложении", d._deep_link("Петя") == ("", ""), str(d._deep_link("Петя")))
        got = _drive(tg.find_dialog(client, "мамой"))
        check("«напиши маме» / «что пишет мама» ищут чат так же", got is not None and got.name == "Мама ❤️", str(got))

    # живая история 07.12 04:54: «Открой чат.» открыло веб-Telegram в браузере
    asked.clear()
    with mock.patch.object(d, "_wait_window", lambda app, start, secs=12.0: 77), \
            mock.patch.object(d, "wp", lambda: SimpleNamespace(focus=lambda h: True)), \
            mock.patch.object(d, "open_chat_in", lambda app, who: asked.append((app, who)) or ""), \
            mock.patch.object(d, "LAST", {"outcome": None}), mock.patch("os.startfile", lambda *a, **k: asked.append(a)):
        r, sk = say("Открой чат.")
        check("«Открой чат.» — Telegram Desktop и вопрос «с кем?», не браузер", sk == "tg.open_app" and "С кем" in r and not asked,
              f"{sk} {asked} {r}")
        r, sk = say("С Оножонимом.")
        check("ответ «С Оножонимом» открывает этот чат", asked == [("telegram", "Оножоним")] and "открыт" in r, f"{asked} {r}")
        asked.clear()
        say("Открой чат.")
        r, sk = say("Открой ютуб")
        check("после «с кем?» новая команда — это команда, не имя", ("telegram", "Открой Ютуб") not in asked, f"{asked} {sk}")

    # живая история 07.12 05:24: после открытия чата WhatsApp команды печатались в чат, Джарвис молчал
    typed = []
    with mock.patch.object(d, "_ready", lambda: True), mock.patch.object(d, "type_phrase", lambda t: typed.append(t)), \
            mock.patch("os.startfile", lambda *a, **k: None):
        d.DICT.update(on=True, who="У Ножани", last=__import__("time").time())
        say("Привет, как дела")
        check("в диктовке обычный текст печатается", typed == ["Привет, как дела"], str(typed))
        for phrase in ["Закрой каункулятор.", "Я сказал, закрой калькулятор.", "Джарвис, открой чат онадинам, WhatsApp."]:
            d.DICT.update(on=True, last=__import__("time").time())
            typed.clear()
            say(phrase)
            check(f"в диктовке «{phrase}» — команда Джарвису, не текст в чат", typed == [] and not d.DICT["on"], f"{typed} {d.DICT['on']}")
        # живая проверка 07.12 05:29: «Отправь чек. Ассаламу алейкум. Как вы?» целиком напечаталось и не ушло
        keys = []
        with mock.patch.object(d, "_keys", lambda k: keys.append(k)):
            d.DICT.update(on=True, last=__import__("time").time(), typed=0)
            typed.clear()
            r, _ = say("Отправь чек. Ассаламу алейкум. Как вы?")
            check("«Отправь …текст» — печатает текст без «отправь» и отправляет", typed == ["Ассаламу алейкум. Как вы?"]
                  and keys == ["enter"] and "Отправил" in r, f"{typed} {keys} {r}")
            typed.clear()
            keys.clear()
            r, _ = say("Отправь")
            check("просто «Отправь» — отправляет напечатанное", typed == [] and keys == ["enter"], f"{typed} {keys}")
        d.DICT.update(on=False)

    # Gemini — главный мозг по «Отвечай через Gemini»
    import cloud
    from cognition import llm_gateway
    saved = {}
    with mock.patch.object(cloud, "has", lambda p: p in ("groq", "gemini")), \
            mock.patch.object(core, "save_setting", lambda sec, k, v: saved.update({(sec, k): v})):
        r, sk = say("Отвечай через Gemini")
        check("«Отвечай через Gemini» сохраняет выбор", saved.get(("cloud", "prefer")) == "gemini" and "Gemini" in r, f"{saved} {r}")
        with mock.patch.object(cloud, "setting", lambda k, d=None: "gemini" if k == "prefer" else d):
            order = [p[0] for p in cloud._providers(False)]
            check("мозг: сначала Gemini, Groq — запасной", order and order[0] == "gemini" and "groq" in order, str(order))
            back = [b.name for b in llm_gateway.default_backends(llm_gateway.Tier.fast) if hasattr(b, "name")]
            check("понимание команд тоже сначала через Gemini", back and back[0] == "gemini", str(back))
        with mock.patch.object(cloud, "setting", lambda k, d=None: "" if k == "prefer" else d):
            order = [p[0] for p in cloud._providers(False)]
            check("без выбора — по-старому: Groq первым", order and order[0] == "groq", str(order))

    # понимание жалобы: ИИ видит последние команды и правило «не извиняйся, исправь»
    from cognition import intent_engine as ie
    rows = [{"time": core.now().strftime("%Y-%m-%d %H:%M:%S"), "user": "Открой чат.", "reply": "Открываю чат.", "skill": "apps.open"}]
    with mock.patch.object(core, "read_history", lambda limit=200: rows):
        recent = ie.recent_turns()
        sent = {}

        class GW:
            def chat(self, msgs, tier, **k):
                sent["system"] = msgs[0]["content"]
                return SimpleNamespace(text='{"goal": "открыть чат", "domain": "messengers", "confidence": 0.9, '
                                            '"tool": "skill.tg.dictate", "arguments": {"text": "открой в телеграме чат Онажоним"}}',
                                       tool_calls=[])
        res = ie.IntentResolver(GW(), ie.ToolRegistry()).resolve("Почему ты открыл чат в Яндексе? Он в Телеграме самом.",
                                                                  ie.ActiveContext(lang="ru"))
    check("ИИ видит последние команды", "«Открой чат.» → «Открываю чат.»" in recent and recent in sent.get("system", ""), recent)
    check("правило: на жалобу — исправить, а не извиняться", "НЕ извиняйся" in sent.get("system", ""))
    check("план исправления разбирается", res is not None and res.tool == "skill.tg.dictate"
          and res.arguments.get("text") == "открой в телеграме чат Онажоним", str(res))

    print("\nИТОГ:", "всё прошло" if not FAILS else f"провалов: {len(FAILS)}", flush=True)
    skill_sweep.REAL_EXIT(1 if FAILS else 0)


if __name__ == "__main__":
    main()
