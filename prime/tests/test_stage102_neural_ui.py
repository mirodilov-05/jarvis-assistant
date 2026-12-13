"""Stage 102: Neural Interface 2.0 — журнал выполнения команды (exec_trace) и API интерфейса (plugins/neural_ui).

Команда через core.process оставляет журнал: этапы (получена → навык → библиотеки → проверка → ответ), библиотеки —
из кода навыка с настоящими версиями; вызов ИИ пишется без текста запроса и ключа; без вызова ИИ — «apis» пуст
(ничего не придумано). Граф — только загруженные пакеты с версиями. Настройки интерфейса: неизвестные поля и длинные
строки отбрасываются; POST без заголовка окна — 403. Журнал ограничен MAX_TRACES.
"""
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
import exec_trace as xt  # noqa: E402

FAILS: list[str] = []
TMP = Path(tempfile.mkdtemp(prefix="jarvis102_"))


def check(name, ok, detail=""):
    print(("OK   " if ok else "FAIL ") + name + (f" — {detail}" if detail and not ok else ""), flush=True)
    if not ok:
        FAILS.append(name)


def drive(coro):
    try:
        coro.send(None)
    except StopIteration as stop:
        return stop.value


def main():
    core.load_plugins()
    xt.PATH = TMP / "traces.jsonl"
    events = []
    core._listeners.append(events.append) if hasattr(core, "_listeners") else None

    r = core.process("сколько будет 15 процентов от 2000", "ru", "текст")
    t = xt.traces(1)[0]
    kinds = [s["kind"] for s in t["stages"]]
    check("команда оставила журнал с этапами по порядку", r and kinds[0] == "input" and "skill" in kinds and kinds[-1] == "reply"
          and t["skill"] == "basics.calc" and t["status"] == "done", kinds)
    check("без вызова ИИ — список API пуст (не выдуман)", t["apis"] == [], t["apis"])
    libs = xt.skill_libraries("weather.now")
    req = next((x for x in libs if x["name"] == "requests"), None)
    from importlib import metadata
    check("библиотеки навыка — из его кода, версия настоящая", req and req["version"] == metadata.version("requests")
          and req["kind"] == "package", libs)
    check("модуль Джарвиса и стандартная библиотека подписаны честно",
          xt.library_info("core")["kind"] == "jarvis" and xt.library_info("re")["kind"] == "stdlib")

    # вызов ИИ внутри команды: провайдер, модель, время, токены — без текста и ключа
    xt.begin("тест", "текст", "ru")
    xt.api_call("groq", "openai/gpt-oss-120b", 412.3, True, purpose="cloud.chat", tokens={"prompt_tokens": 10})
    xt.api_call("gemini", "gemini-flash-latest", 120, False, error="HTTP 429")
    t2 = xt.finish("ответ", {"skill": "", "tools": "", "secs": 0.5}, 0)
    raw = json.dumps(t2, ensure_ascii=False)
    check("вызовы ИИ записаны: кто, модель, время, ошибка", [a["provider"] for a in t2["apis"]] == ["groq", "gemini"]
          and t2["apis"][1]["error"] == "HTTP 429" and t2["apis"][0]["tokens"] == {"prompt_tokens": 10}, t2["apis"])
    check("в журнале нет ключей и текста запроса", "Bearer" not in raw and "api_key" not in raw.lower() and "messages" not in raw)
    check("после конца команды журнал закрыт (следующая — новая)", xt.current() is None)

    # cloud.chat сам отмечает себя в журнале
    import cloud

    class R:
        status_code, headers, text = 200, {}, ""

        @staticmethod
        def json():
            return {"choices": [{"message": {"content": "ок"}}], "usage": {"prompt_tokens": 5, "completion_tokens": 2}}
    xt.begin("тест2", "текст", "ru")
    with mock.patch.object(cloud, "_providers", lambda vision, prefer: [("groq", "https://x", "m1")]), \
         mock.patch.object(cloud, "key", lambda n: "SECRET-KEY-123"), mock.patch.object(cloud._http, "post", lambda *a, **k: R()):
        cloud.chat([{"role": "user", "content": "тайный вопрос"}])
    t3 = xt.finish("ок", {"skill": ""}, 0)
    raw = json.dumps(t3, ensure_ascii=False)
    check("cloud.chat отмечает вызов (groq/m1, токены) — без ключа и текста", t3["apis"] and t3["apis"][0]["model"] == "m1"
          and t3["apis"][0]["tokens"] == {"prompt_tokens": 5, "completion_tokens": 2}
          and "SECRET-KEY-123" not in raw and "тайный вопрос" not in raw, raw[:300])

    g = xt.graph()
    libs_g = [n for n in g["nodes"] if n["cat"] == "library"]
    check("граф: ядро, плагины, библиотеки только загруженные и с версией",
          any(n["id"] == "core" for n in g["nodes"]) and g["counts"]["plugins"] > 20 and libs_g
          and all(n["version"] and n["dist"] for n in libs_g), [n["id"] for n in libs_g][:8])
    ids = {n["id"] for n in g["nodes"]}
    check("связи графа только между существующими узлами", all(a in ids and b in ids for a, b in g["edges"]))

    # ограничение журнала
    with mock.patch.object(xt, "MAX_TRACES", 5):
        for i in range(8):
            xt.save({"id": f"x{i}", "ts": 0, "text": f"c{i}", "stages": [], "apis": []})
        check("журнал не растёт бесконечно", len(xt.traces(100)) == 5 and xt.traces(1)[0]["id"] == "x7")

    # настройки интерфейса
    ui = sys.modules["jarvis_plugin_neural_ui"]
    with mock.patch.object(ui, "_path", lambda: TMP / "ui.json"):
        d = ui.save_prefs({"design": "intel", "alpha": 70, "order": ["s-att", "w-sys"], "evil": "x", "palette": "a" * 500,
                           "custom": {"accent": "#22d3ee"}, "mode": True})
        check("настройки: неизвестные поля отброшены, длина ограничена, типы проверены",
              d.get("design") == "intel" and "evil" not in d and len(d["palette"]) == 40 and "mode" not in d
              and ui.load_prefs() == d, d)

        class Req:
            headers = {}

            async def json(self):
                return {"design": "original"}
        resp = drive(ui.api_ui_post(Req()))
        check("POST настроек без заголовка окна — 403", resp.status == 403 and ui.load_prefs().get("design") == "intel")
    routes = {p for _, p, _ in core.API_ROUTES}
    check("маршруты интерфейса зарегистрированы", {"/api/j5/ui", "/api/j5/graph", "/api/j5/traces", "/api/j5/trace",
                                                   "/api/j5/processes", "/api/j5/system"} <= routes)
    s = ui.system()
    check("система: числа или честное «нет данных»", all(s.get(k) is None or 0 <= s[k] <= 100 for k in ("cpu", "ram", "disk")), s)
    xt.PATH = None
    print("stage 102:", "FAIL" if FAILS else "OK")
    sys.exit(1 if FAILS else 0)


if __name__ == "__main__":
    main()
