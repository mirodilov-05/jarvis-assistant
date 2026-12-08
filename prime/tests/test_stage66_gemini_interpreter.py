"""Stage 66: Gemini слушает первым и объясняет Джарвису, что вы хотите; несделанное — в архив ошибок.

Сеть подменена: ответы Gemini/Groq задаются в тесте. Файлы архива и истории — во временной папке, не в data/.
"""
import json
import sys
import tempfile
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "prime" / "tests"))

import skill_sweep  # noqa: E402,F401 — песочница ставится при импорте, до загрузки плагинов
import core  # noqa: E402
import interpreter  # noqa: E402

FAILS: list[str] = []
TMP = Path(tempfile.mkdtemp(prefix="jarvis66_"))


def check(name, ok, detail=""):
    print(("OK   " if ok else "FAIL ") + name + (f" — {detail}" if detail and not ok else ""), flush=True)
    if not ok:
        FAILS.append(name)


def mod(name):
    return sys.modules[f"jarvis_plugin_{name}"]


def heard(phrase, answer):
    """Голосовая фраза; Gemini отвечает `answer` (dict → JSON, None → недоступен). Возвращает (ответ, навык)."""
    core.PENDING.clear()
    core.LAST_ACTION.clear()
    raw = None if answer is None else json.dumps(answer, ensure_ascii=False)
    with mock.patch.object(interpreter, "_ask_gemini", lambda system, text, budget=4.0: raw):
        r = core.route(phrase, "ru", "голос", core.CONFIG) or ""
        core.add_history("голос", phrase, r, "ru", "skill")
    return r, core.LAST_ACTION.get("skill", "")


def main():
    files = (TMP / "failed.jsonl", TMP / "Архив_ошибок.md")
    d = mod("tg_dictate")
    opened = []
    with mock.patch.object(interpreter, "LIVE", True), \
            mock.patch.object(interpreter, "_files", lambda: files), mock.patch.object(core, "HISTORY_FILE", TMP / "history.jsonl"), \
            mock.patch.object(d, "open_chat_in", lambda app, who: opened.append((app, who)) or ""), \
            mock.patch.object(d, "LAST", {"outcome": None}), mock.patch("os.startfile", lambda *a, **k: None):
        # 1) искажённая фраза → Gemini объясняет → нужный навык
        r, sk = heard("Открой чат он нашел ним в телеге.", {"kind": "command", "command": "открой в телеграме чат Онажоним",
                                                            "understood": True, "confidence": 0.9, "why": "имя разорвано"})
        check("Gemini исправил фразу → открыт чат «Онажоним»", sk == "tg.dictate" and opened == [("telegram", "Онажоним")],
              f"{sk} {opened} {r}")
        # 2) жалоба → Gemini даёт правильную команду
        opened.clear()
        r, sk = heard("Почему ты открыл чат в Яндексе? Он в Телеграме самом.",
                      {"kind": "command", "command": "открой в телеграме чат Онажоним", "understood": True, "confidence": 0.85,
                       "why": "недоволен: хотел приложение, а не браузер"})
        check("жалоба «почему в Яндексе» → делает правильно, а не извиняется", opened == [("telegram", "Онажоним")], f"{opened} {r}")
        # 3) шум из видео → молчит и пишет в архив
        r, sk = heard("Сабскрайб энд лайк, гайз, сегодня мы...", {"kind": "noise", "command": "", "understood": False,
                                                                  "confidence": 0.95, "why": "речь из видео"})
        check("шум из видео — Джарвис молчит", r == "" and sk == "interpreter.noise", f"{sk} {r!r}")
        # 4) Gemini недоступен → прежний путь работает
        opened.clear()
        r, sk = heard("Открой в телеграме чат Ахмад", None)
        check("Gemini недоступен — команда всё равно выполняется", sk == "tg.dictate" and opened == [("telegram", "Ахмад")], f"{sk} {opened}")
        # 5) команда не выполнена → архив
        with mock.patch.object(mod("weather"), "_geocode", lambda c, lang="ru": None):
            r, sk = heard("Погода в Тмутаракани", {"kind": "command", "command": "погода в Тмутаракани", "understood": True,
                                                   "confidence": 0.9, "why": ""})
        # 5б) чёткую команду Gemini не трогает: ИИ лишь портил бы её («в интернете» → «на ютубе») и тратил секунду
        asked = []
        with mock.patch.object(interpreter, "interpret", lambda t, lang="ru": asked.append(t)), \
                mock.patch.object(mod("apps"), "app_index", lambda: {"telegram desktop": "tg.lnk"}), \
                mock.patch.object(mod("apps"), "open_app", lambda ctx: "открыл"):
            for ph in ["Открой телеграм", "Включи.", "Сделай громче", "Какая погода"]:
                core.route(ph, "ru", "голос", core.CONFIG)
            check("узнанные навыками фразы и одно слово идут без ИИ", asked == [], str(asked))
            core._FRAGMENT.clear()
            core.route("Открой чат он нашел ним в телеге.", "ru", "голос", core.CONFIG)
            core.route("Почему ты открыл это в браузере?", "ru", "голос", core.CONFIG)
            check("«открой» + неизвестное имя и жалоба идут через ИИ", len(asked) == 2, str(asked))
        # 5в) живая проверка 05:36: «Найди мне фильм Куанчико» искало «мне фильм куанчико» мимо Gemini
        searched = []
        hooks = {n: next(s for s in core.SKILLS if s.name == n) for n in ("apps.search", "apps.youtube", "v3.movie")}
        with mock.patch.object(hooks["apps.search"], "handler", lambda ctx: searched.append(("web", ctx.norm)) or "ищу"), \
                mock.patch.object(hooks["apps.youtube"], "handler", lambda ctx: searched.append(("youtube", ctx.norm)) or "ищу"), \
                mock.patch.object(hooks["v3.movie"], "handler", lambda ctx: searched.append(("movie", ctx.norm)) or "ищу"):
            heard("Найди мне фильм Куанчико", None)
            check("«Найди мне фильм …» — это поиск фильма, «мне» не мешает", searched and searched[0][0] == "movie"
                  and "мне" not in searched[0][1], str(searched))
            searched.clear()
            heard("Найди мне фильм Куанчико", {"query": "Квантико"})
            check("Gemini исправил только название — ищется «Квантико», команда дословно та же",
                  searched and searched[0] == ("movie", "найди фильм квантико"), str(searched))
            searched.clear()
            heard("Найди фильм Куанчико", {"kind": "command", "command": "Включи сериал Квантико"})   # живой ответ 07.12
            check("ответ «Включи сериал …» вместо названия — команда не меняется", searched and searched[0][0] == "movie"
                  and "включи" not in searched[0][1], str(searched))
            searched.clear()
            heard("Найди в интернете рецепт плова", {"kind": "command", "command": "найди на ютубе рецепт плова", "confidence": 0.9})
            check("Gemini сменил поиск на ютуб — выполняется сказанное", searched and searched[0][0] == "web", str(searched))
            searched.clear()
            heard("Найди в интернете рецепт плова", {"query": "рецепт плова"})   # живая проверка 07.12: «в интернете» пропадало
            check("«в интернете» остаётся, поиск в интернете, а не в заметках",
                  searched and searched[0][0] == "web" and "в интернете" in searched[0][1], str(searched))
        # 6) текстовые команды Gemini не трогает
        called = []
        with mock.patch.object(interpreter, "interpret", lambda t, lang="ru": called.append(t)):
            core.route("Открой в телеграме чат Ахмад", "ru", "текст", core.CONFIG)
        check("набранные текстом команды идут как есть", not called, str(called))

        rows = interpreter.read()
        reasons = [(x["heard"][:20], x["reason"][:30]) for x in rows]
        check("в архиве: шум из видео", any(x["heard"].startswith("Сабскрайб") and "шум" in x["reason"] for x in rows), str(reasons))
        check("в архиве: невыполненная команда с ответом Джарвиса",
              any("Тмутаракан" in x["heard"] and x["reply"] for x in rows), str(reasons))
        check("выполненные команды в архив не попадают", not any("Онажоним" in x["understood_as"] for x in rows), str(reasons))
        r, sk = heard("Покажи архив ошибок", {"kind": "command", "command": "покажи архив ошибок", "understood": True,
                                             "confidence": 0.95, "why": ""})
        md = files[1].read_text(encoding="utf-8") if files[1].exists() else ""
        check("«Покажи архив ошибок» — голосом и таблицей", sk == "archive.errors" and "В архиве" in r and "| Вы сказали |" in md
              and "Тмутаракан" in md, f"{sk} {r}")

    # разбор ответа и запасной путь
    with mock.patch.object(interpreter, "_ask_gemini", lambda s, t, budget=4.0: 'Вот: {"kind":"command","command":"открой ютуб"}'):
        got = interpreter.interpret("открой ю туб")
    check("JSON внутри текста разбирается", got and got["command"] == "открой ютуб" and got["kind"] == "command", str(got))
    with mock.patch.object(interpreter, "_ask_gemini", lambda s, t, budget=4.0: "не json"):
        got = interpreter.interpret("что-то")
    check("кривой ответ — фраза идёт как есть", got and got["command"] == "что-то" and got["kind"] == "chat", str(got))
    # живая проверка 07.12: облегчённый Gemini взял имя из примеров — «чат он нашел ним» → «чат Ахмад»
    with mock.patch.object(interpreter, "_ask_gemini", lambda s, t, budget=3.5: '{"kind":"command","command":"Открой в телеграме чат Ахмад"}'):
        got = interpreter.interpret("Открой чат он нашел ним в телеге")
    check("ИИ подставил чужое имя из примеров — выполняется сказанное", got["command"] == "Открой чат он нашел ним в телеге"
          and "Ахмад" not in got["command"], str(got))
    check("имя, которое вы сказали, остаётся", interpreter.borrowed_names("напиши ахмаду привет", "Напиши Ахмаду: привет") == []
          and interpreter.borrowed_names("поставь что нибудь для учебы", "Включи музыку для учёбы") == [])
    cat = interpreter.catalog()
    check("Gemini знает умения Джарвиса", "Открой в телеграме чат Ахмад" in cat and cat.count("\n") > 100, str(cat.count("\n")))

    import cloud
    calls = []

    def post(url, headers=None, json=None, timeout=None):
        calls.append(json["model"])
        if json["model"].startswith("gemini"):
            return SimpleNamespace(status_code=429, text="quota")
        return SimpleNamespace(status_code=200, text="", json=lambda: {"choices": [{"message": {"content": '{"kind":"chat"}'}}]})
    with mock.patch.object(cloud, "has", lambda p: p in ("gemini", "groq")), mock.patch.object(cloud, "key", lambda p: "k"), \
            mock.patch.object(cloud._http, "post", post):
        raw = interpreter._ask_gemini("s", "t")
    check("сначала Gemini, при лимите — Groq", calls[0].startswith("gemini") and calls[-1] == "openai/gpt-oss-20b" and raw, str(calls))

    print("\nИТОГ:", "всё прошло" if not FAILS else f"провалов: {len(FAILS)}", flush=True)
    skill_sweep.REAL_EXIT(1 if FAILS else 0)


if __name__ == "__main__":
    main()
