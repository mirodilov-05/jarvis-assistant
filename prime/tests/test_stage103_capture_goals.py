"""Stage 103: дела из переписки (capture.py), дописывание коротких просьб, цели пересматривают себя сами.

Сбор: личное сообщение со сроком → дело со сроком записано само (напомнит обычный список дел), владельцу в бот
«Записал … [Убрать]»; без срока — предложение [Записать][Не надо]; группы и болтовня — нет; одно сообщение один раз;
Classroom — всегда в дела. ИИ говорит «не дело» — не записывается. Кнопки бота работают через remote_bot.BUTTONS.
Дописывание: «Добавь дело отчёт» без срока → срок и полное название из собранного / Classroom.
Цели: застрявшая цель получает новый план (только оставшаяся часть), «Принять» заменяет хвост и продолжает,
«Оставить» — не надоедает. Сеть, ИИ и Telegram подменены.
"""
import datetime as dt
import sys
import tempfile
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "prime" / "tests"))

import skill_sweep  # noqa: E402,F401
import core  # noqa: E402
import capture  # noqa: E402
import autonomy as au  # noqa: E402

FAILS: list[str] = []
TMP = Path(tempfile.mkdtemp(prefix="jarvis103_"))


def check(name, ok, detail=""):
    print(("OK   " if ok else "FAIL ") + name + (f" — {detail}" if detail and not ok else ""), flush=True)
    if not ok:
        FAILS.append(name)


def say(text):
    return core.route(text, "ru", "текст", core.CONFIG)


def main():
    core.load_plugins()
    tasks = sys.modules["jarvis_plugin_tasks"]
    capture.PATH = TMP / "capture.json"
    au.PATH = TMP / "workflows.json"
    sent = []
    msgs = [
        {"source": "tg", "name": "Староста", "text": "Ребята, отчёт по физике сдать до пятницы", "group": False},
        {"source": "wa", "name": "Ахмад", "text": "Не забудь принести конспект", "group": False},
        {"source": "wa", "name": "Ахмад", "text": "привет, как дела?", "group": False},
        {"source": "tg", "name": "Группа 101", "text": "экзамен завтра в 9:00", "group": True},
        {"source": "classroom", "name": "Математика", "text": "Домашнее задание 5 — 2026-12-20", "group": False},
    ]
    with mock.patch.object(tasks, "FILE", TMP / "tasks.json"), mock.patch.object(capture, "tell", lambda t, b=None: sent.append((t, b)) or True):
        new = capture.scan(msgs, use_ai=False)
        st = {r["name"]: r for r in new}
        check("личное со сроком — записано само, со сроком", st["Староста"]["status"] == "added" and st["Староста"]["due"]
              and any("отчёт по физике" in t["text"] for t in tasks.open_tasks()), new)
        check("без срока — только предложение", st["Ахмад"]["status"] == "suggested" and st["Ахмад"]["due"] is None)
        check("болтовня и группы — не дела", len([r for r in new if r["name"] == "Ахмад"]) == 1 and "Группа 101" not in st)
        check("Classroom — всегда в дела со сроком", st["Математика"]["status"] == "added" and st["Математика"]["due"].startswith("2026-12-20"))
        check("владельцу в бот: «Записал … [Убрать]» и «[Записать][Не надо]»",
              any("Записал" in t and b and b[0][0][1].startswith("cap:undo:") for t, b in sent)
              and any("Записать?" in t and b and [x[1].split(":")[1] for x in b[0]] == ["add", "no"] for t, b in sent), sent)
        check("одно сообщение — один раз", capture.scan(msgs, use_ai=False) == [])

        import remote_bot
        undo = st["Староста"]
        r = remote_bot.handle_button(1, f"cap:undo:{undo['id']}")
        check("кнопка «Убрать» удаляет дело", "Убрал" in r and not any("отчёт по физике" in t["text"] for t in tasks.open_tasks()), r)
        r = remote_bot.handle_button(1, f"cap:add:{st['Ахмад']['id']}")
        check("кнопка «Записать» добавляет предложенное", "Записал" in r and any("конспект" in t["text"] for t in tasks.open_tasks()), r)
        check("повторное нажатие не дублирует", "Уже" in remote_bot.handle_button(1, f"cap:add:{st['Ахмад']['id']}"))

        # ИИ решает «не дело» — не записываем; ИИ уточняет дело и срок — берём
        with mock.patch.object(capture, "_ask_ai", lambda it: {"is_task": False}):
            check("ИИ: не дело — не записано", capture.extract({"source": "tg", "name": "X", "text": "надо бы как-нибудь встретиться"}) is None)
        with mock.patch.object(capture, "_ask_ai", lambda it: {"is_task": True, "task": "оплатить общежитие", "when": "завтра"}):
            e = capture.extract({"source": "mail", "name": "Деканат", "text": "Необходимо оплатить проживание"})
        check("ИИ: дело и срок из ответа", e and e["task"].startswith("оплатить общежитие") and e["due"] and e["auto"], e)

        # дописывание короткой просьбы
        capture.scan([{"source": "tg", "name": "Преподаватель", "text": "Курсовую по экономике сдать до понедельника", "group": False}], use_ai=False)
        r = say("Добавь дело курсовая по экономике")
        t = next((x for x in tasks.open_tasks() if "экономик" in x["text"]), None)
        check("короткая просьба без срока дописана: срок и источник", t and t["due"] and "дописал по Telegram" in r, (r, t))
        r = say("Добавь дело купить хлеб")
        check("без совпадений — как сказано, без выдумки", "дописал" not in r and any(x["text"].lower().startswith("купить хлеб") and not x["due"] for x in tasks.open_tasks()), r)

    # цели пересматривают себя сами
    wf = au.create("подготовка к экзамену", ["Мои проекты", "Абракадабра фывапролд", "Какие модели подключены"], goal="подготовиться к экзамену", kind="goal")
    wf["steps"][0]["status"] = "done"
    wf["steps"][1].update(status="failed", result="не нашёл, где это сделать")
    wf["status"] = "review"
    au._put(wf)
    sent.clear()
    check("застрявшая цель распознаётся с причиной", "Абракадабра" in au.stalled(au.find("подготовка к экзамену")))
    asked = []
    with mock.patch.object(au, "plan", lambda g: asked.append(g) or ["Напомни завтра в 9 повторить билеты", "Какие модели подключены"]):
        got = au.review_goals(tell=lambda t, b=None: sent.append((t, b)))
    check("новый план — только оставшаяся часть, с учётом сделанного и причины",
          got and "Уже сделано: Мои проекты" in asked[0] and "не нашёл" in asked[0] and sent and sent[0][1][0][0][1] == f"goal:accept:{wf['id']}", (asked, sent))
    check("пока план не принят, повторно не предлагается", au.review_goals(tell=lambda *a: None) == [])
    import remote_bot
    with mock.patch.object(core, "route", lambda text, lang, src, cfg: f"сделал: {text}"):
        r = remote_bot.handle_button(1, f"goal:accept:{wf['id']}")
    w2 = au.find("подготовка к экзамену")
    check("«Принять»: сделанное сохранено, хвост заменён, выполнение продолжилось",
          [s["text"] for s in w2["steps"]][0] == "Мои проекты" and w2["steps"][1]["text"].startswith("Напомни завтра")
          and "Принял новый план" in r and "proposal" not in w2, (r, [s["text"] for s in w2["steps"]]))
    w2["status"] = "review"
    w2["steps"][-1].update(status="failed", result="ошибка")
    au._put(w2)
    with mock.patch.object(au, "plan", lambda g: ["Мои проекты"]):
        au.review_goals(tell=None)
    check("«Оставить как есть» — без нового плана и без повторов", "Оставил" in remote_bot.handle_button(1, f"goal:keep:{wf['id']}")
          and au.stalled(au.find("подготовка к экзамену")) == "")

    for t, name in (("Собери задачи из сообщений", "capture.scan"), ("Что ты записал из сообщений?", "capture.list"),
                    ("Выключи сбор задач", "capture.toggle"), ("Пересмотри мои цели", "autonomy.review")):
        check(f"фраза «{t}» → {name}", core._taker(t, "ru") == name, core._taker(t, "ru"))
    capture.PATH = None
    au.PATH = None
    print("stage 103:", "FAIL" if FAILS else "OK")
    sys.exit(1 if FAILS else 0)


if __name__ == "__main__":
    main()
