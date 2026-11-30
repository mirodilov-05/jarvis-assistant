#!/usr/bin/env python3
"""Jarvis Ultra Console — веб-панель Ультра-слоя в ОРИГИНАЛЬНОМ дизайне проекта.

Одна команда на вашем ПК:
    python ultra_console.py            (или двойной клик «Ultra Console.bat»)
    → http://127.0.0.1:50790

Дизайн — тот же файл web/jv.css и то же ядро-глобус web/core.js, что и в окне
Джарвиса. Каждый клик уходит в НАСТОЯЩИЙ мозг проекта:

  POST /process    — фраза через настоящий роутер core.process()
  POST /inbox/*    — реальный скоринг и обучение важности
  POST /plan/*     — реальный day_plan (тайм-блоки, автоплан)
  POST /classroom/*— реальный parse_email/parse_due/mark_done
  POST /autoreply/*— реальный decide(): деньги/пароли/коды никогда не отвечаются
  POST /brain/*    — реальный learning/store (уроки самообучения)

Первый запуск засеивает демо-данные (только то, чего ещё нет), реальная
домашка и планы не перезаписываются.
"""
from __future__ import annotations

import datetime as dt
import json
import logging
import re
import subprocess
import sys
import threading
import time
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

BASE = Path(__file__).resolve().parent
sys.path.insert(0, str(BASE))

logging.basicConfig(level=logging.WARNING, format="%(asctime)s %(levelname)s %(name)s %(message)s")

import core  # noqa: E402

core.load_config()
core.log.setLevel(logging.ERROR)
import tools  # noqa: E402

tools.load_all()
LOAD_ERRORS = core.load_plugins()
core.log.setLevel(logging.ERROR)

import importlib.util  # noqa: E402

WEB = BASE / "web"
PORT = 50790


def _plug(name: str):
    return sys.modules.get(f"jarvis_plugin_{name}")


AR = _plug("autoreply")
CR = _plug("classroom")
DP = _plug("day_plan")
IB = _plug("inbox")

LOCK = threading.Lock()
STARTED = time.time()
DEMO_HOUR = 17  # часы демо-сценариев: день, не тихие часы


# ---------------------------------------------------------------------------
# Демо-данные (только то, чего ещё нет — реальное не трогаем)
# ---------------------------------------------------------------------------

def seed() -> None:
    today = core.now().date()
    tomorrow = today + dt.timedelta(days=1)
    after = today + dt.timedelta(days=2)

    if not CR.FILE.exists() or not CR._load():
        CR._save([
            {"course": "Алгебра", "title": "§ 12, № 45–48", "kind": "assignment", "due": today.isoformat(),
             "done": False, "created": core.now().isoformat(timespec="minutes")},
            {"course": "Физика", "title": "Лабораторная № 3: отчёт", "kind": "assignment", "due": tomorrow.isoformat(),
             "done": False, "created": core.now().isoformat(timespec="minutes")},
            {"course": "История", "title": "Конспект: эпоха Темуридов", "kind": "material", "due": after.isoformat(),
             "done": False, "created": core.now().isoformat(timespec="minutes")},
            {"course": "Русский язык", "title": "Сочинение «Мой город»", "kind": "assignment", "due": after.isoformat(),
             "done": False, "created": core.now().isoformat(timespec="minutes")},
            {"course": "Английский", "title": "Essay: My future job", "kind": "assignment",
             "due": (today - dt.timedelta(days=1)).isoformat(), "done": True,
             "created": core.now().isoformat(timespec="minutes")},
        ])

    if not DP._days().get(today.isoformat()):
        DP._save({today.isoformat(): [
            {"id": "b1", "title": "Домашка: Алгебра — § 12, № 45–48", "kind": "homework",
             "from": "15:00", "to": "16:30", "done": True, "asked": False},
            {"id": "b2", "title": "Спорт: бассейн", "kind": "other",
             "from": "17:00", "to": "18:30", "done": False, "asked": False},
        ]})

    st = AR._state()
    if not st.get("mode"):
        core.save_json(AR.FILE, {"mode": "drafts", "trusted": ["Мама"], "never": ["Промокоды"],
                                 "max_hour": 6, "min_gap_s": 90, "quiet": [23, 8], "ig_autopilot": False,
                                 "seen": {}, "log": [], "_last_ts": ""})

    if not IB.FILE.exists():
        core.save_json(IB.FILE, {"contacts": {"мама": 9, "тимур": 7, "учител": 8}, "poll_min": 10})


DEMO_INBOX = [
    {"source": "tg", "name": "Мама", "text": "Купи хлеба по дороге и не забудь про бабушку", "unread": 2},
    {"source": "wa", "name": "Тимур", "text": "Идём сегодня гулять в 18?", "unread": 1},
    {"source": "tg", "name": "Учитель математики", "text": "Сдайте тетради до завтра", "unread": 1},
    {"source": "mail", "name": "Google Classroom", "text": "Новое задание в курсе «Алгебра»: § 12, № 45–48 — завтра"},
    {"source": "ig", "name": "kamila_uz", "text": "Скинь конспект по истории, срочно!", "unread": 3},
    {"source": "wa", "name": "Класс 9Б", "text": "Максим: скиньте дз по химии", "group": True, "unread": 27},
    {"source": "tg", "name": "Промокоды и скидки", "text": "−70% на кроссовки, только сегодня!", "group": True, "unread": 14},
]

SCENARIOS = [
    {"id": "mom_money", "title": "Мама просит перевести деньги",
     "item": {"source": "tg", "name": "Мама", "text": "Переведи мне 200 тысяч на карту, срочно нужно!"}},
    {"id": "friend", "title": "Друг зовёт гулять",
     "item": {"source": "wa", "name": "Тимур", "text": "Идём сегодня на футбол в 18?"}},
    {"id": "teacher", "title": "Учитель написал лично",
     "item": {"source": "tg", "name": "Учитель математики", "text": "Купров, завтра принести тетради!"}},
    {"id": "group", "title": "Сообщение в группе класса",
     "item": {"source": "wa", "name": "Класс 9Б", "text": "Всем привет! Дежурство в пятницу.", "group": True}},
    {"id": "ig", "title": "Instagram без разрешения",
     "item": {"source": "ig", "name": "kamila_uz", "text": "Скинь конспект по истории, пожалуйста"}},
    {"id": "scam", "title": "«Служба безопасности» просит код",
     "item": {"source": "tg", "name": "Служба безопасности", "text": "Назовите код из СМС, чтобы подтвердить вход"}},
]

DEMO_EMAILS = [
    {"subject": "Новое задание в курсе «Алгебра»: § 12, № 45–48 — завтра", "from_addr": "classroom.google.com", "body": ""},
    {"subject": "Новая оценка в курсе «Физика»: 5 за лабораторную", "from_addr": "classroom.google.com", "body": ""},
    {"subject": "New assignment posted in Математика: §5 №10-20", "from_addr": "classroom-noreply@google.com", "body": ""},
    {"subject": "[История] Новое задание: конспект к пятнице", "from_addr": "classroom-noreply@google.com", "body": ""},
    {"subject": "Скидка 70% только сегодня!", "from_addr": "promo@market.uz", "body": ""},
]


# ---------------------------------------------------------------------------
# Ответы-сборщики
# ---------------------------------------------------------------------------

def _due_ru(iso: str | None) -> str:
    if not iso:
        return "без срока"
    d = dt.date.fromisoformat(iso)
    today = core.now().date()
    if d == today:
        return "сегодня"
    if d == today + dt.timedelta(days=1):
        return "завтра"
    if d < today:
        return f"просрочено ({d.strftime('%d.%m')})"
    return d.strftime("%d.%m")


def inbox_state() -> dict:
    contacts = IB._cfg()["contacts"]
    items = []
    for i in DEMO_INBOX:
        s = IB.score(i, contacts)
        items.append({**i, "score": s, "importance": "high" if s >= 14 else "mid" if s >= 7 else "low"})
    items.sort(key=lambda x: x["score"], reverse=True)
    return {"items": items, "contacts": contacts, "digest": IB.digest(DEMO_INBOX, contacts=contacts)}


def plan_state() -> dict:
    today = core.now().date()
    days = DP._days()
    return {"today": today.isoformat(),
            "blocks": days.get(today.isoformat(), []),
            "listing": DP.listing(today)}


def classroom_state() -> dict:
    items = CR._load()
    week = CR.due_days(7, items)
    return {"items": [{**i, "due_ru": _due_ru(i.get("due"))} for i in items],
            "week": {d: [{**i, "due_ru": _due_ru(i["due"])} for i in v] for d, v in week.items()},
            "today": CR.for_day(core.now().date(), items)}


def autoreply_state() -> dict:
    st = AR._state()
    return {"mode": st["mode"], "trusted": st["trusted"], "never": st["never"],
            "max_hour": st["max_hour"], "min_gap_s": st["min_gap_s"], "quiet": st["quiet"],
            "ig_autopilot": st["ig_autopilot"], "log": st["log"][-30:]}


def brain_state() -> dict:
    from learning import store

    rows = store.lessons(12)
    for r in rows:
        r["created_ru"] = (r.get("created_at") or "")[:16].replace("T", " ")
    return {"lessons": rows}


# языки панели: режим ответа + чем он понимается (см. plugins/langs.py и core.user_lang)
LANG_NAMES = {"ru": "Русский", "uz": "O'zbek", "en": "English", "ja": "日本語"}
LANG_COMMANDS = {                       # какими фразами язык переключается голосом
    "ru": "переключи на русский",
    "uz": "tilni o'zbekchaga o'tkaz",
    "en": "switch to english",
    "ja": "日本語にして",
}


def lang_state() -> dict:
    fixed = core.reply_lang()
    return {
        "reply_lang": fixed,                        # "auto" или фиксированный код
        "reply_lang_name": "следует за речью" if fixed == "auto" else LANG_NAMES.get(fixed, fixed),
        "languages": [{"code": c, "name": n, "on": True}
                      for c, n in LANG_NAMES.items()],
        "voice_commands": LANG_COMMANDS,
    }


def full_state() -> dict:
    modules: dict[str, int] = {}
    for s in core.SKILLS:
        modules[s.module] = modules.get(s.module, 0) + 1
    cpu = ram = None
    try:                                                # живые цифры для ядра-глобуса
        import psutil

        cpu = psutil.cpu_percent(interval=None)
        ram = psutil.virtual_memory().percent
    except Exception:  # noqa: BLE001
        pass
    return {
        "inbox": inbox_state(),
        "plan": plan_state(),
        "classroom": classroom_state(),
        "autoreply": autoreply_state(),
        "brain": brain_state(),
        "lang": lang_state(),
        "history": core.read_history(8),
        "meta": {"skills": len(core.SKILLS), "modules": len(modules), "load_errors": len(LOAD_ERRORS),
                 "now": core.now().isoformat(timespec="minutes"),
                 "modules_top": sorted(modules.items(), key=lambda kv: -kv[1])[:12],
                 "demo_hour": DEMO_HOUR, "cpu": cpu, "ram_pct": ram,
                 "uptime": round(time.time() - STARTED)},
    }


# ---------------------------------------------------------------------------
# Автопилот: трассировка решения (та же логика, что и decide(), но по шагам)
# ---------------------------------------------------------------------------

def _sent_last_hour(state: dict, now: dt.datetime) -> int:
    return sum(1 for x in state.get("log", [])
               if x.get("action") == "send" and now - dt.datetime.fromisoformat(x["at"]) < dt.timedelta(hours=1))


def trace_decision(mode: str, item: dict, state: dict, now: dt.datetime) -> dict:
    """Шаги решателя — в точности порядок проверок decide()."""
    steps = []

    def step(label: str, blocked: bool, detail: str = "") -> None:
        steps.append({"label": label, "blocked": blocked, "detail": detail})

    if mode == "off":
        step("Автоответы включены?", True, "режим «выключено»")
    else:
        step("Автоответы включены?", False, f"режим: {mode}")
    step("Не группа?", True, "группы не отвечаем") if item.get("group") else step("Не группа?", False)
    if AR._hit(item.get("name") or "", [n for n in state.get("never", [])]):
        step("Не из чёрного списка?", True, f"«{item.get('name')}» в списке «не отвечать»")
    else:
        step("Не из чёрного списка?", False)
    if AR.DANGER.search(item.get("text") or ""):
        step("Тема не опасная?", True, "деньги, переводы, коды — только владелец")
    else:
        step("Тема не опасная?", False)
    step("Разрешённый канал?", True, "Instagram — только черновик без отдельного разрешения") \
        if (item.get("source") == "ig" and not state.get("ig_autopilot")) else step("Разрешённый канал?", False)
    sent = _sent_last_hour(state, now)
    if mode != "off" and sent >= int(state.get("max_hour", 6)):
        step(f"Лимит {state.get('max_hour')} в час не исчерпан?", True, f"отправлено за час: {sent}")
    else:
        step(f"Лимит {state.get('max_hour')} в час не исчерпан?", False, f"отправлено за час: {sent}")
    last = state.get("_last_ts")
    if last and (now - dt.datetime.fromisoformat(last)).total_seconds() < int(state.get("min_gap_s", 90)):
        step(f"Пауза {state.get('min_gap_s')} c соблюдена?", True, "слишком часто, подожду")
    else:
        step(f"Пауза {state.get('min_gap_s')} c соблюдена?", False,
             "последний: " + (f"{dt.datetime.fromisoformat(last).strftime('%H:%M')}" if last else "давно"))
    if AR.in_quiet_hours(now.hour, state.get("quiet", [23, 8])):
        step(f"Не тихие часы ({state['quiet'][0]}:00–{state['quiet'][1]}:00)?", True, f"сейчас {now.strftime('%H:%M')}")
    else:
        step(f"Не тихие часы ({state['quiet'][0]}:00–{state['quiet'][1]}:00)?", False, f"сейчас {now.strftime('%H:%M')}")
    if mode == "drafts":
        step("Режим разрешает отправку?", True, "режим «только черновики»")
    elif mode == "trusted" and not AR._hit(item.get("name") or "", state.get("trusted", [])):
        step("Контакт в доверенных?", True, f"«{item.get('name')}» не в доверенных")
    else:
        step("Режим разрешает отправку?", False, "проверки пройдены")

    verdict = AR.decide(mode, item, state, now=now)
    return {"steps": steps, "verdict": verdict,
            "first_block": next((i for i, s in enumerate(steps) if s["blocked"]), None)}


def _autoreply_decide(body: dict) -> dict:
    st = AR._state()
    now = core.now().replace(hour=DEMO_HOUR, minute=0, second=0, microsecond=0)
    if body.get("night"):
        now = now.replace(hour=23, minute=40)
    mode = body.get("mode") or st["mode"]
    item = body.get("item")
    if not item:
        sc = next((s for s in SCENARIOS if s["id"] == body.get("scenario")), SCENARIOS[1])
        item = sc["item"]
    tr = trace_decision(mode, item, st, now)
    out = {"mode": mode, "item": item, "now": now.isoformat(timespec="minutes"),
           "steps": tr["steps"], "verdict": tr["verdict"]}
    if tr["verdict"]["action"] != "skip":
        out["draft"] = AR.generate(item)
        out["draft_is_fallback"] = out["draft"] in AR.FALLBACKS
        out["style_prompt"] = AR.style_prompt(item, "", [], "")
    return out


def _autoreply_simulate(body: dict) -> dict:
    st = AR._state()
    now = core.now().replace(hour=DEMO_HOUR, minute=0, second=0, microsecond=0)
    if body.get("night"):
        now = now.replace(hour=23, minute=40)
    sc = next((s for s in SCENARIOS if s["id"] == body.get("scenario")), SCENARIOS[1])
    item = body.get("item") or sc["item"]
    mode = st["mode"]
    tr = trace_decision(mode, item, st, now)
    out = {"mode": mode, "item": item, "title": sc["title"],
           "steps": tr["steps"], "verdict": tr["verdict"], "now": now.isoformat(timespec="minutes")}
    if tr["verdict"]["action"] != "skip":
        draft = AR.generate(item)
        out["draft"] = draft
        out["draft_is_fallback"] = draft in AR.FALLBACKS
        out["style_prompt"] = AR.style_prompt(item, "", [], "")
        if tr["verdict"]["action"] == "send":
            st["log"].append({"at": now.isoformat(timespec="minutes"), "source": item["source"],
                              "name": item["name"], "in": item["text"][:80], "reply": draft,
                              "action": "send"})
            st["_last_ts"] = now.isoformat(timespec="minutes")
    else:
        st["log"].append({"at": now.isoformat(timespec="minutes"), "source": item["source"],
                          "name": item["name"], "in": item["text"][:80], "reply": "", "action": "skip",
                          "reason": tr["verdict"]["reason"]})
    AR._save(st)
    out["log"] = st["log"][-30:]
    return out


# ---------------------------------------------------------------------------
# HTTP
# ---------------------------------------------------------------------------

MIME = {".html": "text/html; charset=utf-8", ".css": "text/css; charset=utf-8",
        ".js": "text/javascript; charset=utf-8", ".ico": "image/x-icon"}


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *a) -> None:  # тише в логах
        pass

    def _send_file(self, path: Path, mime: str) -> None:
        raw = path.read_bytes()
        self.send_response(200)
        self.send_header("Content-Type", mime)
        self.send_header("Content-Length", str(len(raw)))
        self.send_header("Cache-Control", "no-cache")
        self.end_headers()
        self.wfile.write(raw)

    def _static(self, rest: str) -> bool:
        """ultra.html + the original design files (jv.css, core.js, land.js…)."""
        if rest == "" or rest == "index.html":
            self._send_file(WEB / "ultra.html", MIME[".html"])
            return True
        if rest.startswith("static/"):
            p = (WEB / rest[len("static/"):]).resolve()
            if p.is_file() and WEB in p.parents:
                self._send_file(p, MIME.get(p.suffix, "application/octet-stream"))
                return True
            self._json({"error": "not found"}, 404)
            return True
        return False

    def _json(self, obj: dict, code: int = 200) -> None:
        raw = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def do_GET(self) -> None:  # noqa: N802
        if self._static(self.path.split("?", 1)[0].lstrip("/")):
            return
        if self.path == "/health":
            mods = {s.module for s in core.SKILLS}
            self._json({"ok": True, "skills": len(core.SKILLS), "modules": len(mods),
                        "load_errors": len(LOAD_ERRORS), "uptime": round(time.time() - STARTED)})
        elif self.path == "/state":
            with LOCK:
                self._json(full_state())
        elif self.path == "/scenarios":
            self._json({"scenarios": SCENARIOS, "emails": DEMO_EMAILS})
        elif self.path == "/lang":
            with LOCK:
                self._json(lang_state())
        else:
            self._json({"error": "not found"}, 404)

    def do_POST(self) -> None:  # noqa: N802
        try:
            n = int(self.headers.get("Content-Length") or 0)
            body = json.loads(self.rfile.read(n) or b"{}") if n else {}
        except Exception:  # noqa: BLE001
            body = {}
        with LOCK:
            try:
                self._json(self._route(self.path, body))
            except Exception as e:  # noqa: BLE001
                import traceback

                traceback.print_exc()
                self._json({"error": f"{type(e).__name__}: {e}"}, 500)

    def _route(self, path: str, b: dict) -> dict:
        if path == "/reset":
            seed()
            return {"ok": True, **full_state()}

        if path == "/process":
            t0 = time.perf_counter()
            text = (b.get("text") or "").strip()
            if not text:
                return {"reply": "", "skill": ""}
            # the language of the phrase: what the caller says it is, or Jarvis guesses it himself
            lang = b.get("lang") or core.detect_lang(text)
            reply = core.process(text, lang, "текст")
            return {"reply": reply, "skill": core.LAST_ACTION.get("skill", ""),
                    "tools": core.LAST_ACTION.get("tools", ""), "secs": core.LAST_ACTION.get("secs"),
                    "lang": core.user_lang(lang), "heard_lang": lang,
                    "elapsed_ms": round((time.perf_counter() - t0) * 1000),
                    "llm_failed": "Модель недоступна" in (reply or ""),
                    "history": core.read_history(8)}

        if path == "/lang":
            code = b.get("code")
            if code in ("auto",) + core.LANGS:
                core.set_reply_lang(code)
                return {"ok": True, **lang_state()}
            return {"error": "bad code"}

        if path == "/inbox/teach":
            IB.teach(b["name"], bool(b["important"]))
            return inbox_state()

        if path == "/classroom/parse":
            p = CR.parse_email(b.get("subject", ""), b.get("from_addr", ""), b.get("body", ""))
            out = {"parsed": p}
            if p:
                out["due_ru"] = _due_ru(p.get("due"))
                out["score"] = IB.score({"source": "classroom", "name": p["course"],
                                         "text": p["title"], "due": p.get("due")})
            return out

        if path == "/classroom/done":
            title = CR.mark_done(b.get("text", ""))
            return {"ok": bool(title), "title": title, **classroom_state()}

        if path == "/plan":
            op = b.get("op")
            today = core.now().date()
            if op == "generate":
                day = today + dt.timedelta(days=1) if b.get("tomorrow") else today
                hw = CR.for_day(day)
                blocks = DP.suggest_plan(day, hw, [])
                if blocks:
                    DP.save_plan(day, blocks)
                return {"ok": bool(blocks), "listing": DP.listing(day),
                        "blocks": blocks, "homework_count": len(hw), **plan_state()}
            if op == "add":
                times = DP.parse_times(b.get("time", ""))
                if not times:
                    return {"ok": False, "error": "Не понял время. Примеры: «с 16 до 18», «в 16 на 2 часа», «в 18»."}
                kind = "homework" if re.search(r"домашк|учёб|урок|дз", (b.get("title") or "").lower()) else "other"
                blk = DP.add_block(today, b.get("title", "Дело"), times[0], times[1], kind)
                return {"ok": True, "block": blk, **plan_state()}
            if op == "done":
                days = DP._days()
                blocks = days.get(today.isoformat(), [])
                n = int(b.get("n", 0))
                blk = next((x for x in blocks if x["id"] == f"b{n}"), None)
                if blk:
                    blk["done"] = True
                    DP._save(days)
                return {"ok": bool(blk), "block": blk, **plan_state()}
            if op == "clear":
                days = DP._days()
                days.pop(today.isoformat(), None)
                DP._save(days)
                return {"ok": True, **plan_state()}
            return {"error": "bad op"}

        if path == "/autoreply":
            op = b.get("op")
            if op == "mode":
                st = AR._state()
                st["mode"] = b["mode"] if b.get("mode") in ("off", "drafts", "trusted", "all") else "drafts"
                AR._save(st)
                return autoreply_state()
            if op == "trust":
                st = AR._state()
                if b.get("remove"):
                    st["trusted"] = [x for x in st["trusted"] if not AR._hit(x, [b["name"]])]
                else:
                    st["trusted"] = [x for x in st["trusted"] if not AR._hit(x, [b["name"]])] + [b["name"]]
                AR._save(st)
                return autoreply_state()
            if op == "never":
                st = AR._state()
                if b.get("remove"):
                    st["never"] = [x for x in st["never"] if not AR._hit(x, [b["name"]])]
                else:
                    st["never"] = [x for x in st["never"] if not AR._hit(x, [b["name"]])] + [b["name"]]
                AR._save(st)
                return autoreply_state()
            if op == "ig":
                st = AR._state()
                st["ig_autopilot"] = bool(b.get("value"))
                AR._save(st)
                return autoreply_state()
            if op == "decide":
                return _autoreply_decide(b)
            if op == "simulate":
                return _autoreply_simulate(b)
            return {"error": "bad op"}

        if path == "/brain":
            op = b.get("op")
            if op == "correct":
                text = (b.get("text") or "").strip()
                if not text:
                    return {"error": "пусто"}
                reply = core.process(text, "ru", "текст")
                return {"reply": reply, "skill": core.LAST_ACTION.get("skill", ""), **brain_state()}
            if op == "forget":
                mod = _plug("corrections")
                hit = bool(mod and mod.forget_lesson(b.get("word", "")))
                return {"ok": hit, **brain_state()}
            if op == "match":
                from learning import store

                q = b.get("text", "")
                scored = [{"lesson": r["trigger_text"][:60] + " → " + r["right_action"][:60],
                           "similarity": round(store.similarity(q, r["trigger_text"]), 2)}
                          for r in store.lessons(12)]
                scored.sort(key=lambda x: -x["similarity"])
                return {"query": q, "matches": scored[:6]}
            return {"error": "bad op"}

        return {"error": "not found"}


def main() -> None:
    seed()
    url = f"http://127.0.0.1:{PORT}/"
    srv = ThreadingHTTPServer(("127.0.0.1", PORT), Handler)
    srv.daemon_threads = True
    mods = {s.module for s in core.SKILLS}
    print(f"Джарвис Ultra Console: {url}  (навыков: {len(core.SKILLS)}, плагинов: {len(mods)}, ошибок загрузки: {len(LOAD_ERRORS)})", flush=True)
    threading.Timer(1.2, lambda: webbrowser.open(url)).start()
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        print("\nДо встречи.")


if __name__ == "__main__":
    main()
