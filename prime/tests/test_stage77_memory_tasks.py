"""Stage 77 (Jarvis 2.0, этап 7): единая память и единый список дел поверх прежних хранилищ.

Все хранилища — временные копии (данные владельца не читаются и не меняются). Проверяется: записи всех типов с
источником, секреты не выдаются и не записываются, противоречия видны, исправление и удаление идут в своё хранилище,
дела из пяти файлов в одном списке, приоритеты с объяснением, пересечения в плане, «откуда срок».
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

import skill_sweep  # noqa: E402,F401 — песочница ставится при импорте
import core  # noqa: E402
import memory_layer as ml  # noqa: E402
import task_layer as tl  # noqa: E402
import tool_registry  # noqa: E402
from cognition import memory as cm  # noqa: E402
from learning import rules, store  # noqa: E402

FAILS: list[str] = []
TMP = Path(tempfile.mkdtemp(prefix="jarvis77_"))
NOW = dt.datetime(2026, 12, 8, 10, 0)


def check(name, ok, detail=""):
    print(("OK   " if ok else "FAIL ") + name + (f" — {detail}" if detail and not ok else ""), flush=True)
    if not ok:
        FAILS.append(name)


def write(name, data):
    p = TMP / name
    p.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    return p


def setup():
    tl.SOURCES.update(
        tasks=write("tasks.json", [
            {"id": "t1", "text": "оплатить интернет", "done": False, "due": "2026-12-07T18:00"},
            {"id": "t2", "text": "позвонить в банк", "done": False, "due": "2026-12-08T15:00"},
            {"id": "t3", "text": "купить подарок", "done": True, "due": "2026-12-01T10:00"},
            {"id": "t4", "text": "разобрать почту", "done": False, "due": None}]),
        reminder=write("reminders.json", [{"at": "2026-12-08T12:00:00", "text": "выпить воды", "lang": "ru", "kind": "remind"}]),
        homework=write("classroom.json", [
            {"course": "Математика", "title": "Задачи 1-10", "kind": "assignment", "due": "2026-12-10", "done": False,
             "created": "2026-12-05T09:00"}]),
        plan=write("day_plan.json", {"days": {"2026-12-08": [
            {"id": "b1", "title": "Созвон с командой", "from": "11:00", "to": "12:30", "done": False},
            {"id": "b2", "title": "Обед", "from": "12:00", "to": "13:00", "done": False}]}}),
        goal=write("goals.json", [{"id": "g1", "title": "Японский", "per_day": 20, "per_week": None, "log": {}}]),
    )
    ml.PATHS.update(cognitive=TMP / "cognitive.db", learning=TMP / "learning.db")
    store.DB = TMP / "learning.db"


def task_tests():
    items = tl.items(NOW)
    kinds = {x.kind for x in items}
    check("дела из пяти источников в одном списке", kinds == {"tasks", "reminder", "homework", "plan", "goal"}, kinds)
    check("сделанное не показывается", not any(x.text == "купить подарок" for x in items))
    over = [x.text for x in items if x.status == "overdue"]
    check("просрочка определена по сроку", over == ["оплатить интернет"], over)
    top = tl.priorities(NOW, 3)
    check("первым — просроченное, с объяснением и источником",
          top and top[0][0].text == "оплатить интернет" and "просрочено" in top[0][1] and "список дел" in top[0][1], top[:1])
    today = tl.priorities(NOW, 5)[1:4]
    check("дальше — сроки сегодня по времени", [x.text for x, _ in today] == ["Созвон с командой", "Обед", "позвонить в банк"]
          and all("сегодня" in w for _, w in today), today)
    check("напоминание не считается делом в приоритетах", all(x.kind != "reminder" for x, _ in tl.priorities(NOW, 10)))
    cf = tl.conflicts(NOW)
    check("пересечение в плане дня найдено", cf and "Созвон" in cf[0] and "Обед" in cf[0], cf)
    up = [x.text for x in tl.upcoming(7, NOW)]
    check("ближайшие сроки отсортированы", up[:2] == ["оплатить интернет", "выпить воды"] or up[0] == "оплатить интернет", up)
    hw = tl.find("математика")
    check("поиск дела по слову", hw and hw[0].kind == "homework", hw)
    prov = tl.provenance(hw[0])
    check("«откуда срок»: источник, курс, дата записи", "Google Classroom" in prov and "Математика" in prov and "2026-12-10" in prov, prov)
    b = tl.brief(NOW)
    check("сводка: просрочено, сегодня, первым, пересечение", all(w in b for w in ("Просрочено", "Сегодня", "Первым", "Пересечение")), b)
    # испорченный файл — пустой источник, а не сбой
    (TMP / "goals.json").write_text("{битый", encoding="utf-8")
    check("испорченный файл не роняет список", any(x.kind == "tasks" for x in tl.items(NOW)))


def memory_tests():
    with mock.patch("cognition.db.embed_one", lambda t: None):
        f1 = ml.remember("я работаю программистом")
        ml.remember("я люблю зелёный чай")
        ml.remember("я работаю дизайнером")
        try:
            ml.remember("мой пароль от почты qwerty123")
            check("секрет не записывается", False)
        except ValueError:
            check("секрет не записывается", True)
        with store._conn(TMP / "learning.db") as con:
            con.execute("INSERT INTO lessons(trigger_text, wrong_action, right_action, context, severity, created_at) "
                        "VALUES('открой доки', 'открыл YouTube', 'открыть Google Docs', 'поправка владельца', 0.7, '2026-12-08')")
        with rules._conn(TMP / "learning.db") as con:
            con.execute("INSERT INTO rules(phrase, means, status, target_skill, source, created_at, changed_at) "
                        "VALUES('врубай волну', 'включи музыку', 'active', 'music.play', 'correction', '2026-12-08', '2026-12-08')")
            con.execute("INSERT INTO rules(phrase, means, status, created_at, changed_at) "
                        "VALUES('отклонённое', 'что-то', 'rejected', 'x', 'x')")
        recs = ml.records()
        types = {r.type for r in recs}
        check("записи разных типов в одной модели", {"fact", "procedure", "lesson", "task"} <= types, types)
        check("у каждой записи — источник и id «тип:ключ»", all(r.source and ":" in r.id for r in recs))
        check("отклонённое правило в память не попадает", not any("отклонённое" in r.text for r in recs))
        check("правило — процедура с высокой достоверностью", any(r.type == "procedure" and r.confidence >= 0.9 for r in recs))
        found = ml.search("где я работаю")
        check("поиск с источником «сказал владелец»", found and found[0].type == "fact" and "владелец" in found[0].source, found[:1])
        pairs = ml.conflicts()
        check("противоречие «работаю программистом / дизайнером» видно", len(pairs) == 1
              and {pairs[0][0].text, pairs[0][1].text} == {"я работаю программистом", "я работаю дизайнером"}, pairs)
        check("«люблю» — не противоречие", all("чай" not in a.text + b.text for a, b in pairs))
        # секрет, оказавшийся в старом хранилище, не выдаётся
        with cm.db.conn(TMP / "cognitive.db") as c:
            c.execute("INSERT INTO facts(created, text) VALUES('2026-12-01', 'токен бота 123456:ABCDEF')")
        check("секрет из старого хранилища не выдаётся", not any("токен" in r.text for r in ml.records(("fact",))))
        # исправление и удаление — в своём хранилище
        rec = ml.correct(f1.id, "я работаю тимлидом")
        texts = [r.text for r in ml.records(("fact",))]
        check("исправление: новый факт есть, старого нет", rec and "я работаю тимлидом" in texts and "я работаю программистом" not in texts,
              texts)
        les = next(r for r in ml.records(("lesson",)))
        check("урок закрывается (не удаляется)", ml.forget(les.id) and not ml.records(("lesson",)))
        rule = next(r for r in ml.records(("procedure",)) if r.id.startswith("rule:"))
        check("правило откатывается через память", ml.forget(rule.id) and not any(r.id == rule.id for r in ml.records(("procedure",))))
        check("неизвестная запись не удаляется", ml.forget("task:tasks:t1") is False)


def skill_tests():
    with mock.patch("cognition.db.embed_one", lambda t: None), mock.patch.object(core, "now", lambda: NOW), \
            mock.patch.object(core, "_ask_brain", lambda t, s: "МОЗГ"):
        (TMP / "goals.json").write_text("[]", encoding="utf-8")
        for phrase, want in [("Что у меня горит", "tasks.burning"), ("Что делать первым", "tasks.priority"),
                             ("Все мои сроки", "tasks.all_due"), ("Откуда срок по математике", "tasks.source"),
                             ("Покажи мою память", "memory.overview"), ("Есть ли противоречия в памяти", "memory.conflicts"),
                             ("Откуда ты знаешь про мою работу", "memory.where")]:
            r = core.route(phrase, "ru", "текст", core.CONFIG) or ""
            check(f"«{phrase}» → {want}", core.LAST_ACTION.get("skill") == want and r, (core.LAST_ACTION.get("skill"), r[:120]))
            check(f"{want}: R0 в реестре", tool_registry.get(want).risk == "R0")
        r = core.route("Откуда срок по математике", "ru", "текст", core.CONFIG) or ""
        check("ответ называет Google Classroom", "Google Classroom" in r, r)
        r = core.route("Запомни факт: мой пароль 12345678", "ru", "текст", core.CONFIG) or ""
        check("«Запомни факт» с паролем → отказ", "не запоминаю" in r, r)
        fid = ml.remember("я живу в Ташкенте").id.split(":")[1]
        r = core.route(f"Забудь факт {fid}", "ru", "текст", core.CONFIG) or ""
        check("«Забудь факт N» спрашивает «да»", "Да или нет" in r and core.PENDING, r)
        core.route("нет", "ru", "текст", core.CONFIG)
        check("после «нет» факт на месте", any(r.id == f"fact:{fid}" for r in ml.records(("fact",))))
        core.route(f"Забудь факт {fid}", "ru", "текст", core.CONFIG)
        core.route("да", "ru", "текст", core.CONFIG)
        check("после «да» факт удалён", not any(r.id == f"fact:{fid}" for r in ml.records(("fact",))))


setup()
task_tests()
memory_tests()
skill_tests()
tl.SOURCES.clear()
ml.PATHS.clear()
print("stage 77:", "OK" if not FAILS else f"FAIL {FAILS}")
sys.exit(1 if FAILS else 0)
