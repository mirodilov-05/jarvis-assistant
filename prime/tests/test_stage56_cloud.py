"""Stage 56: Jarvis Cloud 24/7 и Windows-нода. Всё в памяти: SQLite :memory:, поддельные Telegram, сеть и время.

Очередь queued -> running -> done/failed; повтор с тем же ключом не дублирует; опасное — только после «Да»;
финансы/пароли/экзамены — никогда; пропавшая нода -> задача вернётся; расписание; WoL «разбудил» только по пульсу;
LLM-шлюз переходит дальше при 429/битом JSON; нода отчитывается косяком, а не «готово».
Запуск: pytest prime/tests/test_stage56_cloud.py или python prime/tests/test_stage56_cloud.py
"""
import asyncio
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from aiohttp.test_utils import TestClient, TestServer  # noqa: E402

from cloud_core import server as cs  # noqa: E402
import cloud_node  # noqa: E402

ADMIN, NODE = "a" * 20, "n" * 20
A = {"Authorization": f"Bearer {ADMIN}"}
N = {"Authorization": f"Bearer {NODE}"}


class Clock:
    def __init__(self):
        self.t = 1_000_000.0

    def __call__(self):
        return self.t


def make(clock=None, **kw):
    store = cs.Store(":memory:", clock=clock or Clock())
    return store, cs.CloudCore(store, ADMIN, NODE, **kw)


def run(coro):
    return asyncio.run(coro)


async def client(core):
    c = TestClient(TestServer(core.app()))
    await c.start_server()
    return c


def test_risk_classes():
    assert cs.classify("какая погода") == "safe" and cs.classify("включи музыку") == "safe"
    assert cs.classify("переведи текст на английский") == "safe", "перевод текста — не перевод денег"
    assert cs.classify("добавь хлеб в список покупок") == "safe"
    assert cs.classify("удали папку загрузки") == "dangerous" and cs.classify("выключи компьютер") == "dangerous"
    assert cs.classify("отправь Ахмаду привет") == "dangerous"
    for bad in ("переведи 100 долларов маме", "введи пароль от почты", "оплати счёт", "сдай экзамен за меня",
                "покажи данные банковской карты", "купи биткоин"):
        assert cs.classify(bad) == "forbidden", bad


def test_tokens_are_required_and_separate():
    async def go():
        _, core = make()
        c = await client(core)
        try:
            assert (await c.get("/api/tasks")).status == 401
            assert (await c.get("/api/tasks", headers=N)).status == 401, "токен ноды не открывает панель"
            assert (await c.post("/api/node/claim", json={}, headers=A)).status == 401, "токен панели не забирает задачи"
            assert (await c.get("/api/tasks", headers=A)).status == 200
            assert (await c.get("/health")).status == 200
        finally:
            await c.close()
    run(go())
    for bad in (("short", NODE), (ADMIN, ADMIN)):
        try:
            cs.CloudCore(cs.Store(":memory:"), *bad)
            raise AssertionError("слабые/одинаковые токены не принимаются")
        except ValueError:
            pass


def test_queue_flow_idempotency_and_honest_result():
    async def go():
        store, core = make()
        c = await client(core)
        try:
            r = await c.post("/api/tasks", json={"text": "какая погода", "idempotency_key": "k1"}, headers=A)
            t = (await r.json())["task"]
            assert r.status == 201 and t["status"] == "queued"
            r2 = await c.post("/api/tasks", json={"text": "какая погода", "idempotency_key": "k1"}, headers=A)
            assert r2.status == 200 and (await r2.json())["task"]["id"] == t["id"], "повтор не создаёт вторую задачу"
            got = await (await c.post("/api/node/claim", json={"node": "laptop", "wait": 0}, headers=N)).json()
            assert got["task"]["id"] == t["id"] and got["task"]["status"] == "running" and got["task"]["approved"] is False
            assert (await c.post("/api/node/claim", json={"node": "laptop", "wait": 0}, headers=N)).status == 204
            other = await c.post("/api/node/result", json={"node": "pc2", "id": t["id"], "status": "done"}, headers=N)
            assert other.status == 409, "чужая нода не закрывает задачу"
            d = {"root_cause_code": "chat_not_found", "human_reason": "нет чата", "fix_hint": "уточните имя"}
            res = await c.post("/api/node/result", json={"node": "laptop", "id": t["id"], "status": "failed",
                                                          "result": "Не открыл чат", "defect": d}, headers=N)
            assert res.status == 200
            t = store.task(t["id"])
            assert t["status"] == "failed" and t["defect"]["root_cause_code"] == "chat_not_found"
            assert (await c.post("/api/node/result", json={"node": "laptop", "id": t["id"], "status": "done"}, headers=N)).status == 409
            assert (await c.post("/api/node/result", json={"node": "laptop", "id": t["id"], "status": "ok"}, headers=N)).status == 400
        finally:
            await c.close()
    run(go())


def test_long_poll_wakes_up_when_a_task_arrives():
    async def go():
        _, core = make()
        c = await client(core)
        try:
            async def later():
                await asyncio.sleep(0.3)
                await c.post("/api/tasks", json={"text": "громче"}, headers=A)
            t0 = asyncio.get_running_loop().time()
            res, _ = await asyncio.gather(c.post("/api/node/claim", json={"wait": 5}, headers=N), later())
            assert res.status == 200 and (await res.json())["task"]["text"] == "громче"
            assert asyncio.get_running_loop().time() - t0 < 3, "задача пришла сразу, а не по таймауту"
        finally:
            await c.close()
    run(go())


def test_dangerous_waits_for_yes_and_forbidden_never_runs():
    store, _ = make()
    t, _ = store.add_task("удали папку загрузки")
    assert t["status"] == "awaiting_approval" and store.claim("laptop") is None, "без «Да» на ноутбук не уходит"
    a = store.approvals()[0]
    assert store.decide(a["id"], True, "panel")["status"] == "queued"
    assert store.decide(a["id"], False) is None, "карточку не решают дважды"
    got = store.claim("laptop")
    assert got["id"] == t["id"] and got["approved"] is True
    t2, _ = store.add_task("выключи компьютер")
    store.decide(store.approvals()[0]["id"], False)
    assert store.task(t2["id"])["status"] == "cancelled"
    t3, _ = store.add_task("переведи 500 долларов на карту")
    assert t3["status"] == "failed" and "Запрещено" in t3["result"] and store.approvals() == []


def test_node_asks_for_approval_when_its_own_policy_is_stricter():
    store, _ = make()
    t, _ = store.add_task("закрой вкладки браузера")
    store.claim("laptop")
    store.finish(t["id"], "laptop", "needs_approval", "Нужно подтверждение")
    assert store.task(t["id"])["status"] == "awaiting_approval" and len(store.approvals()) == 1
    store.decide(store.approvals()[0]["id"], True)
    assert store.claim("laptop")["approved"] is True


def test_a_lost_node_gives_the_task_back_then_fails_honestly():
    clock = Clock()
    store, _ = make(clock)
    t, _ = store.add_task("какая погода")
    for i in range(cs.MAX_ATTEMPTS):
        assert store.claim("laptop")["id"] == t["id"]
        clock.t += cs.LEASE_S + 1
        store.reap()
    t = store.task(t["id"])
    assert t["status"] == "failed" and t["defect"]["root_cause_code"] == "node_lost"
    t2, _ = store.add_task("громче")
    store.claim("laptop")
    clock.t += cs.LEASE_S - 10
    assert store.extend(t2["id"], "laptop")
    clock.t += 20
    assert store.reap() == [], "продлённая аренда не отбирается"


def test_schedule_and_repeat():
    clock = Clock()
    store, _ = make(clock)
    t, _ = store.add_task("какая погода", run_at=clock.t + 3600, repeat_s=86400)
    assert t["status"] == "scheduled" and store.claim("laptop") is None
    clock.t += 3601
    assert store.due() == [t["id"]] and store.task(t["id"])["status"] == "queued"
    nxt = [x for x in store.tasks() if x["status"] == "scheduled"]
    assert len(nxt) == 1 and nxt[0]["run_at"] == t["run_at"] + 86400, "следующий запуск через сутки"
    d, _ = store.add_task("удали временные файлы", run_at=clock.t + 10)
    clock.t += 11
    store.due()
    assert store.task(d["id"])["status"] == "awaiting_approval", "опасное по расписанию тоже ждёт «Да»"


def test_wake_on_lan_says_woken_only_after_a_heartbeat():
    async def go():
        clock = Clock()
        store, _ = make(clock)
        sent = []

        async def sleep(s):
            clock.t += s
            if len(sent) and clock.t > 1_000_010:
                store.heartbeat("laptop", {})
        out = await cs.wake_and_verify(store, sent.append, "AA:BB:CC:DD:EE:FF", timeout=60, poll=2, sleep=sleep)
        assert out["ok"] and out["status"] == "woken" and sent == ["AA:BB:CC:DD:EE:FF"]
        out = await cs.wake_and_verify(store, sent.append, "AA:BB:CC:DD:EE:FF", sleep=sleep)
        assert out["status"] == "online" and len(sent) == 1, "уже на связи — пакет не шлём"
        store2, _ = make(Clock())

        async def nothing(s):
            pass
        out = await cs.wake_and_verify(store2, lambda m: None, "AA:BB:CC:DD:EE:FF", timeout=10, poll=2, sleep=nothing)
        assert not out["ok"] and out["root_cause_code"] == "node_not_woken" and out["fix_hint"]
        out = await cs.wake_and_verify(store2, None, "", sleep=nothing)
        assert out["root_cause_code"] == "wol_not_configured"

        def broken(m):
            raise OSError("нет маршрута")
        out = await cs.wake_and_verify(store2, broken, "AA:BB:CC:DD:EE:FF", sleep=nothing)
        assert out["root_cause_code"] == "wol_send_failed"
    run(go())
    assert cs.magic_packet("aa-bb-cc-dd-ee-ff")[:6] == b"\xff" * 6 and len(cs.magic_packet("aabbccddeeff")) == 102


def test_llm_relay_falls_back_on_429_and_broken_json():
    calls = []

    async def post(url, headers, body, timeout):
        calls.append(url)
        if "one" in url:
            return 429, {"error": "rate"}
        if "two" in url:
            return 200, {"choices": [{"message": {"content": "{\"a\": "}}]}
        return 200, {"choices": [{"message": {"content": "```json\n{\"a\": 1}\n```"}}]}
    relay = cs.LLMRelay([{"name": "one", "base": "https://one", "model": "m"}, {"name": "two", "base": "https://two", "model": "m"},
                         {"name": "three", "base": "https://three", "model": "m"}], post=post)
    out = run(relay.chat([{"role": "user", "content": "x"}], json_mode=True))
    assert out["ok"] and out["provider"] == "three" and out["text"] == "{\"a\": 1}"
    assert [a["status"] for a in out["attempts"]] == ["429", "bad_json", "200"]
    out = run(relay.chat([{"role": "user", "content": "x"}], json_mode=True))
    assert out["attempts"][0]["status"] == "cooling", "после 429 провайдер отдыхает, его не дёргают"

    async def down(url, headers, body, timeout):
        raise asyncio.TimeoutError()
    out = run(cs.LLMRelay([{"name": "x", "base": "https://x", "model": "m"}], post=down).chat([{"role": "user", "content": "x"}]))
    assert not out["ok"] and out["human"]


def test_telegram_commands_cards_and_results():
    async def go():
        store, _ = make()
        sent = []

        async def call(method, **p):
            sent.append((method, p))
            return {"ok": True, "result": []}
        tg = cs.TelegramBridge(store, "tok", 42, call=call)
        await tg.handle({"update_id": 1, "message": {"message_id": 5, "from": {"id": 999}, "text": "выключи компьютер"}})
        assert sent == [] and store.tasks() == [], "чужим — ни ответа, ни задачи"
        await tg.handle({"update_id": 2, "message": {"message_id": 6, "from": {"id": 42}, "text": "выключи компьютер"}})
        await tg.handle({"update_id": 2, "message": {"message_id": 6, "from": {"id": 42}, "text": "выключи компьютер"}})
        assert len(store.tasks()) == 1, "повтор того же сообщения Telegram не дублирует задачу"
        await tg.flush()
        card = [p for m, p in sent if m == "sendMessage" and "reply_markup" in p]
        assert card and "выключи компьютер" in card[0]["text"]
        aid = store.approvals()[0]["id"]
        assert card[0]["reply_markup"]["inline_keyboard"][0][0]["callback_data"] == f"ap:{aid}"
        await tg.handle({"update_id": 3, "callback_query": {"id": "q", "from": {"id": 777}, "data": f"ap:{aid}"}})
        assert store.approvals(), "чужое нажатие не подтверждает"
        await tg.handle({"update_id": 4, "callback_query": {"id": "q", "from": {"id": 42}, "data": f"ap:{aid}"}})
        t = store.claim("laptop")
        assert t and t["approved"]
        store.finish(t["id"], "laptop", "failed", "Не выключил", {"human_reason": "открыта несохранённая работа",
                                                                  "fix_hint": "сохраните файлы"})
        sent.clear()
        await tg.flush()
        msg = sent[-1][1]["text"]
        assert msg.startswith("✖") and "несохранённая" in msg and "сохраните" in msg
        sent.clear()
        await tg.handle({"update_id": 5, "message": {"message_id": 7, "from": {"id": 42}, "text": "оплати подписку"}})
        assert "Запрещено" in sent[-1][1]["text"]
        assert tg.offset == 6
    run(go())


class Resp:
    def __init__(self, code, data=None):
        self.status_code, self._data = code, data

    def json(self):
        return self._data

    def raise_for_status(self):
        if self.status_code >= 400:
            raise OSError(self.status_code)


def node_with(store, execute, **kw):
    """Нода, у которой «сеть» — прямые вызовы Store (без HTTP), чтобы проверить логику ноды."""
    class Http:
        def post(self, url, json, timeout, headers):
            path = url.split("://x", 1)[1]
            if path == "/api/node/claim":
                t = store.claim(json["node"])
                return Resp(200, {"task": t}) if t else Resp(204)
            if path == "/api/node/result":
                t = store.finish(json["id"], json["node"], json["status"], json["result"], json["defect"])
                return Resp(200 if t else 409)
            return Resp(200)
    return cloud_node.CloudNode("https://x", NODE, execute, name="laptop", http=Http(), sleep=lambda s: None, **kw)


def test_node_reports_done_failed_and_needs_approval():
    store, _ = make()
    from cognition import intent_engine as ie
    sinks = []

    def defects(fn):
        sinks.append(fn)
        return lambda: sinks.remove(fn)

    def execute(text):
        if "чат" in text:
            for s in list(sinks):
                s({"type": "defect", "defect": {"root_cause_code": "chat_not_found", "human_reason": "нет чата «Ахмад»",
                                                "fix_hint": "уточните имя", "step_id": "open_search_and_type"}})
            return "Не открыл чат «Ахмад»: в поиске Telegram нет чата «Ахмад»."
        if "закрой" in text:
            pending.append("ap1")
            return "Подтвердите: закрыть вкладки?"
        if "непонятное" in text:
            return ""
        return "Сейчас +5, ясно."
    pending, approved, denied = [], [], []
    n = node_with(store, execute, defects=defects, forbidden=lambda t: bool(ie.FORBIDDEN.search(t)),
                  approvals=lambda: list(pending), approve=lambda a: (approved.append(a), pending.remove(a)),
                  deny=lambda a: (denied.append(a), pending.remove(a)))
    ok, _ = store.add_task("какая погода")
    assert n.step(0) == "done" and store.task(ok["id"])["result"] == "Сейчас +5, ясно."
    bad, _ = store.add_task("открой чат Ахмад")
    assert n.step(0) == "failed"
    t = store.task(bad["id"])
    assert t["defect"]["root_cause_code"] == "chat_not_found" and t["defect"]["step_id"] == "open_search_and_type"
    assert sinks == [], "нода отписалась от журнала после задачи"
    ap, _ = store.add_task("закрой вкладки браузера")
    assert n.step(0) == "needs_approval" and denied == ["ap1"] and store.task(ap["id"])["status"] == "awaiting_approval"
    store.decide(store.approvals()[0]["id"], True)
    assert n.step(0) == "done" and approved == ["ap1"], "после «Да» в облаке локальная карточка подтверждается"
    nu, _ = store.add_task("непонятное бла")
    assert n.step(0) == "failed" and store.task(nu["id"])["defect"]["root_cause_code"] == "not_understood"
    assert n.step(0) is None


def test_node_refuses_forbidden_even_if_the_cloud_let_it_through():
    store, _ = make()
    from cognition import intent_engine as ie
    ran = []
    n = node_with(store, lambda t: ran.append(t) or "ок", forbidden=lambda t: bool(ie.FORBIDDEN.search(t)))
    store.db.execute("INSERT INTO tasks(id, created, updated, text, source, status, risk) VALUES "
                     "('t_x', 0, 0, 'введи пароль от почты', 'api', 'queued', 'safe')")
    assert n.step(0) == "failed" and ran == [] and store.task("t_x")["defect"]["root_cause_code"] == "forbidden_locally"


def test_node_survives_network_errors_and_stops_on_a_bad_token():
    class Down:
        def post(self, *a, **k):
            raise OSError("нет сети")
    n = cloud_node.CloudNode("https://x", NODE, lambda t: "", http=Down(), sleep=lambda s: None)
    waits = []
    n.stop_event.wait = lambda s: (waits.append(s), len(waits) >= 4 and n.stop_event.set())[0]
    n.loop()
    assert waits == [2.0, 4.0, 8.0, 16.0] and n.state["error"] == "OSError"

    class Bad:
        def post(self, *a, **k):
            return Resp(401)
    n = cloud_node.CloudNode("https://x", NODE, lambda t: "", http=Bad(), sleep=lambda s: None)
    n.loop()
    assert "токен" in n.state["error"]


def test_the_laptop_plugin_refuses_plain_http_and_missing_token():
    sys.path.insert(0, str(ROOT / "prime" / "tests"))
    import test_stage36_wayvel_plus as s36
    from unittest import mock
    s36.setup()
    import core
    cl = sys.modules["jarvis_plugin_cloud_link"]
    import connections
    with mock.patch.dict(core.CONFIG, {"cloud_node": {"url": "http://1.2.3.4:8787"}}):
        assert "https" in cl.start()
    with mock.patch.dict(core.CONFIG, {"cloud_node": {"url": "https://cloud.example"}}), mock.patch.object(connections, "get_secret", return_value=""):
        assert "Нет токена" in cl.start()
    with mock.patch.dict(core.CONFIG, {"cloud_node": {}}):
        assert "не настроено" in cl.start()
    assert "голосом не принимаю" in cl.connect(None)
    with mock.patch.object(connections, "set_secret") as ss:
        assert "не похоже" in cl.save_token("123") and not ss.called
    with mock.patch.dict(core.CONFIG, {"_game_exe": "cs2.exe"}):
        assert cl._info() == {"app": "jarvis", "game": True, "game_exe": "cs2.exe"}
    with mock.patch.dict(core.CONFIG, {"_game_exe": ""}):
        assert cl._info()["game"] is False
    paths = {(m, p) for m, p, _h in core.API_ROUTES}
    assert ("POST", "/api/cloud/connect") in paths and ("GET", "/api/cloud/status") in paths


if __name__ == "__main__":
    n = 0
    for name, fn in list(globals().items()):
        if name.startswith("test_") and callable(fn):
            fn()
            print("OK  ", name)
            n += 1
    print(f"stage56: all {n} passed")
