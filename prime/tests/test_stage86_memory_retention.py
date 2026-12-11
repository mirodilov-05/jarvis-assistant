"""Stage 86 (Jarvis 2.0, фазы 4–5): память без повторов, хранение по сроку, удаление по просьбе.

Всё во временной базе (memory_layer.PATHS), реальная память владельца не трогается.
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
import memory_layer as ml  # noqa: E402
import tool_registry  # noqa: E402
from cognition import db, memory as cm  # noqa: E402

FAILS: list[str] = []
TMP = Path(tempfile.mkdtemp(prefix="jarvis86_"))


def check(name, ok, detail=""):
    print(("OK   " if ok else "FAIL ") + name + (f" — {detail}" if detail and not ok else ""), flush=True)
    if not ok:
        FAILS.append(name)


def say(text):
    return core.route(text, "ru", "текст", core.CONFIG)


def main():
    ml.PATHS.update(cognitive=TMP / "cognitive.db", learning=TMP / "learning.db")
    real_add, real_del, real_facts = cm.add_fact, cm.delete_fact, cm.facts
    with mock.patch.object(cm, "add_fact", lambda t, p=None: real_add(t, p or TMP / "cognitive.db")), \
            mock.patch.object(cm, "delete_fact", lambda i, p=None: real_del(i, p or TMP / "cognitive.db")), \
            mock.patch.object(cm, "facts", lambda p=None: real_facts(p or TMP / "cognitive.db")), \
            mock.patch.object(db, "embed_one", lambda t: None):
        r = say("Запомни факт: моя машина синяя тойота")
        check("новый факт записан", r == "Запомнил." and len(ml.records(("fact",))) == 1, r)
        r = say("Запомни факт: Моя машина — синяя Тойота!")
        check("тот же факт другими знаками → не дублируется", "уже знаю" in r and len(ml.records(("fact",))) == 1, r)
        r = say("Запомни факт: мой пароль от почты qwerty123")
        check("секрет не записывается", "не запоминаю" in r and len(ml.records(("fact",))) == 1, r)
        ml.remember("я люблю кофе по утрам")
        ml.remember("машина на летней резине до декабря")
        check("duplicate_of почти-повтор", ml.duplicate_of("я люблю кофе по утрам.") is not None)
        check("duplicate_of другой факт — нет", ml.duplicate_of("я люблю чай вечером") is None)

        # повтор, записанный в обход (старые записи) → «Убери повторы в памяти»
        with db.conn(TMP / "cognitive.db") as c:
            c.execute("INSERT INTO facts(created, text) VALUES(?, ?)", ("2026-12-01T10:00", "Я люблю кофе по утрам"))
        check("duplicates видит старый повтор", len(ml.duplicates()) == 1, ml.duplicates())
        r = say("Убери повторы в памяти")
        check("«Убери повторы» спрашивает «да»", "Да или нет" in r and core.PENDING, r)
        r = say("да")
        check("после «да» повтор убран, оригинал остался", "Убрал 1" in r and not ml.duplicates()
              and any("кофе" in f.text for f in ml.records(("fact",))), r)

        # забыть по теме
        r = say("Забудь всё про машину")
        check("«Забудь всё про машину» показывает найденное и спрашивает",
              "Нашёл 2" in r and "тойота" in r.lower() and "Да или нет" in r, r)
        r = say("нет")
        check("«нет» → ничего не удалено", len(ml.find("машину")) == 2, r)
        say("Забудь всё про машину")
        r = say("да")
        check("«да» → удалены оба факта про машину, кофе остался",
              not ml.find("машина") and any("кофе" in f.text for f in ml.records(("fact",))), r)
        r = say("Забудь всё про самолёт")
        check("нечего забывать → честно", "ничего нет" in r and not core.PENDING, r)

        # срок хранения эпизодов
        now = core.now()
        with db.conn(TMP / "cognitive.db") as c:
            for days in (400, 200, 10):
                c.execute("INSERT INTO episodes(created,user_text,reply,source) VALUES(?,?,?,?)",
                          ((now - dt.timedelta(days=days)).isoformat(timespec="seconds"), f"фраза {days}", "ответ", "текст"))
        check("old_episodes по умолчанию 180 дней → 2", len(ml.old_episodes()) == 2, ml.old_episodes())
        check("old_episodes(300) → 1", len(ml.old_episodes(300)) == 1)
        r = say("Почисти старую память")
        check("«Почисти старую память» спрашивает и не трогает факты", "Да или нет" in r and "Факты" in r, r)
        r = say("да")
        with db.conn(TMP / "cognitive.db") as c:
            left = c.execute("SELECT COUNT(*) FROM episodes").fetchone()[0]
        check("после «да» остался только свежий эпизод", left == 1 and "Удалил 2" in r, (left, r))
        check("факты на месте после чистки эпизодов", len(ml.records(("fact",))) >= 1)

    for name in ("memory.forget_about", "memory.dedup", "memory.retention"):
        check(f"паспорт {name}: локальное изменение с «да»", tool_registry.risk_of(name) == "R2" and name in tool_registry.CONFIRMS,
              tool_registry.risk_of(name))
    ml.PATHS.clear()
    print("stage 86:", "OK" if not FAILS else f"FAIL ({len(FAILS)}): {FAILS}")
    return 1 if FAILS else 0


if __name__ == "__main__":
    sys.exit(main())
