"""Stage 55: никаких «полудел». Чат открыт = проверен заголовок; музыка включена = идёт звук; иначе честная причина.

Сценарии из жизни: «открыл Telegram, но не нашёл чат», «нашёл, но открылся другой», «окно не прогрузилось»,
«плеер открыт, но не играет», «заиграло только со второго нажатия», «Стоп посреди действия»; журнал косяков;
навык диктовки и музыка на реальных плагинах с поддельными окнами.
Запуск: pytest prime/tests/test_stage55_action_verifier.py или python prime/tests/test_stage55_action_verifier.py
"""
import sys
import tempfile
import threading
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "prime" / "tests"))

from cognition import action_verifier as av  # noqa: E402
from cognition.schemas import DiagnosticFailure, StepStatus, UserPreferenceRule  # noqa: E402


class Clock:
    def __init__(self):
        self.t = 0.0

    def __call__(self):
        return self.t

    def sleep(self, s):
        self.t += max(s, 0.01)


class FakeChat:
    """Мессенджер: какие чаты есть, что откроется по Enter, читается ли окно."""

    def __init__(self, chats, opens=None, window=7, ready_after=0.0, readable=True, clock=None):
        self.chats, self.opens, self.window, self.ready_after, self.readable = chats, opens, window, ready_after, readable
        self.clock = clock
        self.typed, self.selected, self.title, self.calls = "", None, "Telegram", []

    def ensure_app_running(self):
        self.calls.append("start")
        return self.window

    def wait_window_ready(self, hwnd):
        return self.clock() >= self.ready_after

    def open_search(self, hwnd):
        self.calls.append("search")

    def type_query(self, text):
        self.typed = text

    def search_results(self, hwnd):
        if not self.readable:
            return None
        return [c for c in self.chats if self.typed.lower().split()[0] in c.lower()]

    def select_chat(self, hwnd, name):
        self.selected = name
        self.title = self.opens or name

    def opened_chat_title(self, hwnd):
        return self.title if self.readable else None


def run_chat(chat, who, **kw):
    clock = chat.clock
    j = av.DefectJournal()
    out = av.open_chat(chat, who, "Telegram", journal=j, sleep=clock.sleep, clock=clock, **kw)
    return out, j


def test_chat_opens_only_when_the_title_proves_it():
    c = Clock()
    out, j = run_chat(FakeChat(["Ахмад Каримов", "Мама"], clock=c), "Ахмад")
    assert out.ok and out.status == StepStatus.passed and out.data["match"] == "Ахмад Каримов"
    assert [s.step_id for s in out.steps] == ["ensure_app_running", "wait_window_ready", "open_search_and_type", "select_chat", "verify_chat_opened"]
    assert all(s.status == StepStatus.passed for s in out.steps) and j.recent() == []
    assert av.chat_reply(out, "Ахмад", "Telegram") == "Чат «Ахмад Каримов» в Telegram открыт."


def test_telegram_opened_but_the_chat_is_not_found():
    c = Clock()
    out, j = run_chat(FakeChat(["Мама", "Работа"], clock=c), "Ахмад")
    assert not out.ok and out.failure.root_cause_code == "chat_not_found" and out.failure.step_id == "open_search_and_type"
    assert "нет чата «Ахмад»" in av.chat_reply(out, "Ахмад", "Telegram")
    st = next(s for s in out.steps if s.step_id == "open_search_and_type")
    assert st.attempts == 2, "поиск повторяется один раз, прежде чем сдаться"
    assert len(j.recent()) == 1 and j.recent()[0].human_reason and j.recent()[0].fix_hint
    assert not any(s.step_id == "select_chat" for s in out.steps), "в несуществующий чат ничего не выбираем"


def test_a_different_chat_opened_is_a_failure_not_success():
    c = Clock()
    out, _ = run_chat(FakeChat(["Ахмад"], opens="Ахмадали", clock=c), "Ахмад")
    assert not out.ok and out.failure.root_cause_code == "wrong_chat_opened"
    assert out.failure.human_reason == "после выбора открылся не тот чат: «Ахмадали» вместо «Ахмад»"
    out, _ = run_chat(FakeChat(["Ахмад"], opens=" ", clock=c), "Ахмад")
    assert out.failure.root_cause_code == "wrong_chat_opened" and "ни один чат не открылся" in out.failure.human_reason


def test_the_journal_file_has_the_real_reason_not_a_generic_one():
    d = Path(tempfile.mkdtemp())
    c = Clock()
    j = av.DefectJournal(d / "defects.jsonl")
    av.open_chat(FakeChat(["Ахмад"], opens="Ахмадали", clock=c), "Ахмад", journal=j, sleep=c.sleep, clock=c)
    line = (d / "defects.jsonl").read_text(encoding="utf-8")
    assert "wrong_chat_opened" in line and "Ахмадали" in line


def test_window_that_never_gets_ready():
    c = Clock()
    out, j = run_chat(FakeChat(["Ахмад"], ready_after=999, clock=c), "Ахмад", window_wait=5)
    assert not out.ok and out.failure.root_cause_code == "window_not_ready" and "не прогрузилось" in out.failure.human_reason
    assert c.t >= 5, "окно ждали заданное время, а не сдались сразу"


def test_slow_window_is_waited_for():
    c = Clock()
    out, _ = run_chat(FakeChat(["Ахмад"], ready_after=3, clock=c), "Ахмад", window_wait=10)
    assert out.ok


def test_app_not_running_and_empty_name():
    c = Clock()
    out, _ = run_chat(FakeChat(["Ахмад"], window=0, clock=c), "Ахмад")
    assert out.failure.root_cause_code == "app_not_running"
    out, _ = run_chat(FakeChat(["Ахмад"], clock=c), "   ")
    assert out.failure.root_cause_code == "empty_contact"


def test_unreadable_window_is_unverified_not_done():
    c = Clock()
    out, j = run_chat(FakeChat(["Ахмад"], readable=False, clock=c), "Ахмад")
    assert not out.ok and out.unverified and j.recent() == []
    assert "проверить" in av.chat_reply(out, "Ахмад", "Telegram") and "открыт." not in av.chat_reply(out, "Ахмад", "Telegram")


def test_stop_during_chat_opening():
    c = Clock()
    stop = threading.Event()
    chat = FakeChat(["Ахмад"], ready_after=999, clock=c)
    orig = chat.wait_window_ready
    chat.wait_window_ready = lambda h: (stop.set(), orig(h))[1]
    out = av.open_chat(chat, "Ахмад", cancel=stop, journal=av.DefectJournal(), sleep=c.sleep, clock=c)
    assert out.status == StepStatus.cancelled and av.chat_reply(out, "Ахмад", "Telegram") == "Остановил."


def test_word_match_is_whole_words():
    assert av.same_person("Ахмад", "Ахмад Каримов") and av.same_person("ахмад каримов", "Ахмад Каримов")
    assert not av.same_person("Ахмад", "Ахмадали") and not av.same_person("", "x")
    assert av.same_person("Алёна", "Алена")


# --------------------------------------------------------------------------- музыка

class FakePlayer:
    def __init__(self, opens=True, autoplay_after=None, play_after_presses=None, readable=True, clock=None):
        self.opens, self.autoplay_after, self.play_after, self.readable, self.clock = opens, autoplay_after, play_after_presses, readable, clock
        self.presses = 0

    def ensure_player_or_tab(self):
        return self.opens

    def focus_player(self):
        return True

    def trigger_play(self):
        self.presses += 1

    def is_playing(self):
        if not self.readable:
            return None
        if self.autoplay_after is not None and self.clock() >= self.autoplay_after:
            return True
        return self.play_after is not None and self.presses >= self.play_after


def run_play(p):
    j = av.DefectJournal()
    return av.play_media(p, "Believer", "YouTube", journal=j, sleep=p.clock.sleep, clock=p.clock), j


def test_autoplay_counts_and_play_is_not_pressed_twice():
    c = Clock()
    p = FakePlayer(autoplay_after=2, clock=c)
    out, _ = run_play(p)
    assert out.ok and p.presses == 0, "заиграло само — Play не нажимаем, иначе поставили бы паузу"
    assert av.play_reply(out, "Believer", "YouTube") == "Играет: Believer."


def test_player_opened_but_music_does_not_play():
    c = Clock()
    p = FakePlayer(clock=c)
    out, j = run_play(p)
    assert not out.ok and out.failure.root_cause_code == "not_playing" and p.presses == 2, "Play нажат, потом ещё раз"
    msg = av.play_reply(out, "Believer", "YouTube")
    assert msg.startswith("YouTube открыт, но не заиграло") and "воспроизведение не запустилось" in msg
    assert len(j.recent()) == 1 and j.recent()[0].steps, "в журнале видно все шаги"


def test_plays_after_the_press():
    c = Clock()
    p = FakePlayer(play_after_presses=1, clock=c)
    out, _ = run_play(p)
    assert out.ok and p.presses == 1


def test_plays_only_after_the_second_press_is_retried_status():
    c = Clock()
    p = FakePlayer(play_after_presses=2, clock=c)
    out, _ = run_play(p)
    assert out.ok and out.status == StepStatus.retried and p.presses == 2


def test_source_did_not_open():
    c = Clock()
    out, j = run_play(FakePlayer(opens=False, clock=c))
    assert not out.ok and out.failure.root_cause_code == "player_not_opened" and av.play_reply(out, "x", "YouTube").startswith("Не включил")


def test_unverifiable_sound_never_presses_play_blindly():
    c = Clock()
    p = FakePlayer(readable=False, clock=c)
    out, j = run_play(p)
    assert out.unverified and p.presses == 0 and j.recent() == []
    assert "проверить" in av.play_reply(out, "x", "YouTube")


# --------------------------------------------------------------------------- журнал косяков и мелочи

def test_journal_survives_restart_and_counts_causes():
    d = Path(tempfile.mkdtemp())
    j = av.DefectJournal(d / "defects.jsonl")
    seen = []
    j.subscribe(seen.append)
    f = j.add(DiagnosticFailure(action="открыть чат", step_id="s", root_cause_code="chat_not_found", human_reason="нет чата"))
    j.add(DiagnosticFailure(action="музыка", root_cause_code="not_playing"))
    assert seen and seen[0]["type"] == "defect" and seen[0]["defect"]["root_cause_code"] == "chat_not_found"
    j2 = av.DefectJournal(d / "defects.jsonl")
    assert [x.root_cause_code for x in j2.recent()] == ["chat_not_found", "not_playing"]
    assert j2.mark_fixed(f.id) and j2.stats() == {"total": 2, "open": 1, "by_cause": {"chat_not_found": 1, "not_playing": 1}}
    (d / "broken.jsonl").write_text("не json\n", encoding="utf-8")
    assert av.DefectJournal(d / "broken.jsonl").recent() == [], "битый файл не роняет Джарвиса"


def test_a_crashing_step_or_check_is_a_failure_with_reason():
    j = av.DefectJournal()
    r = av.ActionRunner("тест", "t", journal=j, sleep=lambda s: None)
    out = r.run([av.Step("boom", lambda: 1 / 0, root_cause="crash", human="шаг упал")])
    assert not out.ok and out.failure.root_cause_code == "crash" and "ZeroDivisionError" in out.steps[0].actual_result
    out = r.run([av.Step("check", lambda: 1, post=lambda _: 1 / 0)])
    assert out.unverified, "упавшая проверка — не «успех»"


def test_pre_condition_and_optional_steps():
    r = av.ActionRunner("тест", journal=av.DefectJournal(), sleep=lambda s: None)
    out = r.run([av.Step("a", lambda: 1, pre=lambda: False, pre_text="файл есть")])
    assert out.failure.root_cause_code == "pre_condition_failed" and "файл есть" in out.failure.human_reason
    out = r.run([av.Step("popup", lambda: 1, post=lambda _: False, optional=True), av.Step("b", lambda: 2)])
    assert out.ok and out.steps[0].status == StepStatus.failed and out.steps[1].status == StepStatus.passed


def test_file_post_conditions():
    d = Path(tempfile.mkdtemp())
    assert not av.file_ready(d / "нет.txt") and not av.file_ready(d)
    (d / "пусто.txt").write_text("", encoding="utf-8")
    (d / "конспект.md").write_text("текст", encoding="utf-8")
    assert not av.file_ready(d / "пусто.txt") and av.file_ready(d / "конспект.md")


def test_preference_rule_schema():
    assert UserPreferenceRule(kind="dont", text="  не включать музыку ночью ").text == "не включать музыку ночью"
    assert UserPreferenceRule(kind="???", text="x").kind == "do"
    try:
        UserPreferenceRule(text="   ")
        raise AssertionError("пустое правило не должно создаваться")
    except ValueError:
        pass


# --------------------------------------------------------------------------- реальные плагины

def test_telegram_names_are_read_from_the_chat_list():
    import winops
    assert winops.chat_name_from_item("Bot, jarvis, ☀️ Доброе утро") == "jarvis"
    assert winops.chat_name_from_item("Group, MEGA UY SERVICE, Sh.S: Ещё") == "MEGA UY SERVICE"
    assert winops.chat_name_from_item("Наргиза") == "Наргиза"
    assert winops.chat_name_from_item("Онажоним, Seen, файл") == "Онажоним"
    t = winops.TelegramOps()
    with mock.patch.object(winops, "window_title", return_value="‎Ахмад Каримов"):
        assert t.opened_chat_title(1) == "Ахмад Каримов"
    with mock.patch.object(winops, "window_title", return_value="Telegram"):
        assert t.opened_chat_title(1) == "", "главное окно без чата — не «открыт нужный чат»"
    with mock.patch.object(winops, "window_title", return_value="(3) Мама"):
        assert t.opened_chat_title(1) == "Мама"


def test_dictation_turns_on_only_for_a_verified_chat():
    import core
    import test_stage36_wayvel_plus as s36
    s36.setup()
    td = sys.modules["jarvis_plugin_tg_dictate"]
    import winops
    c = Clock()

    class Ops(FakeChat):
        pass
    good, bad = Ops(["Ахмад"], clock=c), Ops(["Мама"], clock=c)
    for ops, expect_on in ((good, True), (bad, False)):
        td.end()
        with mock.patch.object(winops, "chat_ops", return_value=ops), mock.patch.object(td, "_deep_link", return_value=""), \
                mock.patch.object(av, "get_journal", return_value=av.DefectJournal()), \
                mock.patch.object(av.time, "sleep", c.sleep), mock.patch.object(av.time, "monotonic", c):
            sk = next(s for s in core.SKILLS if s.name == "tg.dictate")
            n = core.normalize("Открой чат Ахмад", "ru")
            m = next(p.search(n) for p in sk.patterns["ru"] if p.search(n))
            reply = sk.handler(core.Ctx(text="Открой чат Ахмад", lang="ru", match=m, norm=n))
        assert td.DICT["on"] is expect_on, (reply, td.DICT)
        if expect_on:
            assert "открыт и проверен" in reply
        else:
            assert reply.startswith("Не открыл чат") and "Ахмад" in reply, reply
    td.end()


def test_youtube_music_is_checked_in_the_background():
    import test_stage36_wayvel_plus as s36
    s36.setup()
    mu = sys.modules["jarvis_plugin_music"]
    said, started = [], []

    class T:
        def __init__(self, target=None, **k):
            self.target = target

        def start(self):
            started.append(1)
            self.target()

    out = av.ActionOutcome(False, StepStatus.failed, "x", failure=DiagnosticFailure(step_id="trigger_play_and_verify",
                                                                                     human_reason="YouTube открыт, но воспроизведение не запустилось"))
    with mock.patch.object(mu, "youtube_first", return_value=("abc", "Believer")), mock.patch.object(mu.threading, "Thread", T), \
            mock.patch.object(av, "play_media", return_value=out), mock.patch.object(mu.core, "speak", lambda t, l="ru": said.append(t)):
        reply = mu.play("believer", service="youtube")
    assert reply.startswith("Включаю") and started
    assert said and "не заиграло" in said[0], "провал проверки сказан вслух, а не спрятан"


def test_defects_are_visible_over_http_and_can_be_marked_fixed():
    import asyncio
    from aiohttp import web
    from aiohttp.test_utils import TestClient, TestServer
    from cognition.api import build_routes
    j = av.DefectJournal()
    f = j.add(DiagnosticFailure(action="открыть чат", step_id="open_search_and_type", root_cause_code="chat_not_found",
                                human_reason="нет чата", fix_hint="скажите имя как в мессенджере"))
    j.add(DiagnosticFailure(action="музыка", root_cause_code="not_playing"))

    async def go():
        app = web.Application()
        for method, path, h in build_routes(lambda: None, journal=lambda: j):
            app.router.add_route(method, path, h)
        async with TestClient(TestServer(app)) as c:
            d = await (await c.get("/api/engine/defects")).json()
            assert [x["root_cause_code"] for x in d["defects"]] == ["chat_not_found", "not_playing"] and d["stats"]["open"] == 2
            assert d["defects"][0]["step_id"] == "open_search_and_type" and d["defects"][0]["fix_hint"]
            assert (await c.post("/api/engine/defects", json={"id": f.id})).status == 200
            assert (await c.post("/api/engine/defects", json={"id": "df_нет"})).status == 404
            assert (await c.post("/api/engine/defects", json={})).status == 400
            assert (await c.post("/api/engine/defects", json={"root_cause_code": "x"})).status == 400, "без причины не принимаем"
            new = await c.post("/api/engine/defects", json={"root_cause_code": "window_not_ready", "human_reason": "окно Steam не появилось",
                                                             "module": "ui", "step_id": "verify_window", "fix_hint": "откройте вручную"})
            assert new.status == 201 and (await new.json())["defect"]["id"].startswith("df_")
            assert j.recent()[-1].human_reason == "окно Steam не появилось"
            j.mark_fixed(j.recent()[-1].id)
            d = await (await c.get("/api/engine/defects?open=1")).json()
            assert [x["root_cause_code"] for x in d["defects"]] == ["not_playing"] and d["stats"]["open"] == 1
            assert (await c.get("/api/engine/defects?limit=abc")).status == 400
    asyncio.run(go())


def test_broken_json_from_a_model_falls_back_to_the_next_model():
    from cognition.llm_gateway import LLMGateway, ProviderError, Tier, clean_json
    assert clean_json('```json\n{"a": 1}\n```') == '{"a": 1}' and clean_json('Вот план: {"a": 2} готово') == '{"a": 2}'
    assert clean_json("не json") is None and clean_json('{"a": ') is None

    class B:
        is_local = False

        def __init__(self, name, reply):
            self.name, self.model, self.reply, self.n = name, name, reply, 0

        def call(self, *a):
            self.n += 1
            if isinstance(self.reply, Exception):
                raise self.reply
            return self.reply, []
    bad, good = B("bad", "{\"intent\": "), B("good", "```json\n{\"intent\": \"music\"}\n```")
    gw = LLMGateway(lambda t: [bad, good], sleep=lambda s: None)
    r = gw.chat([{"role": "user", "content": "x"}], Tier.fast, json_mode=True)
    assert r.provider == "good" and r.text == '{"intent": "music"}' and bad.n == 1
    assert [a.status for a in r.attempts] == ["error", "200"] and "битый JSON" in r.attempts[0].error
    plain = LLMGateway(lambda t: [B("p", "просто текст")], sleep=lambda s: None)
    assert plain.chat([{"role": "user", "content": "x"}], Tier.fast).text == "просто текст", "без json_mode текст не трогаем"
    alone = LLMGateway(lambda t: [B("only", "{\"intent\": ")], sleep=lambda s: None)
    r = alone.chat([{"role": "user", "content": "x"}], Tier.fast, json_mode=True)
    assert r.text == "{\"intent\": " and r.provider == "only", "единственная модель: сырой ответ уходит на починку, а не «ИИ недоступен»"
    assert ProviderError


def test_the_same_command_twice_runs_once():
    from cognition.task_queue import TaskQueue
    q = TaskQueue(workers=1).start()
    gate, runs = threading.Event(), []

    def job(ctx):
        runs.append(1)
        gate.wait(2)
        return "ok"
    try:
        a = q.submit("включи музыку", job, dedupe_key="music:believer")
        b = q.submit("включи музыку", job, dedupe_key="music:believer")
        c = q.submit("другое", job, dedupe_key="music:other")
        assert a.id == b.id and c.id != a.id
        gate.set()
        q.wait_for(a.id, 3)
        q.wait_for(c.id, 3)
        d = q.submit("включи музыку", job, dedupe_key="music:believer")
        assert d.id != a.id, "после завершения команду можно повторить"
        q.wait_for(d.id, 3)
        assert len(runs) == 3
    finally:
        q.shutdown()


if __name__ == "__main__":
    n = 0
    for name, fn in list(globals().items()):
        if name.startswith("test_") and callable(fn):
            fn()
            print("OK  ", name)
            n += 1
    print(f"stage55: all {n} passed")
