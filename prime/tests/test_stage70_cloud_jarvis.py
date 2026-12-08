"""Stage 70: облачный Джарвис в Telegram — работает 24/7, даже когда ноутбук выключен, и помнит всё.

* мозг: заметки, дела, напоминания, факты, время — правилами без ИИ; команды для ПК — в очередь ноутбуку; запрещённое — отказ;
* ИИ отвечает с памятью (факты, дела, история) и сам сохраняет то, о чём просили; битые действия ИИ не сохраняются;
* напоминания приходят в Telegram в срок; «каждый день» — переносится на завтра;
* Telegram-бот: только владелец, голосовые -> текст, повтор обновления не выполняется дважды;
* Mini App: вход только по подписи Telegram владельца (или ADMIN_TOKEN), правка дел/заметок, «Да / Нет»;
* синхронизация с ноутбуком: заметки, дела, напоминания, факты и история едут в обе стороны, удаления тоже.

Ноутбук — в песочнице skill_sweep: реальные файлы, сеть и потоки не трогаются.
"""
import asyncio
import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "prime" / "tests"))

from aiohttp.test_utils import TestClient, TestServer  # noqa: E402

from cloud_core import server as cs  # noqa: E402
from cloud_core.brain import Brain, Clock  # noqa: E402
from cloud_core.memory import Memory  # noqa: E402
from cloud_core.webapp import MiniApp, check_init_data, sign_init_data  # noqa: E402

FAILS: list[str] = []
ADMIN, NODE, BOT, OWNER = "admin-token-0123456789", "node-token-0123456789", "123:bot-token", 42


def check(name, ok, detail=""):
    print(("OK   " if ok else "FAIL ") + name + (f" — {detail}" if detail and not ok else ""), flush=True)
    if not ok:
        FAILS.append(name)


class T:
    def __init__(self, t=1_800_000_000.0):
        self.t = t

    def __call__(self):
        return self.t


class FakeLLM:
    def __init__(self, answer):
        self.answer, self.seen = answer, []

    async def chat(self, messages, json_mode=False, max_tokens=500, timeout=20.0):
        self.seen.append(messages)
        return {"ok": True, "text": json.dumps(self.answer, ensure_ascii=False), "provider": "fake"}


def build(llm=None, clock=None):
    clock = clock or T()
    store = cs.Store(":memory:", clock=clock)
    brain = Brain(Memory(store.db, store.lock, clock), store, llm, Clock("Asia/Tashkent", clock))
    core = cs.CloudCore(store, ADMIN, NODE, brain=brain, llm=llm)
    core.miniapp = MiniApp(core, BOT, OWNER)
    return store, brain, core


def run(c):
    return asyncio.run(c)


def drive(c):
    """В песочнице нет сокетов, а без них не создать цикл asyncio: корутину без реального ожидания доводим сами."""
    try:
        c.send(None)
    except StopIteration as e:
        return e.value
    raise RuntimeError("корутина ждёт ввода-вывода")


def test_brain_rules():
    store, b, _ = build()
    say = lambda t: run(b.handle(t))["text"]  # noqa: E731
    check("заметка", "Купить молоко" in say("Запиши купить молоко") and b.m.list("notes")[0]["text"] == "Купить молоко")
    check("факт о хозяине — в память, не в заметки", "работаю" in say("запомни, что я работаю программистом")
          and len(b.m.list("facts")) == 1 and len(b.m.list("notes")) == 1)
    check("«что ты знаешь обо мне»", "программистом" in say("что ты знаешь обо мне"))
    r = say("добавь дело сдать отчёт завтра в 10")
    t = b.m.list("todos")[0]
    check("дело со сроком", "Сдать отчет" in r and t["due"] > b.clock.now(), r)
    check("дело сделано", "Сдать отчет" in say("сделал отчёт") and b.m.list("todos")[0]["done"] == 1)
    r = say("напомни через 10 минут выключить чайник")
    rem = b.m.list("reminders")[0]
    check("напоминание через 10 минут", abs(rem["at"] - (b.clock.now() + 600)) < 1 and rem["text"] == "Выключить чайник", r)
    r = say("Напомни завтра в 9 утра позвонить Алишеру")
    check("имя сохраняет регистр", "Позвонить Алишеру" in r, r)
    check("время по Ташкенту", "09:00" in r, r)
    check("удалить заметку", "Удалил" in say("удали заметку про молоко") and not b.m.list("notes"))
    r = say("переведи 100 долларов маме")
    check("деньги — отказ", r.startswith("Запрещено") and not store.tasks())
    r = run(b.handle("открой хром", idem="tg:1"))
    run(b.handle("открой хром", idem="tg:1"))
    check("команда для ПК — в очередь ноутбуку, без дубля", len(store.tasks()) == 1 and "выключен" in r["text"])
    check("без ИИ — честный ответ", "не подключён" in say("как дела?"))
    check("всё сказанное — в истории", len(b.m.history(100)) >= 20)


def test_ai_with_memory():
    llm = FakeLLM({"reply": "Записал и напомню.", "save": [
        {"type": "reminder", "text": "Тренировка", "at": "2027-01-15 18:00"},
        {"type": "fact", "text": "Хозяин учит японский"},
        {"type": "reminder", "text": "битое", "at": "вчера"},
        {"type": "note", "text": ""}, "мусор"]})
    _, b, _ = build(llm)
    b.m.add("facts", "Я работаю программистом")
    out = run(b.handle("в пятницу в шесть вечера тренировка, и да, я учу японский"))
    sys_prompt = llm.seen[0][0]["content"]
    check("ИИ видит факты о хозяине", "программистом" in sys_prompt)
    check("ИИ сохранил напоминание и факт", [r["text"] for r in b.m.list("reminders")] == ["Тренировка"]
          and len(b.m.list("facts")) == 2, str(out))
    check("битые действия ИИ не сохранены", not b.m.list("notes") and len(b.m.list("reminders")) == 1)
    check("ответ помечен как ответ ИИ", out["who"] == "ai" and "⏰" in out["text"])


def test_reminders_fire_and_repeat():
    clock = T()
    store, b, core = build(clock=clock)
    sent = []

    async def call(method, **p):
        sent.append((method, p))
        return {"ok": True, "result": []}
    core.telegram = cs.TelegramBridge(store, BOT, OWNER, call=call, brain=b)
    run(b.handle("напомни через 5 минут чайник"))
    run(b.handle("напомни в 18:30 про тренировку каждый день"))
    run(core.tick())
    check("рано — не напоминает", core.telegram.outbox.empty())
    clock.t += 301
    run(core.tick())
    run(core.telegram.flush())
    check("в срок напоминание пришло в Telegram", any("Чайник" in p.get("text", "") for _, p in sent), str(sent))
    check("сработавшее больше не ждёт", [r["text"] for r in b.m.list("reminders")] != [] and
          all("Чайник" != r["text"] for r in b.m.list("reminders")))
    rep = b.m.list("reminders")[0]
    clock.t = rep["at"] + 5
    run(core.tick())
    check("ежедневное переносится на завтра", b.m.list("reminders")[0]["at"] == rep["at"] + 86400)


def test_telegram_bot():
    store, b, _ = build()
    sent = []

    async def call(method, **p):
        sent.append((method, p))
        return {"ok": True, "result": {"file_path": "v.ogg"}}

    async def transcribe(data, name):
        return "запиши голосовая заметка"

    async def download(fid):
        return b"OggS"
    tg = cs.TelegramBridge(store, BOT, OWNER, call=call, brain=b, public_url="https://jarvis.example.com",
                           transcribe=transcribe, download=download)
    run(tg.handle({"update_id": 1, "message": {"message_id": 1, "from": {"id": 999}, "text": "мои дела"}}))
    check("чужим не отвечает", not sent)
    run(tg.handle({"update_id": 2, "message": {"message_id": 2, "from": {"id": OWNER}, "text": "/start"}}))
    kb = sent[-1][1].get("reply_markup", {})
    check("/start — кнопка окна Mini App", kb.get("inline_keyboard", [[{}]])[0][0].get("web_app", {}).get("url") == "https://jarvis.example.com/app")
    run(tg.handle({"update_id": 3, "message": {"message_id": 3, "from": {"id": OWNER}, "voice": {"file_id": "x"}}}))
    check("голосовое распознано и выполнено", b.m.list("notes") and b.m.list("notes")[0]["text"] == "Голосовая заметка"
          and any("🎙" in p.get("text", "") for _, p in sent))
    run(tg.handle({"update_id": 4, "message": {"message_id": 4, "from": {"id": OWNER}, "text": "запиши раз"}}))
    run(tg.handle({"update_id": 4, "message": {"message_id": 4, "from": {"id": OWNER}, "text": "запиши раз"}}))
    check("повтор обновления не выполняется дважды", len(b.m.list("notes")) == 2)
    run(tg.handle({"update_id": 5, "message": {"message_id": 5, "from": {"id": OWNER}, "text": "/todo"}}))
    check("/todo — список дел", "дел" in sent[-1][1]["text"].lower())
    tg2 = cs.TelegramBridge(store, BOT, OWNER, call=call, brain=b, public_url="http://insecure")
    check("без https кнопки окна нет", tg2.app_button() is None)


def test_init_data():
    user = json.dumps({"id": OWNER, "first_name": "M"})
    now = time.time()
    good = sign_init_data({"auth_date": str(int(now)), "user": user, "query_id": "q"}, BOT)
    check("подпись Telegram владельца принята", check_init_data(good, BOT, OWNER, now) is not None)
    check("чужой бот — нет", check_init_data(good, "999:other", OWNER, now) is None)
    check("подделка — нет", check_init_data(good.replace("q", "z"), BOT, OWNER, now) is None)
    other = sign_init_data({"auth_date": str(int(now)), "user": json.dumps({"id": 7})}, BOT)
    check("чужой пользователь — нет", check_init_data(other, BOT, OWNER, now) is None)
    old = sign_init_data({"auth_date": str(int(now - 8 * 86400)), "user": user}, BOT)
    check("старая подпись — нет", check_init_data(old, BOT, OWNER, now) is None)


def test_mini_app_api():
    store, b, core = build(clock=T(time.time()))

    async def go():
        c = TestClient(TestServer(core.app()))
        await c.start_server()
        try:
            r = await c.get("/api/app/state")
            check("окно без подписи закрыто", r.status == 401)
            init = sign_init_data({"auth_date": str(int(time.time())), "user": json.dumps({"id": OWNER})}, BOT)
            h = {"X-Tg-Init": init}
            r = await c.post("/api/app/say", json={"text": "добавь дело купить подарок"}, headers=h)
            check("фраза из окна выполнена", r.status == 200 and "Купить подарок" in (await r.json())["text"])
            st = await (await c.get("/api/app/state", headers=h)).json()
            uid = st["memory"]["todos"][0]["uid"]
            check("состояние: дела, память, ноутбук", st["stats"]["todos_open"] == 1 and st["laptop"]["online"] is False)
            r = await c.post("/api/app/item", json={"kind": "todos", "action": "done", "uid": uid}, headers=h)
            check("галочка «сделано»", r.status == 200 and b.m.get("todos", uid)["done"] == 1)
            r = await c.post("/api/app/item", json={"kind": "reminders", "action": "add", "text": "x", "when": "когда-нибудь"}, headers=h)
            check("напоминание без времени — понятная ошибка", r.status == 400)
            r = await c.post("/api/app/item", json={"kind": "notes", "action": "add", "text": "из окна"},
                             headers={"Authorization": "Bearer " + ADMIN})
            check("ADMIN_TOKEN тоже открывает окно", r.status == 200)
            store.add_task("выключи компьютер", source="app")
            aid = store.approvals()[0]["id"]
            r = await c.post("/api/app/decide", json={"id": aid, "decision": "deny"}, headers=h)
            check("«Нет» из окна отменяет опасное", r.status == 200 and not store.approvals())
            r = await c.get("/app")
            check("страница окна отдаётся", r.status == 200 and "telegram-web-app.js" in await r.text())
            r = await c.get("/static/sphere.js")
            check("сфера для окна на месте", r.status == 200)
            r = await c.post("/api/node/sync", json={"cursor": 0, "push": {"notes": [{"uid": "n1", "text": "с ноутбука", "updated": 1}]}},
                             headers={"Authorization": "Bearer " + ADMIN})
            check("синхронизация — только с токеном ноды", r.status == 401)
        finally:
            await c.close()
    run(go())


def test_memory_merge():
    clock = T()
    _, b, _ = build(clock=clock)
    m = b.m
    check("новая запись с ноутбука", m.apply("notes", {"uid": "a", "text": "раз", "updated": 5}) == "added")
    clock.t += 10
    m.update("notes", "a", text="два")
    check("старая правка ноутбука не затирает свежую облачную", m.apply("notes", {"uid": "a", "text": "старое", "updated": 1}) == "older"
          and m.get("notes", "a")["text"] == "два")
    check("свежая правка ноутбука побеждает", m.apply("notes", {"uid": "a", "text": "три", "updated": clock.t + 5}) == "updated"
          and m.get("notes", "a")["text"] == "три")
    check("удаление доезжает", m.apply("notes", {"uid": "a", "text": "три", "deleted": 1, "updated": clock.t + 9}) == "updated"
          and not m.list("notes"))
    ch = m.changes_since(0)
    check("облако отдаёт изменения и курсор", ch["notes"] and ch["cursor"] >= clock.t)


def test_laptop_sync():
    import skill_sweep  # noqa: F401 — песочница: файлы только во временной папке, сети и потоков нет
    import core
    if "jarvis_plugin_cloud_sync" not in sys.modules:
        core.load_plugins()
    cs_ = sys.modules["jarvis_plugin_cloud_sync"]
    tmp = skill_sweep.SANDBOX / "sync"
    tmp.mkdir(exist_ok=True)
    cs_.NOTES, cs_.TASKS, cs_.REMS, cs_.STATE_FILE = tmp / "notes.md", tmp / "tasks.json", tmp / "reminders.json", tmp / "state.json"
    real_hist = core.HISTORY_FILE
    core.HISTORY_FILE = tmp / "history.jsonl"
    facts = [{"id": 1, "text": "Я работаю программистом"}]
    fake_cm = type(sys)("fake_cm")
    fake_cm.facts = lambda: list(facts)
    fake_cm.add_fact = lambda text: facts.append({"id": len(facts) + 1, "text": text})
    fake_cm.delete_fact = lambda fid: facts.remove(next(f for f in facts if f["id"] == fid))
    import cognition
    real_cm = sys.modules.get("cognition.memory")
    sys.modules["cognition.memory"] = fake_cm
    cognition.memory = fake_cm
    try:
        cs_.NOTES.write_text("- 2026-12-07 10:00 — Заметка с ноутбука\n", encoding="utf-8")
        core.save_json(cs_.TASKS, [{"id": "abcd1234", "text": "Дело с ноутбука", "done": False, "due": "2026-12-08T10:00"}])
        core.save_json(cs_.REMS, [{"at": "2099-01-01T09:00:00", "text": "Напоминание с ноутбука", "lang": "ru", "kind": "reminder"}])
        core.HISTORY_FILE.write_text(json.dumps({"time": "2026-12-07 09:00:00", "source": "голос", "user": "включи музыку",
                                                 "reply": "Включаю."}, ensure_ascii=False) + "\n", encoding="utf-8")
        store, b, core_ = build(clock=T(time.time()))

        def post(url, token, body):          # то, что сделал бы сервер на /api/node/sync
            applied = {}
            for k, rows in body["push"].items():
                for row in rows:
                    applied[b.m.apply(k, row)] = 1
            return {"applied": applied, "changes": b.m.changes_since(float(body["cursor"]))}
        r = cs_.sync_once(post=post, url="https://x", token="t")
        check("ноутбук отправил всё в облако", {n["text"] for n in b.m.list("notes")} == {"Заметка с ноутбука"}
              and b.m.list("todos")[0]["text"] == "Дело с ноутбука" and b.m.list("reminders")[0]["text"] == "Напоминание с ноутбука"
              and b.m.list("facts")[0]["text"] == "Я работаю программистом", str(r))
        check("история команд ноутбука — в облаке", any(h["text"] == "включи музыку" for h in b.m.history(20)))
        r2 = cs_.sync_once(post=post, url="https://x", token="t")
        check("повторная синхронизация ничего не дублирует", r2["pushed"] == 0 and len(b.m.list("notes")) == 1, str(r2))
        # пока ноутбук был выключен, хозяин говорил с ботом
        drive(b.handle("запиши идея из телеграма"))
        drive(b.handle("добавь дело купить подарок"))
        drive(b.handle("напомни завтра в 9 утра позвонить маме"))
        drive(b.handle("запомни, что я учу японский"))
        drive(b.handle("сделал дело с ноутбука"))
        r3 = cs_.sync_once(post=post, url="https://x", token="t")
        notes = cs_.NOTES.read_text(encoding="utf-8")
        tasks = core.load_json(cs_.TASKS, [])
        check("заметка из Telegram появилась на ноутбуке", "Идея из телеграма" in notes, notes)
        check("дело из Telegram — на ноутбуке, сделанное отмечено", any(t["text"] == "Купить подарок" for t in tasks)
              and next(t for t in tasks if t["text"] == "Дело с ноутбука")["done"] is True, str(tasks))
        check("напоминание из Telegram — на ноутбуке", any(x["text"] == "Позвонить маме" for x in core.load_json(cs_.REMS, [])))
        check("факт из Telegram — в памяти ноутбука", any(f["text"] == "Я учу японский" for f in facts))
        r4 = cs_.sync_once(post=post, url="https://x", token="t")
        check("после обмена всё сошлось", r4["pushed"] == 0 and r4["pulled"] == 0, f"{r3} {r4}")
        # удаление на ноутбуке доезжает до облака
        cs_.NOTES.write_text("", encoding="utf-8")
        cs_.sync_once(post=post, url="https://x", token="t")
        check("удалённые на ноутбуке заметки удалены и в облаке", not b.m.list("notes"))
        check("без настройки облака — ничего не делает", cs_.sync_once()["error"])
    finally:
        core.HISTORY_FILE = real_hist
        if real_cm is not None:
            sys.modules["cognition.memory"] = real_cm
            cognition.memory = real_cm


def main():
    for t in (test_brain_rules, test_ai_with_memory, test_reminders_fire_and_repeat, test_telegram_bot, test_init_data,
              test_mini_app_api, test_memory_merge, test_laptop_sync):
        try:
            t()
        except Exception as e:  # noqa: BLE001
            import traceback
            traceback.print_exc()
            check(t.__name__ + " упал", False, repr(e))
    print(f"\nstage 70: {'OK' if not FAILS else 'FAIL ' + str(len(FAILS))}")
    sys.exit(1 if FAILS else 0)


if __name__ == "__main__":
    main()
