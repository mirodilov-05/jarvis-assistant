"""Stage 94: окно «Рабочее пространство» (web/v4) и движок приоритетов (attention.py).

Проверяется: уровни и порядок, дубли и группы, «скрыть/отложить/свой приоритет», корзины сроков, правила
уведомлений (тихие часы, игра, фон), напоминания о занятиях и домашке без повторов, связь с proactive,
адреса /api/j4/*, честные пустые состояния и неподключённые интеграции, домашка «сдано» только со слов владельца,
файлы окна. Сеть, календарь, Telegram, голос и уведомления Windows подменены; данные — во временной папке.
"""
import asyncio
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

TMP = Path(tempfile.mkdtemp(prefix="jarvis94_"))
FAILS: list[str] = []
NOW = dt.datetime(2026, 12, 14, 10, 0)


def check(name, ok, detail=""):
    print(("OK   " if ok else "FAIL ") + name + (f" — {detail}" if detail and not ok else ""), flush=True)
    if not ok:
        FAILS.append(name)


def main():
    import attention as at
    sent = []
    at.SENDERS.update({c: (lambda c: (lambda t, x: (sent.append((c, t, x)), True)[1]))(c) for c in ("windows", "telegram", "voice")})
    with mock.patch.object(core, "DATA", TMP), \
            mock.patch.object(core, "save_setting", lambda sec, k, v: core.CONFIG.setdefault(sec, {}).__setitem__(k, v)), \
            mock.patch.object(core, "speak", lambda *a, **k: None), \
            mock.patch.object(at, "NOW", lambda: NOW), \
            mock.patch.dict(core.CONFIG, {"proactive": {"off_sources": ["computer", "repos", "errors", "mail", "ai_models"]}}):
        t_levels(at)
        t_owner(at)
        t_deadlines(at)
        t_notify_rules(at)
        t_reminders(at, sent)
        t_proactive(at)
        t_api(at)
        t_homework(at)
        t_files()
    print("stage 94:", "OK" if not FAILS else f"FAIL ({len(FAILS)}): {FAILS}")
    return 1 if FAILS else 0


def _tasks(rows):
    core.save_json(TMP / "tasks.json", rows)


def t_levels(at):
    _tasks([
        {"id": "a", "text": "просроченная", "done": False, "due": (NOW - dt.timedelta(hours=3)).isoformat(timespec="minutes")},
        {"id": "b", "text": "сегодня вечером", "done": False, "due": NOW.replace(hour=19).isoformat(timespec="minutes")},
        {"id": "c", "text": "через час", "done": False, "due": (NOW + dt.timedelta(minutes=50)).isoformat(timespec="minutes")},
        {"id": "d", "text": "завтра", "done": False, "due": (NOW + dt.timedelta(days=1)).isoformat(timespec="minutes")},
        {"id": "e", "text": "без срока", "done": False, "due": None},
        {"id": "f", "text": "сделанная", "done": True, "due": (NOW - dt.timedelta(days=1)).isoformat(timespec="minutes")},
    ])
    its = at.items()
    by = {i["title"]: i for i in its}
    check("просроченная задача — срочно", by["просроченная"]["level"] == "critical" and by["просроченная"]["due_text"] == "просрочено")
    check("задача через 50 минут — срочно", by["через час"]["level"] == "critical", by["через час"]["due_text"])
    check("сегодня вечером — важно", by["сегодня вечером"]["level"] == "high")
    check("завтра — важно, с понятным сроком", by["завтра"]["level"] == "high" and by["завтра"]["due_text"].startswith("завтра"))
    check("без срока и сделанные в ленту не попадают", "без срока" not in by and "сделанная" not in by)
    order = [i["level"] for i in its]
    check("порядок: сначала срочное", order == sorted(order, key=lambda lv: at.RANK[lv]))

    # дубли: один ключ из двух источников — один пункт; связанные — в одну группу
    orig = dict(at.SOURCES)
    try:
        at.SOURCES.clear()
        at.SOURCES["x"] = lambda: [at._item("k1", "Почта", "письмо", 50), at._item("k1", "Почта", "письмо", 70)]
        at.SOURCES["y"] = lambda: [at._item("p1", "Проекты", "блокер А", 62, group="proj:A"),
                                   at._item("p2", "Проекты", "срок А", 72, group="proj:A")]
        its2 = at.items()
        check("дубль по ключу — один пункт, важнейший", sum(1 for i in its2 if i["key"] == "k1") == 1
              and next(i for i in its2 if i["key"] == "k1")["score"] == 70)
        grp = [i for i in its2 if i["group"] == "proj:A"]
        check("связанные пункты одного проекта сгруппированы", len(grp) == 1 and grp[0]["title"] == "срок А"
              and grp[0]["related"][0]["title"] == "блокер А")
        check("рекомендации с причиной и пометкой «факт/оценка»", all(r["reason"] and r["basis"] in ("факт", "оценка")
                                                                      for r in at.recommendations(its2)))
    finally:
        at.SOURCES.clear()
        at.SOURCES.update(orig)


def t_owner(at):
    st_path = TMP / "attention.json"
    st_path.unlink(missing_ok=True)
    key = "task:b"
    ok, msg = at.act(key, "dismiss")
    check("скрыть — пункт пропадает из ленты", ok and key not in {i["key"] for i in at.items()}, msg)
    hidden = [i for i in at.items(include_hidden=True) if i["key"] == key]
    check("скрытое видно в «Скрытых» с причиной", hidden and hidden[0]["hidden"] == "скрыто вами")
    with mock.patch.object(at, "NOW", lambda: NOW.replace(hour=18, minute=30)):     # стало срочнее — вернулось
        check("скрытое возвращается, только если стало срочнее", key in {i["key"] for i in at.items()})
    at.act(key, "restore")
    ok, msg = at.act("task:d", "snooze", minutes=120)
    check("отложить на 2 часа — пункт не виден", ok and "task:d" not in {i["key"] for i in at.items()}, msg)
    with mock.patch.object(at, "NOW", lambda: NOW + dt.timedelta(hours=3)):
        check("после срока откладывания — снова виден", "task:d" in {i["key"] for i in at.items()})
    at.act("task:d", "priority", level="background")
    it = next(i for i in at.items(include_hidden=True) if i["key"] == "task:d")
    check("свой приоритет владельца не меняется движком", it["level"] == "background" and it.get("user_level")
          and it["auto_level"] == "high")
    at.act("task:d", "priority", level="auto")
    check("«пусть решает Джарвис» — возвращает расчёт",
          next(i for i in at.items(include_hidden=True) if i["key"] == "task:d")["level"] == "high")
    check("неизвестное действие и уровень — отказ", not at.act("x", "boom")[0] and not at.act("x", "priority", level="мега")[0]
          and not at.act("", "dismiss")[0])
    at.act("task:d", "restore")


def t_deadlines(at):
    d = at.deadlines()
    check("сроки по корзинам: просрочено/сегодня/завтра",
          [i["title"] for i in d["overdue"]] == ["просроченная"]
          and {i["title"] for i in d["today"]} == {"через час", "сегодня вечером"}
          and [i["title"] for i in d["tomorrow"]] == ["завтра"])


def t_notify_rules(at):
    n = dict(at.DEFAULT_NOTIFY)
    day, night = NOW.replace(hour=14), NOW.replace(hour=23, minute=30)
    with mock.patch.object(at, "now", lambda: day):
        check("фон не беспокоит никогда", at.should_notify({"level": "background"}, n, at=day) == [])
        check("обычное ниже порога «важно» — молчим", at.should_notify({"level": "normal"}, n, at=day) == [])
        check("важное днём — Windows, Telegram, голос", at.should_notify({"level": "high"}, n, at=day) == ["windows", "telegram", "voice"])
        check("во время игры — только срочное и только Telegram",
              at.should_notify({"level": "high"}, n, gaming=True, at=day) == []
              and at.should_notify({"level": "critical"}, n, gaming=True, at=day) == ["telegram"])
    check("тихие часы 23–8 считаются через полночь", at.quiet_now(n, night) and at.quiet_now(n, NOW.replace(hour=7))
          and not at.quiet_now(n, NOW.replace(hour=8)))
    check("в тихие часы — только срочное в Telegram", at.should_notify({"level": "high"}, n, at=night) == []
          and at.should_notify({"level": "critical"}, n, at=night) == ["telegram"])
    saved = at.save_notify({"quiet_from": 22, "quiet_to": 7, "min_level": "critical", "voice": False, "junk": 1})
    check("настройки уведомлений сохраняются и проверяются", saved["quiet_from"] == 22 and saved["min_level"] == "critical"
          and saved["voice"] is False and "junk" not in saved)
    at.save_notify({"quiet_from": 23, "quiet_to": 8, "min_level": "high", "voice": True})


def t_reminders(at, sent):
    cal = sys.modules.get("jarvis_plugin_calendar_ics")
    check("плагин календаря загружен", cal is not None)
    ev = [{"title": "Матанализ, ауд. 214", "start": NOW + dt.timedelta(minutes=25), "all_day": False, "location": "корпус 2"}]
    sent.clear()
    with mock.patch.object(cal, "ics_urls", lambda: ["https://example.invalid/cal.ics"]), \
            mock.patch.object(cal, "events", lambda day, days=1: ev), \
            mock.patch.object(at, "_gaming", lambda: False):
        conn, evs = at.calendar_events(1)
        check("календарь подключён — событие читается", conn and evs[0]["title"] == "Матанализ, ауд. 214")
        keys = at.remind_tick()
        check("занятие через 25 минут — напоминание по всем включённым каналам",
              len(keys) == 1 and {c for c, _, _ in sent} == {"windows", "telegram", "voice"}
              and "через 25 мин" in sent[0][2], str(sent))
        n = len(sent)
        check("повторный проход — без повтора", at.remind_tick() == [] and len(sent) == n)
        sch = sys.modules["jarvis_plugin_workspace_api"].schedule(1)
        check("расписание: следующее событие выделено", sch["calendar_connected"] and sch["next"]["title"] == "Матанализ, ауд. 214")
    with mock.patch.object(cal, "ics_urls", lambda: []):
        sch = sys.modules["jarvis_plugin_workspace_api"].schedule(7)
        check("календарь не подключён — так и сказано, событий не выдумано",
              sch["calendar_connected"] is False and all(r["kind"] != "event" for r in sch["items"]))
    sent.clear()
    # задачи напоминают о себе сами (plugins/tasks) — движок их не дублирует
    with mock.patch.object(at, "_gaming", lambda: False):
        at.remind_tick()
    check("просроченные задачи движок напоминаний не дублирует", not any("просроченная" in x for _, _, x in sent), str(sent))


def t_proactive(at):
    import proactive
    e = proactive.Event("mail:awaiting", "почта", "ждут ответа писем: 3", 75)
    check("proactive: обычное событие не скрыто", not proactive._hidden_by_owner(e))
    at.act("pro:mail:awaiting", "snooze", minutes=60)
    check("proactive: отложенное в окне — не беспокоит", proactive._hidden_by_owner(e))
    at.act("pro:mail:awaiting", "restore")
    with mock.patch.object(at, "NOW", lambda: NOW.replace(hour=23, minute=40)):
        check("proactive: в тихие часы важное не озвучивается", proactive._channels(75) == [])
        check("proactive: срочное в тихие часы — только Telegram", proactive._channels(90) == ["telegram"])
    with mock.patch.object(at, "NOW", lambda: NOW.replace(hour=12)), mock.patch.object(proactive, "_gaming", lambda: True):
        check("proactive: в игре голосом не говорит", "voice" not in proactive._channels(90))
    check("proactive запускает напоминания движка", "attention.start()" in (ROOT / "proactive.py").read_text(encoding="utf-8"))


def run(coro):
    """Обработчик без цикла событий (в песочнице asyncio не может открыть свои сокеты); to_thread — сразу."""
    async def now_(fn, *a, **k):
        return fn(*a, **k)
    with mock.patch.object(asyncio, "to_thread", now_):
        try:
            coro.send(None)
        except StopIteration as e:
            return e.value
    raise RuntimeError("обработчик ждал чего-то внешнего")


class Req:
    def __init__(self, body=None, query=None):
        self._b, self.query, self.headers = body, query or {}, {"X-Jarvis": "1"}

    async def json(self):
        if isinstance(self._b, Exception):
            raise self._b
        return self._b


def t_api(at):
    ws = sys.modules.get("jarvis_plugin_workspace_api")
    check("плагин окна загружен", ws is not None)
    routes = {(m, p) for m, p, _ in core.API_ROUTES}
    need = {("GET", "/api/j4/home"), ("GET", "/api/j4/schedule"), ("GET", "/api/j4/goals"), ("GET", "/api/j4/comms"),
            ("GET", "/api/j4/settings"), ("POST", "/api/j4/attention"), ("POST", "/api/j4/notify"), ("POST", "/api/j4/homework")}
    check("адреса /api/j4 есть", need <= routes, str(need - routes))
    h = ws.home()
    check("главная: все разделы на месте", all(k in h for k in ("attention", "schedule", "deadlines", "tasks", "goals",
                                                                 "recommends", "background", "counts", "notify", "hidden")))
    check("главная: фон отдельно от внимания", all(i["level"] != "background" for i in h["attention"]))
    check("главная: задачи владельца отдельно от работы Джарвиса", "mine" in h["tasks"] and "jarvis" in h["tasks"]
          and any(t["text"] == "без срока" for t in h["tasks"]["mine"]))
    core.save_json(TMP / "goals.json", [{"id": "g", "title": "слова", "per_day": 5, "log": {NOW.date().isoformat(): 2}},
                                        {"id": "h", "title": "без шага", "per_day": None, "per_week": None, "log": {}}])
    g = ws.goals()
    gp = {x["title"]: x["progress"] for x in g["goals"]}
    check("прогресс цели — из настоящих отметок, без выдуманных процентов",
          gp["слова"] == {"basis": "шагов сегодня", "done": 2, "target": 5} and gp["без шага"]["target"] == 0)
    s = ws.settings()
    check("настройки: ключей наружу нет, только «есть/нет»", all(set(a) <= {"id", "title", "key", "detail"} for a in s["ai"])
          and all(isinstance(a["key"], bool) for a in s["ai"]))
    check("интеграции без подключения честно «не подключено»", all(isinstance(x["on"], bool) for x in s["integrations"]))
    json.dumps(h, ensure_ascii=False, default=str)

    def call(fn, req):
        r = run(fn(req))
        return r.status, json.loads(r.body)
    st, b = (call(ws.api_attention, Req({"key": "task:a", "action": "snooze", "minutes": 30})))
    check("POST attention: отложить", st == 200 and b["ok"] and "task:a" in at.load_state()["snoozed"])
    st, b = (call(ws.api_attention, Req({"key": "task:a", "action": "delete-everything"})))
    check("POST attention: чужое действие — 400", st == 400 and not b["ok"])
    st, b = (call(ws.api_attention, Req(ValueError("bad json"))))
    check("POST attention: битый JSON — 400, без падения", st == 400)
    st, b = (call(ws.api_notify, Req({"quiet_from": "abc"})))
    check("POST notify: неверное значение — 400", st == 400)
    st, b = (call(ws.api_home, Req()))
    check("GET home отвечает JSON", st == 200 and "attention" in b)
    st, b = (call(ws.api_schedule, Req(query={"days": "999"})))
    check("GET schedule: дни ограничены", st == 200 and "items" in b)
    at.act("task:a", "restore")


def t_homework(at):
    import homework
    root = homework._root()
    (root / "abc123").mkdir(parents=True, exist_ok=True)
    (root / "abc123" / "meta.json").write_text(json.dumps({"id": "abc123", "title": "Лаба 3", "ok": True,
                                                           "due": (NOW + dt.timedelta(days=1)).date().isoformat()},
                                                          ensure_ascii=False), encoding="utf-8")
    hw = at.homework_list()
    check("домашка Джарвиса — «подготовлено», а не «сдано»", hw and hw[0]["status"] == "prepared")
    it = next((i for i in at.items() if i["key"] == "hw:abc123"), None)
    check("в ленте: работа подготовлена, НЕ сдана", it and "НЕ сдана" in it["reason"] and it["level"] == "high")
    ws = sys.modules["jarvis_plugin_workspace_api"]
    r = run(ws.api_homework(Req({"hid": "abc123", "submitted": True})))
    check("владелец отметил «сдал сам» — пропадает из ленты", r.status == 200
          and at.homework_list()[0]["status"] == "submitted_by_owner"
          and not any(i["key"] == "hw:abc123" for i in at.items()))
    r = run(ws.api_homework(Req({"hid": "../x", "submitted": True})))
    check("чужой путь в номере работы — отказ", r.status == 400)


def t_files():
    v4 = ROOT / "web" / "v4"
    html = (v4 / "index.html").read_text(encoding="utf-8")
    js = (v4 / "app.js").read_text(encoding="utf-8")
    css = (v4 / "app.css").read_text(encoding="utf-8")
    icons = (v4 / "icons.js").read_text(encoding="utf-8")
    check("окно: разделы основные и дополнительные",
          all(f"{k}: {{" in js for k in ("home", "schedule", "tasks", "goals", "assistant", "projects", "comms", "approvals", "activity", "settings")))
    check("окно берёт только настоящие адреса", all(a in js for a in ("/api/j4/home", "/api/j3/center", "/api/j3/approval",
                                                                     "/api/tasks", "/api/command", "/api/listen", "/ws")))
    check("окно: кнопки шлют защитный заголовок X-Jarvis", 'opt.headers["X-Jarvis"] = "1"' in js)
    check("окно: живые обновления по событиям, без частого опроса", "ws.onmessage" in js and "5 * 60 * 1000" in js
          and "setInterval(() => { if (!document.hidden) softRefresh()" in js)
    check("окно: одобрение только после подтверждения", "confirmBox(`Одобрить" in js)
    check("окно: пустые и ошибочные состояния", "Данные не подменены" in js and "Календарь не подключён" in js
          and "не подключено" in js)
    check("окно: в коде окна нет примеров-заглушек", not any(x in js for x in ("ivan@example", "Lorem", "демо-данные", "mock")))
    check("окно: светлая и тёмная тема, телефон", '[data-theme="light"]' in css and '[data-theme="dark"]' in css
          and "@media (max-width: 860px)" in css and ".tabbar" in css)
    check("окно: доступность (пропуск к содержимому, aria)", 'class="skip"' in html and "aria-label" in html and ":focus-visible" in css)
    check("иконки Lucide с лицензией, без сети", "ISC" in icons and "http" not in icons.replace("https://lucide.dev", ""))
    check("окно Джарвиса открывает новое пространство, классическое доступно",
          'else "v4"' in (ROOT / "app_window.py").read_text(encoding="utf-8") and "/static/v2/index.html" in html)
    # сфера-мозг в новом окне и функции классического окна
    orb = (v4 / "orb.js").read_text(encoding="utf-8")
    neural = (ROOT / "web" / "jarvis_neural_core.html").read_text(encoding="utf-8")
    check("сфера: блок сферы стоит вне перерисовки страницы", 'id="orbZone"' in html and 'id="pageBody"' in html
          and '$("#pageBody")' in js and html.index('id="orbZone"') < html.index('id="pageBody"'))
    check("сфера: подключены orb.js и лёгкая сфера классического окна", "orb.js" in html and "../v2/sphere.js" in html)
    check("сфера: 3D-мозг, лёгкая или выкл, число нейронов", all(x in orb for x in ('"brain"', '"light"', '"off"', "/neural?embed=1&neurons=")))
    check("сфера: клик — слушать, двойной клик — мини-режим", '"dblclick"' in orb and "hooks.listen" in orb and 'id="miniHud"' in html)
    check("сфера: голос, путь команды и игра доходят до сферы", all(x in js for x in ('case "level"', 'case "game"', 'JVOrb?.say("user"', 'JVOrb?.say("reply"')))
    check("сфера: не рисуется вне главной/ассистента, в мини-режиме, в игре и в фоне",
          'jv: "pause"' in orb and "document.hidden" in orb and "O.game" in orb and "m.jv === 'pause'" in neural
          and "if (pauseState.on) { pauseState.stopped = true; return; }" in neural)
    check("мозг: больше нейронов (по умолчанию 2800, максимум 4200)", "|| 2))" in neural and "Math.round(1180 * NEURONS)" in neural
          and "Math.round(220 * NEURONS)" in neural and "Math.round(3000 * NEURONS)" in neural)
    vend = ROOT / "web" / "vendor" / "three"
    check("мозг: three.js лежит в проекте — интернет не нужен", "unpkg.com" not in neural and "/static/vendor/three/build/three.module.js" in neural
          and all((vend / f).exists() for f in ("build/three.module.js", "examples/jsm/controls/OrbitControls.js",
                                                  "examples/jsm/postprocessing/UnrealBloomPass.js", "examples/jsm/postprocessing/OutputPass.js",
                                                  "examples/jsm/shaders/OutputShader.js"))
          and "SPDX-License-Identifier: MIT" in (vend / "build/three.module.js").read_text(encoding="utf-8")[:300])
    check("настройки: выбор сферы и числа нейронов", 'data-orb="mode"' in js and 'data-orb="neurons"' in js)
    # подключения: ссылки, куда вставить ключ, безопасность ввода
    check("подключения: страница и ссылки на ключи всех провайдеров", "connect: {" in js and "async connect()" in js
          and all(u in js for u in ("https://console.groq.com/keys", "https://aistudio.google.com/apikey", "https://console.anthropic.com/settings/keys",
                                     "https://platform.openai.com/api-keys", "https://platform.deepseek.com/api_keys", "https://t.me/BotFather",
                                     "https://my.telegram.org/apps", "https://calendar.google.com/calendar/r/settings")))
    import cloud
    check("подключения: есть карточка для каждого ИИ-провайдера Джарвиса", all(f'["{k}", ' in js for k in ("groq", "gemini", *cloud.EXTRA)))
    check("подключения: ключи — в /api/keys, поля скрытые, ссылки в новой вкладке", '"/api/keys", "POST"' in js and 'type="password" autocomplete="off"' in js
          and 'target="_blank" rel="noopener"' in js and "/api/connections/calendar_add" in js and "/api/connections/telegram_signin" in js)
    import notify_win
    calls = []

    class R:
        returncode = 0
    with mock.patch.object(notify_win.subprocess, "run", lambda *a, **k: (calls.append((a, k)), R())[1]), \
            mock.patch.object(notify_win.sys, "platform", "win32"):
        ok = notify_win.toast("Заголовок", "текст $(rm -rf) `x`")
    check("уведомление Windows: текст только в переменных окружения", ok and calls
          and "$(rm" not in " ".join(calls[0][0][0]) and calls[0][1]["env"]["JV_TEXT"].startswith("текст"))


if __name__ == "__main__":
    sys.exit(main())
