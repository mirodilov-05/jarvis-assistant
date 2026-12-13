"""Stage 105: Джарвис не отвечает «не понял / не знаю / нет навыка», когда может помочь.

gave_up() узнаёт пустые отказы (короткие), длинное объяснение — не отказ. answer_anything():
  • просьба что-то сделать (сделай, подготовь, найди…) → режим цели: план с разметкой шагов и «Начинать?»;
  • вопрос или неясная фраза → лучший ответ ИИ (системная подсказка запрещает «не знаю», требует пометить оценку);
  • ИИ сам ответил отказом или ИИ нет совсем → None (тогда честный прежний ответ, ничего не выдумано);
  • шаг Gemini-агента и шаг процесса — не трогаются (им нужно честное «нет»).
route(): мозг сказал «не понял» → ответ answer_anything вместо отказа.
"""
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


def main():
    core.load_plugins()
    import cloud
    gave = ["Не понял команду.", "Не знаю.", "Нет навыка для этой команды.", "Не понял, что сделать. Скажите по-другому.",
            "Не получилось связаться с Gemini, проверьте интернет или ключ.", "Повторите, пожалуйста."]
    fine = ["Получается 300.", "Открыл Телеграм.", "Курс доллара — 12 650 сум. " + "Подробнее: " + "x" * 240]
    check("отказы узнаются, нормальные и длинные ответы — нет", all(core.gave_up(x) for x in gave) and not any(core.gave_up(x) for x in fine))

    asked = []

    def fake_chat(msgs, **kw):
        asked.append(msgs)
        return "Квантовая запутанность — это связь двух частиц… (по моим данным)", []
    with mock.patch.object(cloud, "chat", fake_chat):
        r = core.answer_anything("что такое квантовая запутанность простыми словами", "текст")
    sys_prompt = asked[0][0]["content"] if asked else ""
    check("вопрос → ответ ИИ; подсказка запрещает «не знаю» и требует пометить оценку",
          r and r.startswith("Квантовая") and "Никогда не отвечай «не знаю»" in sys_prompt and "по моим данным" in sys_prompt, (r, sys_prompt[:120]))

    with mock.patch.object(cloud, "chat", lambda msgs, **kw: ("Не знаю.", [])):
        check("ИИ ответил отказом — None (честный прежний ответ)", core.answer_anything("какой-то вопрос про всё", "текст") is None)
    with mock.patch.object(cloud, "chat", lambda msgs, **kw: (_ for _ in ()).throw(cloud.CloudError("нет ИИ"))):
        check("ИИ нет совсем — None, ничего не выдумано", core.answer_anything("какой-то вопрос", "текст") is None)

    import autonomy as au
    with mock.patch.object(au, "plan", lambda g: ["Добавь дело повторить формулы", "Сам: решить задачи"]):
        r = core.answer_anything("подготовь меня к экзамену по физике", "текст")
    check("просьба что-то сделать → режим цели: план и «Начинать?»", r and "Начинать?" in r and "(я)" in r, r)
    core.PENDING.clear()

    ga = sys.modules.get("gemini_agent") or __import__("gemini_agent")
    with mock.patch.dict(ga.INSIDE, {"on": True}), mock.patch.object(cloud, "chat", fake_chat):
        check("шаг Gemini-агента — без подмены (агенту нужно честное «нет»)", core.answer_anything("что угодно сделай", "голос") is None)

    with mock.patch.object(core, "_ask_brain", lambda text, source: "Не понял команду."), \
         mock.patch.object(core, "feature", lambda name: True if name == "smart_understanding" else core.feature.__wrapped__(name) if hasattr(core.feature, "__wrapped__") else True), \
         mock.patch.object(cloud, "chat", lambda msgs, **kw: ("Скорее всего, вы про погоду: сейчас ясно, около нуля (примерно).", [])):
        r = core.route("ну это самое как там снаружи", "ru", "текст", core.CONFIG)
        r_proc = core.route("ну это самое как там снаружи", "ru", "процесс", core.CONFIG)
    check("мозг сказал «не понял» → Джарвис отвечает по сути", "погоду" in r and not core.gave_up(r), r)
    check("шаг процесса — честный отказ, без подмены", core.gave_up(r_proc) or r_proc == "", r_proc)

    import presentation
    n = {"skills": 500, "tools": 60, "commands": 1000, "lessons": 10, "learned": 5, "tests": 105}
    decks = {lang: presentation.deck(lang, n) for lang in ("ru", "en", "ja")}
    check("самопрезентация рассказывает о режиме цели и сборе дел — на трёх языках, 14 слайдов",
          all(len(d) == 14 for d in decks.values()) and "У меня задача" in str(decks["ru"]) and "WhatsApp" in decks["ru"][2]["say"]
          and "I have a task" in str(decks["en"]) and "WhatsApp" in decks["ja"][2]["say"])
    print("stage 105:", "FAIL" if FAILS else "OK")
    sys.exit(1 if FAILS else 0)


if __name__ == "__main__":
    main()
