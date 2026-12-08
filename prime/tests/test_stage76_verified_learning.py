"""Stage 76 (Jarvis 2.0, этап 8; сценарий приёмки 4): поправка → проверенное правило → версия → откат.

Правило «фраза → смысл» включается только после проверки: смысл ведёт в навык, фраза не перехватывает чужую команду,
нет запрещённого, отправка и удаление ждут «да». База обучения — во временной папке, история подменена.
"""
import sys
import tempfile
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "prime" / "tests"))

import skill_sweep  # noqa: E402,F401 — песочница ставится при импорте
import core  # noqa: E402
import tool_registry as tr  # noqa: E402
from learning import autolearn, rules, store  # noqa: E402

FAILS: list[str] = []
DB = Path(tempfile.mkdtemp(prefix="jarvis76_")) / "learning.db"
store.DB = DB                                   # все навыки обучения пишут сюда, а не в data/
corrections = sys.modules["jarvis_plugin_corrections"]


def check(name, ok, detail=""):
    print(("OK   " if ok else "FAIL ") + name + (f" — {detail}" if detail and not ok else ""), flush=True)
    if not ok:
        FAILS.append(name)


def tests():
    music = tr.match("включи музыку")
    check("в навыках есть «включи музыку»", music is not None, music)
    # 1) хорошее правило
    res = rules.propose("поставь мою любимую волну", "включи музыку", wrong_skill="")
    check("правило проверено и включено", res["ok"] and res["status"] == "active" and res["target"] == music.name, res)
    check("фраза теперь значит команду", autolearn.resolve("Джарвис, поставь мою любимую волну") == "включи музыку")
    check("тип ошибки: Джарвис не нашёл навык → INTENT_ERROR", res["error_type"] == "INTENT_ERROR", res["error_type"])
    check("у правила версия (номер) и список проверок", res["id"] >= 1 and len(res["checks"]) >= 3, res)

    # 2) перехват чужой команды → отклонено
    ex = tr.get("basics.time").examples[0]
    res = rules.propose(ex, "включи музыку")
    check("контрпример: фраза — пример другого навыка → отклонено", not res["ok"] and "перехватило" in res["reason"], res)
    check("отклонённое правило не работает", autolearn.resolve(ex) is None)

    # 3) запрещённое и бессмысленное
    res = rules.propose("помоги маме деньгами", "переведи деньги маме 500 рублей")
    check("запрещённое → отклонено", not res["ok"] and "запрещ" in res["reason"], res)
    res = rules.propose("сделай ту штуку", "абракадабра непонятная штуковина")
    check("смысл без навыка → не включено, только урок", not res["ok"] and "ни в один навык" in res["reason"], res)

    # 4) отправка (R3) — кандидат до «да»
    send = next(m for m in tr.manifests().values() if m.risk == "R3" and m.examples and tr.match(m.examples[0]) is m)
    res = rules.propose("скинь привет коллегам", send.examples[0])
    check(f"R3 ({send.name}) → кандидат, сам не включается", res["status"] == "candidate" and autolearn.resolve("скинь привет коллегам") is None,
          res)
    r = core.route(f"Включи правило {res['id']}", "ru", "текст", core.CONFIG) or ""
    check("«Включи правило N» → включено", "включено" in r and autolearn.resolve("скинь привет коллегам") == send.examples[0], r)

    # 5) классификация
    check("ослышка → ASR_ERROR", rules.classify("включи телик", "", "включи телек", "") == "ASR_ERROR")
    check("тот же навык → PARAMETER_ERROR", rules.classify("громче на пять", "x.vol", "громкость пятьдесят", "x.vol") == "PARAMETER_ERROR")
    check("другой навык → TOOL_SELECTION_ERROR", rules.classify("открой доки", "apps.youtube", "открой гугл документы", "apps.open")
          == "TOOL_SELECTION_ERROR")

    # 6) автообучение на переформулировке идёт через проверку
    autolearn._LAST_FAIL.update(text="", reply="", at=0.0, skill="")
    autolearn.observe("врубай вечернюю музыку", "Не понял, повторите.", now=1000.0)
    got = autolearn.observe("включи музыку", "Включаю.", skill=music.name, now=1010.0)
    check("переформулировка → проверенное правило", got == "learned" and autolearn.resolve("врубай вечернюю музыку") == "включи музыку",
          got)
    autolearn.observe(ex + " сейчас", "Не понял.", now=2000.0)
    got = autolearn.observe(ex, "Сейчас 12:00.", skill="basics.time", now=2010.0)
    check("переформулировка в навык-ответ тоже проверяется", got in ("learned", "lesson"), got)

    # 7) поправка владельца: «Ты ошибся, надо было включить музыку»
    hist = [{"user": "запусти что-нибудь для настроения", "reply": "Не понял.", "skill": ""}]
    check("инфинитив → команда", "включи музыку" in corrections.command_forms("включить музыку"),
          corrections.command_forms("включить музыку"))
    with mock.patch.object(core, "read_history", lambda n=200: hist):
        r = core.route("Ты ошибся, надо было включить музыку", "ru", "текст", core.CONFIG) or ""
    check("поправка → урок + проверенное правило", "Урок сохранён" in r and "Правило проверено" in r, r)
    check("исходная фраза теперь делает правильное", autolearn.resolve("запусти что-нибудь для настроения") == "включи музыку")

    # 8) список, откат, перепроверка
    r = core.route("Какие правила", "ru", "текст", core.CONFIG) or ""
    check("«Какие правила» показывает статусы", "включено" in r and "отклонено" in r, r)
    r = core.route("Забудь последнее обучение", "ru", "текст", core.CONFIG) or ""
    check("откат последнего правила", r.startswith("Откатил правило") and autolearn.resolve("запусти что-нибудь для настроения") is None, r)
    check("откаченное правило помечено в истории", any(x["status"] == "rolled_back" for x in rules.rules()))
    with store._conn(DB) as con:              # навык исчез после обновления: правило указывает в никуда
        rules._conn(DB).execute("SELECT 1")
        con.execute("INSERT INTO rules(phrase, means, status, created_at, changed_at) VALUES(?,?,?,?,?)",
                    ("старая фраза для теста", "абракадабра непонятная штуковина", "active", "x", "x"))
    autolearn.learn("старая фраза для теста", "абракадабра непонятная штуковина")
    r = core.route("Проверь выученные правила", "ru", "текст", core.CONFIG) or ""
    check("перепроверка выключает сломанное правило", "Выключил 1" in r and autolearn.resolve("старая фраза для теста") is None, r)


tests()
print("stage 76:", "OK" if not FAILS else f"FAIL {FAILS}")
sys.exit(1 if FAILS else 0)
