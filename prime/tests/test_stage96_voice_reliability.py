"""Stage 96: три провала из живого журнала 12.12.2026.

1. «Да, умолкни» → ИИ угадал «Спи» → Джарвис молча проспал «Открой GitHub». Теперь: сон только по прямой просьбе,
   а во сне на настоящую просьбу он один раз говорит, как его разбудить.
2. «Открой Claude и напиши «…»» → текст уходил в Telegram как сообщение человеку «Исправьте». Теперь — в открытую программу.
3. «Открой GitHub Town» (искажённое название) → «не нашёл программу». Теперь — похожий известный сайт.
Окна, запуск программ и ИИ подменены.
"""
import importlib.util
import sys
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "prime" / "tests"))

import skill_sweep  # noqa: E402,F401
import core  # noqa: E402

FAILS: list[str] = []


def check(name, ok, detail=""):
    print(("OK   " if ok else "FAIL ") + name + (f" — {detail}" if detail and not ok else ""), flush=True)
    if not ok:
        FAILS.append(name)


def load(name):
    spec = importlib.util.spec_from_file_location(f"jarvis_plugin_{name}", ROOT / f"plugins/{name}.py")
    m = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = m
    spec.loader.exec_module(m)
    return m


def t_sleep():
    import interpreter as it
    guess = lambda heard, cmd: bool(it.SLEEP_CMD_RX.search(cmd.lower())) and not it.SLEEP_SAID_RX.search(heard.lower())
    check("«Да, умолкни» → ИИ сказал «Спи» → не усыпляем", guess("Да, умолкни.", "Спи"))
    check("«спи» / «иди спать» / «не слушай меня» — усыпляет", not guess("спи", "Спи") and not guess("иди спать", "Иди спать")
          and not guess("не слушай меня", "Не слушай меня"))
    src = (ROOT / "interpreter.py").read_text(encoding="utf-8")
    check("вместо сна — просто замолчать", 'command, why = "замолчи"' in src)
    sc = load("sleep_cursor")
    with mock.patch.dict(core.CONFIG, {"_asleep": True}):
        sc.HINT["at"] = 0.0
        first = sc._intercept("Открой GitHub.", "ru", "голос")
        again = sc._intercept("Открой GitHub.", "ru", "голос")
        noise = sc._intercept("Ээээ...", "ru", "голос")
        check("во сне на просьбу — подсказка, как разбудить", "просыпайся" in (first or ""), repr(first))
        check("подсказка не повторяется каждую фразу, шум — молча", again == "" and noise == "")
        check("«просыпайся» будит", sc._intercept("Джарвис, просыпайся", "ru", "голос") == "Я снова слушаю.")
    check("окно и Telegram во сне работают как обычно", sc._intercept("который час", "ru", "окно") is None)


def t_type_after_open():
    seen = []
    real = core.route

    def fake(text, lang, source, cfg):
        if core._rerouting.get("chain"):
            seen.append(text)
            return "ok"
        return real(text, lang, source, cfg)
    with mock.patch.object(core, "route", fake), mock.patch.object(core, "_wait_front", lambda n, limit=8.0: seen.append(("wait", n))):
        real("Открой клаус и напиши «Исправьте ошибки от врача».", "ru", "голос", core.CONFIG)
    check("«открой X и напиши Y» — Y вписывается в X", seen[:3] == ["открой клаус", ("wait", "клаус"), "напиши здесь «Исправьте ошибки от врача»"], str(seen))
    to_person = [t for t in ("напиши маме что я опоздаю", "напиши Ахмаду в ватсап буду через час")
                 if core._TYPE_AFTER_OPEN.match(t) and not core._TO_PERSON.search(t)]
    check("«…и напиши маме что…» — по-прежнему сообщение человеку, не ввод в окно", not to_person, str(to_person))


def t_near_names():
    apps = load("apps")
    check("«github town» / «github desktop» → сайт GitHub", apps.near_known("github town")[1] == "https://github.com"
          and apps.near_known("github desktop")[1] == "https://github.com")
    check("«гитхап» (опечатка) → GitHub", apps.near_known("гитхап")[1] == "https://github.com")
    check("бессмыслица не открывает случайный сайт", apps.near_known("qwerty") is None and apps.near_known("ок") is None)
    opened = []
    with mock.patch("os.startfile", lambda u, *a: opened.append(u)), mock.patch.object(apps, "find_app", lambda t: None):
        reply = core.route("открой github town", "ru", "окно", core.CONFIG)
    check("на деле: «открой github town» открывает github.com", "https://github.com" in opened and "Не нашёл" not in reply, f"{reply} {opened}")


def t_noise_and_agent():
    check("голос: «მაშიგე იგიე…» (шум из игры) — не команда", core.is_noise("მაშიგე იგიე მასიდან ბოსტანებ", "голос")
          and core.route("მაშიგე იგიე მასიდან ბოსტანებ", "ru", "голос", core.CONFIG) == "")
    check("русский, английский, японский — команды", not any(core.is_noise(t, "голос") for t in ("открой гитхаб", "open github", "ゆーちゅーぶ")))
    check("в окне и Telegram текст не отсеивается", not core.is_noise("მაშიგე", "текст"))
    import gemini_agent as ga
    ga.INSIDE["heard"] = "მაშიგე იგიე მასიდან"
    with mock.patch.object(core, "route", lambda *a, **k: "переключил"):
        reply, failed, _ = ga.run_command("Переключи на английский", "голос")
    check("ИИ-агент не меняет язык, если вы о нём не говорили", failed and "не просили" in reply)
    ga.INSIDE["heard"] = "Джарвис, переключись на английский язык"
    with mock.patch.object(core, "route", lambda *a, **k: "Switched."):
        reply, failed, _ = ga.run_command("Переключи на английский", "голос")
    check("а если сказали прямо — меняет", reply == "Switched." and not failed)
    ga.INSIDE["heard"] = "да умолкни"
    check("и не усыпляет без слова «спи»", ga._setting_not_asked("Спи"))
    ga.INSIDE["heard"] = ""
    tg = sys.modules["jarvis_plugin_telegram"]
    with mock.patch.object(tg, "connected", lambda: True), mock.patch.object(tg, "unread_dialogs", lambda limit=100: []):
        check("сводка Telegram по-английски — английская, а не узбекская", tg.summary("en") == "No unread messages in Telegram."
              and tg.summary("ru") == "В Телеграме непрочитанных нет.")


def main():
    core.load_plugins()
    t_noise_and_agent()
    t_sleep()
    t_type_after_open()
    t_near_names()
    print("stage 96:", "OK" if not FAILS else f"FAIL ({len(FAILS)}): {FAILS}")
    return 1 if FAILS else 0


if __name__ == "__main__":
    sys.exit(main())
