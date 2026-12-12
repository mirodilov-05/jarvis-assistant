"""Stage 68: новое окно «Джарвис 2.0» (web/v2) — сводка /api/v2/home, «кто думал» в истории, архив ошибок.

Песочница skill_sweep: данные во временной папке, сети нет, ничего не звучит и не запускается.
"""
import json
import re
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "prime" / "tests"))

import skill_sweep  # noqa: E402,F401 — песочница ставится при импорте, до загрузки плагинов

import core  # noqa: E402
import interpreter  # noqa: E402

FAILS: list[str] = []


def check(name, ok, detail=""):
    print(("OK   " if ok else "FAIL ") + name + (f" — {detail}" if detail and not ok else ""), flush=True)
    if not ok:
        FAILS.append(name)


def ui():
    if "jarvis_plugin_ui_v2" not in sys.modules:
        core.load_plugins()
    return sys.modules["jarvis_plugin_ui_v2"]


class Req:
    def __init__(self, body):
        self._b = body

    async def json(self):
        return self._b


def run(coro):
    """Без цикла событий: в песочнице нет даже локальных сокетов, а обработчик ничего не ждёт по-настоящему."""
    try:
        coro.send(None)
    except StopIteration as e:
        return e.value
    raise RuntimeError("обработчик чего-то ждёт")


def main():
    v2 = ui()
    routes = {(m, p) for m, p, _ in core.API_ROUTES}
    check("адрес GET /api/v2/home есть", ("GET", "/api/v2/home") in routes)
    check("адрес POST /api/v2/errors/delete есть", ("POST", "/api/v2/errors/delete") in routes)

    # --- кто думал: история запоминает, что фразу понял Gemini ---
    core.HISTORY_FILE.write_text("", encoding="utf-8")
    interpreter.LAST.clear()
    interpreter.LAST.update(heard="найди фильм куанчико", at=time.time(), kind="command", command="найди фильм Квантико",
                            understood=True, why="название фильма", ms=640, model="gemini/gemini-2.5-flash")
    core.LAST_ACTION.clear()
    core.LAST_ACTION.update(skill="v3.movie", secs=1.2)
    core.add_history("голос", "найди фильм куанчико", "Открываю «Квантико».", "ru", "skill")
    interpreter.LAST.clear()
    core.LAST_ACTION.clear()
    core.LAST_ACTION.update(skill="tasks.list", secs=0.3)
    core.add_history("голос", "покажи дела", "У вас два дела.", "ru", "skill")
    core.LAST_ACTION.clear()
    core.add_history("текст", "почему небо синее", "Из-за рассеяния света.", "ru", "brain")
    interpreter.LAST.update(heard="x", at=time.time(), kind="command", command="x", model="m")
    core.add_history("текст", "открой блокнот", "Открываю.", "ru", "skill")      # текст: Gemini не участвует
    interpreter.LAST.clear()
    h = core.read_history(10)
    check("Gemini записан в историю голосовой фразы", h[0].get("ai", {}).get("command") == "найди фильм Квантико"
          and h[0]["ai"].get("model") == "gemini/gemini-2.5-flash" and h[0]["ai"].get("ms") == 640, str(h[0]))
    check("без Gemini — поля ai нет", "ai" not in h[1], str(h[1]))
    check("текстовая команда не помечается как Gemini", "ai" not in h[3], str(h[3]))
    check("кто думал: gemini / jarvis / brain", [v2.who(x) for x in h[:3]] == ["gemini", "jarvis", "brain"], str([v2.who(x) for x in h]))

    # --- сводка для главного экрана ---
    home = v2._home()
    for key in ("stats", "services", "skills_total", "errors", "lessons", "last", "features"):
        check(f"сводка содержит «{key}»", key in home)
    s = home["stats"]
    check("сегодня 4 команды", s["today"] == 4, str(s["today"]))
    check("неделя из 7 дней, последний — сегодня", len(s["week"]) == 7 and s["week"][-1]["today"] and s["week"][-1]["n"] == 4)
    check("кто думал посчитан", s["who"] == {"jarvis": 2, "gemini": 1, "brain": 1}, str(s["who"]))
    check("серия дней ≥ 1", s["streak"] >= 1)
    check("последняя фраза — с источником и кем понята", home["last"].get("said") == "открой блокнот" and home["last"]["who"] == "jarvis", str(home["last"]))
    check("службы покрывают все навыки", sum(g["count"] for g in home["services"]) == len(core.SKILLS) == home["skills_total"])
    check("11 групп служб", len(home["services"]) == 11, str(len(home["services"])))
    check("переключатели функций — все 19 с текущим значением",
          len(home["features"]["items"]) == len(core.FEATURES) and all(isinstance(x["on"], bool) for x in home["features"]["items"]))
    json.dumps(home, ensure_ascii=False)
    check("сводка сериализуется в JSON", True)

    # --- архив ошибок: удаление выбранных строк ---
    path, md = interpreter._files()
    rows = [{"time": "2026-12-07 10:00:00", "heard": "раз", "reason": "r"}, {"time": "2026-12-07 10:01:00", "heard": "два", "reason": "r"},
            {"time": "2026-12-07 10:02:00", "heard": "три", "reason": "r"}]
    path.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows), encoding="utf-8")
    check("в сводке ошибки свежие сверху", [e["heard"] for e in v2._home()["errors"]] == ["три", "два", "раз"])
    handler = next(h for m, p, h in core.API_ROUTES if p == "/api/v2/errors/delete")
    resp = run(handler(Req({"times": ["2026-12-07 10:01:00"]})))
    left = [r["heard"] for r in interpreter.read(10)]
    check("удалена только выбранная строка", left == ["раз", "три"], str(left))
    check("ответ сообщает, сколько осталось", json.loads(resp.text)["left"] == 2)
    check("таблица Архив_ошибок.md переписана", md.exists() and "два" not in md.read_text(encoding="utf-8"))
    run(handler(Req({"times": []})))
    check("пустой список ничего не удаляет", len(interpreter.read(10)) == 2)

    # --- окно: файлы на месте, а все адреса, к которым оно обращается, есть на сервере ---
    web = ROOT / "web" / "v2"
    for f in ("index.html", "v2.css", "v2.js"):
        check(f"web/v2/{f} есть", (web / f).exists())
    js = (web / "v2.js").read_text(encoding="utf-8")
    server = (ROOT / "assistant.py").read_text(encoding="utf-8")
    known = set(re.findall(r'web\.\w+\("(/api/[^"]+)"', server)) | {p for _, p, _ in core.API_ROUTES}
    known_rx = [re.compile("^" + re.sub(r"\{[^}]+\}", "[^/]+", k) + "$") for k in known]
    used = set(re.findall(r'["`](/api/[a-z0-9_/]+)', js))
    missing = [u for u in used if not any(rx.match(u) or rx.match(u.rstrip("/") + "/x") for rx in known_rx)]
    check("все адреса окна существуют", not missing, str(missing))
    check("окно не опрашивает /api/command по таймеру", not re.search(r"setInterval\([^)]*api/command", js))
    html = (web / "index.html").read_text(encoding="utf-8")
    check("в окне нет выдуманных данных Gemini", "Куанчико" not in html + js and "Ташкент" not in html + js)
    check("3D-нейросфера осталась на выбор", "/neural?embed=1" in js)

    # --- вид как в макете Gemini ---
    sph = (web / "sphere.js").read_text(encoding="utf-8")
    check("сфера из макета подключена и рисуется по умолчанию", 'src="sphere.js' in html and "JVSphere.mount(sphereEl)" in js)
    check("холст сферы не растёт сам от себя", "width:100%;height:100%" in sph)
    check("сфера не рисует в фоне и в игре", "S.paused || document.hidden" in sph)
    pills = re.findall(r'data-st="(\w+)"', html)
    check("строка состояний: все 8", pills == ["idle", "listening", "thinking", "speaking", "done", "error", "gaming", "offline"], str(pills))
    check("есть «Первый запуск» и «Мини-режим»", 'id="onboardBtn"' in html and 'id="miniBtn"' in html and 'id="miniHud"' in html)
    for f in ("v2.js", "sphere.js"):
        r = subprocess.run(["node", "--check", str(web / f)], capture_output=True, text=True)
        check(f"web/v2/{f}: синтаксис без ошибок", r.returncode == 0, r.stderr[:200])
    win = (ROOT / "app_window.py").read_text(encoding="utf-8")
    # с этапа 94 окно открывает рабочее пространство web/v4; этот дизайн (v2) остаётся по --classic и по ссылке из v4
    check("окно Джарвиса: v2 доступно (--classic), по умолчанию — рабочее пространство",
          '"v2" if "--classic" in sys.argv else "v4"' in win and '"/index.html"' in win
          and "/static/v2/index.html" in (ROOT / "web/v4/index.html").read_text(encoding="utf-8"))

    # --- служебные имена навыков не показываются ---
    check("навык нового ядра назван по-человечески", v2._title("nova.timer.set") == "Таймер или напоминание через время", v2._title("nova.timer.set"))
    check("неизвестный навык — не служебное имя", v2._title("nova.nothing") == "команда" and v2._title("engine.chat") == "разговор с ИИ")

    print(f"\nstage 68: {'OK' if not FAILS else 'FAIL ' + str(len(FAILS))}")
    sys.exit(1 if FAILS else 0)


if __name__ == "__main__":
    main()
