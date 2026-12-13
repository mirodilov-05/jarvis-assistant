"""Stage 100: «У меня задача — сам разберись». Цель своими словами → план от ИИ (с реальными командами Джарвиса) →
проверка плана (кто делает каждый шаг) → одно «да» → безопасные шаги сам, рискованный — после отдельного «да»,
шаг человека ждёт владельца → отчёт. Без ИИ — честный ответ. Обычные фразы с «задача» режим цели не забирает.
Плюс: пароли и ключи не попадают в обычные заметки.

ИИ (autonomy.plan → orchestrator) и выполнение шагов подменены; риск и кто берёт шаг — настоящие паспорта навыков.
"""
import sys
import tempfile
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "prime" / "tests"))

import skill_sweep  # noqa: E402,F401
import core  # noqa: E402
import autonomy as au  # noqa: E402

FAILS: list[str] = []
TMP = Path(tempfile.mkdtemp(prefix="jarvis100_"))
RAN: list[str] = []


def check(name, ok, detail=""):
    print(("OK   " if ok else "FAIL ") + name + (f" — {detail}" if detail and not ok else ""), flush=True)
    if not ok:
        FAILS.append(name)


real_route = core.route


def fake_route(text, lang, source, config):
    if source != au.SOURCE:
        return real_route(text, lang, source, config)
    RAN.append(text)
    core.LAST_ACTION.update(skill="x", failed=False)
    return f"сделал: {text}"


def say(text):
    return real_route(text, "ru", "текст", core.CONFIG)


PLAN = ["Добавь дело повторить законы Ньютона", "Напомни в пятницу в 9 про экзамен по физике",
        "Отправь письмо Ивану попроси конспект", "Сам: решить 20 задач из сборника", "Мои проекты"]


def main():
    core.load_plugins()
    au.PATH = TMP / "workflows.json"
    asked = []

    def fake_plan(goal):
        asked.append(goal)
        return list(PLAN)
    known = au._known_commands("подготовиться к экзамену, напомнить и записать дело")
    check("план строится из реальных команд Джарвиса (примеры навыков)", len(known) >= 3 and all(isinstance(k, str) for k in known), known)
    check("кто делает шаг: навык — «я», отправка — «после да», «Сам:» и непонятное — «вы»",
          [w for _, w, _ in au.feasibility(PLAN + ["Абракадабра фывапролд"])] == ["я", "я", "я, после «да»", "вы", "я", "вы"],
          au.feasibility(PLAN + ["Абракадабра фывапролд"]))

    with mock.patch.object(core, "route", fake_route), mock.patch.object(au, "plan", fake_plan):
        for t in ("задача на завтра купить молоко", "цель выучить японский", "сделай сам", "Цель: выучить 50 слов японского",
                  "Сделай сам: открой хром и найди погоду в Ташкенте"):
            check(f"не цель: «{t}»", core._taker(t, "ru") != "autonomy.goal", core._taker(t, "ru"))
        r = say("Джарвис, у меня задача: подготовиться к экзамену по физике в пятницу")
        check("цель своими словами → план с разметкой и одно «Начинать?»",
              asked == ["подготовиться к экзамену по физике в пятницу"] and "4 из 5 шагов сделаю сам" in r
              and "(вы)" in r and "Начинать?" in r and core.PENDING and not RAN, r)
        r = say("да")
        check("после «да»: безопасные шаги сам, отправка ждёт отдельного «да»",
              RAN == PLAN[:2] and "Отправь письмо Ивану" in r and "Да или нет" in r and core.PENDING, (RAN, r))
        r = say("да")
        check("второе «да» — ровно отправка, дальше шаг человека (навык не подставлен)",
              RAN == PLAN[:3] and "решить 20 задач" in r and "сам сделать не могу" in r, (RAN, r))
        wf = au.find("подготовиться к экзамену по физике")
        check("процесс сохранён (переживёт перезапуск), цель записана", wf and wf["goal"].startswith("подготовиться")
              and wf["kind"] == "goal" and wf["status"] == "waiting_user", wf and wf["status"])
        r = say(f"В процессе {wf['title']} шаг сделан")
        wf = au.find(wf["title"])
        check("владелец сделал свой шаг → последний шаг, проверка, процесс завершён",
              RAN[-1] == "Мои проекты" and wf["status"] == "done", (RAN, r, wf["status"]))

    RAN.clear()
    with mock.patch.object(core, "route", fake_route), mock.patch.object(au, "plan", lambda g: []):
        r = say("Сам разберись: разобрать почту и составить план дня")
        check("ИИ не ответил — честно, ничего не выполнено", "ни одна ИИ-модель" in r and not RAN, r)
    au.PATH = None

    # заметки — обычный текстовый файл: пароли и ключи туда не попадают (код от домофона — можно)
    notes = sys.modules["jarvis_plugin_notes"]
    saved = []
    with mock.patch.object(notes, "FILE", TMP / "notes.md"):
        r1 = say("Запиши заметку пароль от почты qwerty123")
        r2 = say("Запиши заметку код от домофона 4567")
        saved = (TMP / "notes.md").read_text(encoding="utf-8") if (TMP / "notes.md").exists() else ""
        try:
            notes.add_note("мой api key sk-abcdefghijklmnop")
            direct = False
        except ValueError:
            direct = True
    check("пароль в заметку не пишется, код домофона — пишется; прямой вызов тоже защищён",
          "не записываю" in r1 and "qwerty123" not in saved and "4567" in saved and direct, (r1, r2, saved))
    print("stage 100:", "FAIL" if FAILS else "OK")
    sys.exit(1 if FAILS else 0)


if __name__ == "__main__":
    main()
