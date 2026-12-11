"""Stage 87 (Jarvis 2.0, фаза 6): цель → проект → задача, блокеры, ежедневный отчёт из 7 пунктов.

Все файлы — временные (executive.PATH, task_layer.SOURCES), реальные дела владельца не трогаются.
"""
import datetime as dt
import json
import sys
import tempfile
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "prime" / "tests"))

import skill_sweep  # noqa: E402,F401
import core  # noqa: E402
import executive as ex  # noqa: E402
import task_layer as tl  # noqa: E402

FAILS: list[str] = []
TMP = Path(tempfile.mkdtemp(prefix="jarvis87_"))
NOW = dt.datetime(2026, 12, 12, 9, 0)


def check(name, ok, detail=""):
    print(("OK   " if ok else "FAIL ") + name + (f" — {detail}" if detail and not ok else ""), flush=True)
    if not ok:
        FAILS.append(name)


def write(name, data):
    p = TMP / name
    p.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    return p


def say(text):
    return core.route(text, "ru", "текст", core.CONFIG)


def main():
    tl.SOURCES.update(
        tasks=write("tasks.json", [{"id": "t1", "text": "оплатить интернет", "done": False, "due": "2026-12-11T18:00"}]),
        reminder=write("reminders.json", []), homework=write("classroom.json", []),
        plan=write("day_plan.json", {"days": {"2026-12-12": [
            {"id": "b1", "title": "Созвон", "from": "11:00", "to": "12:00", "done": False},
            {"id": "b2", "title": "Обед", "from": "11:30", "to": "12:30", "done": False}]}}),
        goal=write("goals.json", [{"id": "g1", "title": "Найти работу программистом", "per_day": None, "per_week": 3, "log": {}}]))
    ex.PATH = TMP / "projects.json"
    ex.MESSAGE_SOURCES.clear()
    with mock.patch.object(core, "now", lambda: NOW):
        r = say("Новый проект сайт портфолио для цели найти работу")
        check("проект создан и привязан к существующей цели", "создан" in r and "Найти работу программистом" in r, r)
        r = say("Новый проект ремонт кухни для цели стать космонавтом")
        check("несуществующая цель не выдумывается", "нет — проект пока без цели" in r and ex.find_project("ремонт кухни")["goal"] == "", r)
        r = say("Новый проект сайт портфолио")
        check("повтор проекта не создаётся", "уже есть" in r and len(ex.load()) == 2, r)
        r = say("Добавь в проект сайт портфолио задачу сверстать главную до 14.12")
        check("задача со сроком", "срок 2026-12-14" in r and "сверстать главную" in r and "14.12" not in r.split("»")[0], r)
        r = say("Добавь задачу отправить резюме в проект сайт портфолио завтра")
        check("задача со сроком «завтра»", "2026-12-13" in r, r)
        say("Добавь в проект сайт портфолио задачу купить домен")
        r = say("Добавь в проект дача задачу покосить")
        check("нет проекта → честно", "Проекта «дача» нет" in r, r)
        r = say("Задача купить домен готова")
        check("задача выполнена, прогресс 1 из 3", "1 из 3" in r and "33%" in r, r)
        r = say("Задача отправить резюме стоит — жду ответа от Ивана")
        check("блокер записан с причиной", "жду ответа от Ивана" in r, r)
        r = say("Задача несуществующая готова")
        check("неизвестная задача → честно", "нет" in r, r)
        r = say("Мои проекты")
        check("«Мои проекты» с процентами и следующим шагом", "33%" in r and "дальше: сверстать главную" in r
              and "следующего шага нет" in r, r)

        sec = ex.report(NOW)
        check("отчёт из 7 пунктов", len(sec) == 7, list(sec))
        check("1. главное: просроченное первым", sec["Главное сегодня"] and "оплатить интернет" in sec["Главное сегодня"][0],
              sec["Главное сегодня"])
        check("2. сроки: просрочка и ближайшие", any(s.startswith("просрочено: оплатить") for s in sec["Сроки"])
              and any("сверстать главную" in s for s in sec["Сроки"]), sec["Сроки"])
        check("3. расписание с пересечением", any("Созвон" in s for s in sec["Расписание"])
              and any(s.startswith("пересечение") for s in sec["Расписание"]), sec["Расписание"])
        check("4. проекты и цели с прогрессом", any("33%" in s for s in sec["Цели и проекты"])
              and any("цель «Найти работу" in s for s in sec["Цели и проекты"]), sec["Цели и проекты"])
        check("5. блокер и проект без задач в рисках", any("жду ответа от Ивана" in s for s in sec["Риски и блокеры"])
              and any("ремонт кухни" in s and "нет ни одной задачи" in s for s in sec["Риски и блокеры"]), sec["Риски и блокеры"])
        check("6. почта не подключена → так и сказано", sec["Ждут ответа"] == ["почта и мессенджеры не подключены — проверить не могу"])
        check("7. следующий шаг — про просрочку", sec["Следующий шаг"] and "оплатить интернет" in sec["Следующий шаг"][0],
              sec["Следующий шаг"])
        ex.MESSAGE_SOURCES.append(lambda: [{"from": "hr@company.example", "subject": "Собеседование", "source": "Gmail"}])
        ex.MESSAGE_SOURCES.append(lambda: 1 / 0)
        sec = ex.report(NOW)
        check("6. письма из подключённого источника; сбой другого не роняет отчёт",
              any("Собеседование" in s for s in sec["Ждут ответа"]) and any("недоступен" in s for s in sec["Ждут ответа"]),
              sec["Ждут ответа"])
        ex.MESSAGE_SOURCES.clear()

    later = NOW + dt.timedelta(days=10)
    with mock.patch.object(core, "now", lambda: later):
        check("проект без движения 7+ дней — риск", any("без движения" in s for s in ex.risks(later)), ex.risks(later))
        r = say("Отчёт руководителя")
        check("«Отчёт руководителя» — 7 нумерованных пунктов", core.LAST_ACTION.get("skill") == "executive.report"
              and all(f"{i}." in r for i in range(1, 8)), r)
        r = say("Ежедневный отчёт")
        check("«Ежедневный отчёт» → тот же навык", core.LAST_ACTION.get("skill") == "executive.report", r)
    check("parse_due 15/01 в декабре → следующий год", ex.parse_due("до 15.01", NOW) == "2027-01-15")
    check("parse_due «через 3 дня»", ex.parse_due("через 3 дня", NOW) == "2026-12-15")
    r = say("Отчёт")
    check("обычный «Отчёт» остаётся брифингом", core.LAST_ACTION.get("skill") == "briefing.report", core.LAST_ACTION.get("skill"))
    tl.SOURCES.clear()
    ex.PATH = None
    print("stage 87:", "OK" if not FAILS else f"FAIL ({len(FAILS)}): {FAILS}")
    return 1 if FAILS else 0


if __name__ == "__main__":
    sys.exit(main())
