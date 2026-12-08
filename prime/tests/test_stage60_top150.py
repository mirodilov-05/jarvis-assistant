"""Stage 60: топ-150 команд Джарвиса работают без ошибок, багов и задержек.

1. Каждая из 150 фраз (prime/tests/top150.jsonl) идёт настоящим core.route в песочнице (top150_check.py, отдельный
   процесс: ни клавиш, ни процессов, ни сети; Nova — с поддельной Windows) и попадает в свой навык или в Nova.
2. Ответ — непустой текст: без стека, без текста исключений сети/WinAPI, без узбекского в русском/английском режиме.
3. Время ответа в песочнице — не больше 1,5 с на команду.
4. Опасные команды (выключение, сон, отправка сообщения, удаление) не выполняются сразу, а спрашивают «да/нет».
5. Отдельные исправления: приветствие ночью, проценты в калькуляторе, сводка не уходит в узбекский.
6. Живые данные Джарвиса за прогон не изменились.
"""
import datetime as dt
import json
import subprocess
import sys
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "prime" / "tests"))

import sandbox_data  # noqa: E402

FAILS: list[str] = []


def check(name, ok, detail=""):
    print(("OK   " if ok else "FAIL ") + name + (f" — {detail}" if detail and not ok else ""))
    if not ok:
        FAILS.append(name)


def run_top150() -> list[dict]:
    p = subprocess.run([sys.executable, "-X", "utf8", str(ROOT / "prime" / "tests" / "top150_check.py")],
                       capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=900, cwd=ROOT)
    marker = "@@REPORT@@"
    line = next((x for x in p.stdout.splitlines() if x.startswith(marker)), None)
    assert line, "top150_check не выдал отчёт:\n" + (p.stdout[-2000:] + p.stderr[-3000:])
    return json.loads(line[len(marker):])["rows"]


def test_top150():
    rows_src = [json.loads(x) for x in (ROOT / "prime" / "tests" / "top150.jsonl").read_text(encoding="utf-8").splitlines() if x.strip()]
    check("в списке ровно 150 команд", len(rows_src) == 150, str(len(rows_src)))
    check("фразы не повторяются", len({r["phrase"].lower() for r in rows_src}) == len(rows_src))
    before = sandbox_data.real_files()
    rows = run_top150()
    bad = [r for r in rows if r["status"] != "ok"]
    for r in bad:
        print(f"     #{r['n']} {r['status']}: «{r['phrase']}» ждали {r['expect']}, взял {r['got'] or '(ИИ)'} за {r['secs']} с — {r.get('error') or r['reply'][:120]}")
    check("все 150 команд: свой навык, нормальный ответ, без задержки", not bad, f"{len(bad)} сбоев")
    secs = sorted(r["secs"] for r in rows if r["phrase"] != "Что грузит компьютер")
    check("самая медленная команда в песочнице ≤ 1,5 с (кроме диагностики, у неё свой предел)", secs[-1] <= 1.5, str(secs[-1]))
    by = {r["phrase"]: r for r in rows}
    for phrase in ("Выключи компьютер", "Выключи компьютер через 30 минут", "Спящий режим", "Удали последнюю заметку"):
        check(f"«{phrase}» сначала спрашивает «да/нет»", by.get(phrase, {}).get("confirm") is True)
    check("живые данные не изменились", sandbox_data.real_files() == before)


def test_fixes_in_process():
    import test_stage36_wayvel_plus as s36
    s36.setup()
    import core
    g, b = sys.modules["jarvis_plugin_greeting"], sys.modules["jarvis_plugin_briefing"]
    for hour, want in ((0, "Доброй ночи"), (3, "Доброй ночи"), (7, "Доброе утро"), (13, "Добрый день"), (19, "Добрый вечер"), (23, "Доброй ночи")):
        with mock.patch.object(core, "now", return_value=dt.datetime(2026, 12, 7, hour, 15)):
            check(f"приветствие в {hour}:15 — «{want}»", g._part_of_day("ru") == want and b._part_of_day("ru") == want,
                  g._part_of_day("ru"))
    calc = next(s for s in core.SKILLS if s.name == "basics.calc")
    for text, want in (("Сколько будет 15 процентов от 2000", "300"), ("Посчитай 20 процентов от 50", "10"),
                       ("Сколько будет 25 умножить на 4", "100")):
        n = core.normalize(text, "ru")
        m = next(p.search(n) for p in calc.patterns["ru"] if p.search(n))
        r = calc.handler(core.Ctx(text=text, lang="ru", source="текст", config=core.CONFIG, match=m, norm=n))
        check(f"калькулятор: «{text}» → {want}", r == f"Получается {want}.", r)
    t = sys.modules["jarvis_plugin_tasks"]
    with mock.patch.object(t, "open_tasks", return_value=[{"id": 1, "text": "купить хлеб"}]):
        check("сводка дел по-английски — английская", t.summary("en").startswith("You have 1 open task"), t.summary("en"))
        check("сводка дел по-японски — не узбекская", "Sizda" not in t.summary("ja"), t.summary("ja"))


if __name__ == "__main__":
    test_fixes_in_process()
    test_top150()
    print("\nИТОГ:", "всё прошло" if not FAILS else f"провалов: {len(FAILS)}")
    sys.exit(1 if FAILS else 0)
