"""Stage 59: Nova — новое ядро. Понимание по реальным спискам, обязательная проверка результата, журнал и метрики.

Вся Windows здесь поддельная (nova.ports.FakePorts): ни одна программа не запускается, громкость не меняется.
Запуск: pytest prime/tests/test_stage59_nova.py  или  python prime/tests/test_stage59_nova.py
"""
import json
import sys
import tempfile
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "prime" / "tests"))

from nova import journal, pipeline, ports, session, understand  # noqa: E402
from nova.ports import FakePorts, Target  # noqa: E402
from nova.tools import TOOLS, Risk, tool  # noqa: E402


def catalog():
    return {
        "телеграм": Target("app", "Telegram", r"C:\Apps\Telegram.exe", ["telegram", "телеграм"]),
        "дискорд": Target("app", "Discord", r"C:\Apps\Discord.exe", ["discord", "дискорд"]),
        "блокнот": Target("app", "блокнот", "notepad.exe", ["блокнот", "notepad"]),
        "калькулятор": Target("app", "калькулятор", "calc.exe", ["калькулятор", "calc"]),
        "проводник": Target("app", "проводник", "explorer.exe", ["проводник", "explorer"]),
        "ютуб": Target("site", "ютуб", "https://www.youtube.com", ["ютуб"]),
        "загрузки": Target("folder", "Загрузки", r"C:\Users\me\Downloads", ["загрузки"]),
        "настройки": Target("settings", "настройки", "ms-settings:", ["настройки", "параметры", "settings"]),
        "параметры": Target("settings", "параметры", "ms-settings:", ["параметры", "settings"]),
    }


class Fake(FakePorts):
    def running_exe(self, name):
        known = {"блокнот": "notepad.exe", "телеграм": "telegram.exe", "проводник": "explorer.exe", "калькулятор": "calculatorapp.exe"}
        exe = known.get(name.strip().lower())
        return exe if exe in self.procs else None


def env(**kw):
    j = journal.Journal(Path(tempfile.mkdtemp()) / "events.db")
    journal.use(j)
    f = Fake(catalog(), procs={"notepad.exe", "telegram.exe", "explorer.exe"}, **kw)
    f.add_window("notepad.exe", "Без имени — Блокнот")
    ports.use(f)
    session.reset()
    late = []
    pipeline.ON_LATE = lambda turn, out: (late.append(out), j.add(turn, "verdict", verdict=out.verdict.value, late=True))
    pipeline.BACKGROUND = lambda fn: fn()
    return f, j, late


def plan_list(p):
    return None if p is None else [[s.tool, s.args] for s in p.steps]


def test_golden_phrases():
    """Эталон: каждая фраза -> точный план или «не моё» (None). Точность должна быть 100 %."""
    f, *_ = env()
    rows = [json.loads(line) for line in (ROOT / "nova" / "golden.jsonl").read_text(encoding="utf-8").splitlines() if line.strip()]
    bad = []
    for r in rows:
        session.reset()
        got = plan_list(understand.parse(r["text"], "ru", f, session.get("t")))
        if got != r["plan"]:
            bad.append((r["text"], got, r["plan"]))
    assert not bad, "\n".join(map(str, bad))
    assert len(rows) >= 50


def test_open_waits_for_the_window_and_brings_it_front():
    f, j, _ = env()
    r = pipeline.handle("Открой телеграм", "ru")
    assert r.text == "Открыл Telegram." and r.verdict == "verified"
    assert ("launch", "Telegram") in f.actions and f.foreground_exe() == "telegram.exe"
    steps = [e for e in j.turn(r.turn) if e["kind"] == "step"]
    assert steps and steps[0]["evidence"]["hwnd"] > 0


def test_slow_window_is_pending_then_checked_in_background():
    f, j, late = env()
    f.window_delay = 9.0
    r = pipeline.handle("Открой дискорд", "ru")
    assert r.verdict == "pending" and r.text.startswith("Запускаю Discord") and "Открыл" not in r.text
    assert late and late[0].verdict.value == "verified"
    assert j.metrics()["nova"]["turns"] == 0           # оборот считает core.process; здесь — только план и шаги


def test_no_window_is_a_failure_not_ready():
    f, _, late = env()
    f.opens_window = False
    r = pipeline.handle("Открой дискорд", "ru")
    assert r.verdict == "pending" and "Открыл" not in r.text
    assert late[0].verdict.value == "failed" and late[0].reason == "window_not_found"


def test_close_checks_the_process_and_respects_save_prompts():
    f, *_ = env()
    r = pipeline.handle("Закрой блокнот", "ru")
    assert r.text == "Закрыл блокнот." and "notepad.exe" not in f.procs
    f.add_window("notepad.exe", "Без имени — Блокнот")
    f.close_works = False                     # блокнот спрашивает «Сохранить?»
    r = pipeline.handle("Закрой блокнот", "ru")
    assert r.verdict == "failed" and "спрашивает о сохранении" in r.text
    assert any(a[0] == "close_windows" for a in f.actions) and not any(a[0] == "kill" for a in f.actions), "без принудительного убийства"


def test_close_tray_app_and_not_running_and_protected():
    f, *_ = env()
    f.add_window("telegram.exe", "Telegram")
    f.keeps_tray.add("telegram.exe")
    assert pipeline.handle("Закрой телеграм", "ru").text == "Закрыл телеграм; программа осталась работать в фоне."
    assert pipeline.handle("Закрой калькулятор", "ru").text == "калькулятор и так не запущен."
    r = pipeline.handle("Закрой проводник", "ru")
    assert r.verdict == "failed" and "часть Windows" in r.text and ("close", "explorer.exe") not in f.actions


def test_store_app_window_is_closed_and_checked_by_its_window():
    """Живая проверка нашла: калькулятор (Store) рисует окно через ApplicationFrameHost; taskkill его не закрывал,
    а ядро говорило «закрыл». Теперь закрывается окно (WM_CLOSE) и проверяется, что оно исчезло."""
    f, *_ = env()
    f.procs.add("calculatorapp.exe")
    h = f.add_window("applicationframehost.exe", "Калькулятор")
    r = pipeline.handle("Закрой калькулятор", "ru")
    assert ("close_windows", (h,)) in f.actions and h not in f.wins
    assert r.verdict == "verified" and r.text == "Закрыл калькулятор; программа осталась работать в фоне."
    h = f.add_window("applicationframehost.exe", "Калькулятор")
    f.close_works = False
    r = pipeline.handle("Закрой калькулятор", "ru")
    assert r.verdict == "failed" and h in f.wins, "окно осталось — значит не закрыл, а не «готово»"


def test_close_never_claims_not_running_without_seeing_it():
    """Живая проверка нашла: «закрой проводник» отвечал «и так не запущен», хотя explorer.exe работал."""
    f, *_ = env()
    f.add_window("discord.exe", "Discord")             # running_exe не знает «дискорд», но каталог знает Discord.exe
    p = understand.parse("Закрой дискорд", "ru", f, session.get("t"))
    assert [s.args for s in p.steps] == [{"exe": "discord.exe", "label": "дискорд"}]
    f.catalog["стим"] = Target("app", "Steam", r"C:\Users\me\Desktop\Steam.lnk", ["steam", "стим"])
    assert understand.parse("Закрой стим", "ru", f, session.get("t")) is None, "ярлык: процесс неизвестен — не утверждаем"
    f.add_window("applicationframehost.exe", "Калькулятор")   # окно видно, процесс под другим именем (Store)
    assert understand.parse("Закрой калькулятор", "ru", f, session.get("t")) is None
    session.get("t").remember_app("Steam", ["steam"], "")
    assert understand.parse("Закрой его", "ru", f, session.get("t")) is None


def test_pronoun_closes_what_was_opened():
    f, *_ = env()
    pipeline.handle("Открой телеграм", "ru")
    r = pipeline.handle("Закрой его", "ru")
    assert r.text == "Закрыл Telegram." and "telegram.exe" not in f.procs
    session.get("текст").last_app["at"] -= 3600          # час спустя «его» уже ничего не значит
    assert pipeline.handle("Закрой его", "ru") is None


def test_chain_stops_at_the_failed_step():
    f, *_ = env()
    real = f.find_target
    calls = {"n": 0}

    def flaky(name):                                     # дискорд есть при планировании, но пропал к запуску
        if name == "дискорд":
            calls["n"] += 1
            if calls["n"] > 1:
                return None
        return real(name)
    f.find_target = flaky
    r = pipeline.handle("Открой дискорд, телеграм и блокнот", "ru")
    assert r.verdict == "failed" and r.text.startswith("Шаг 1 из 3 не выполнен") and "Не запускал: 2" in r.text
    assert ("launch", "Telegram") not in f.actions


def test_volume_is_read_back():
    f, *_ = env()
    assert pipeline.handle("Громче", "ru").text == "Громкость 40%."
    assert pipeline.handle("Ещё", "ru").text == "Громкость 50%."
    assert pipeline.handle("Громкость на максимум", "ru").text == "Громкость 100%."
    assert pipeline.handle("Громче", "ru").text == "Громкость уже на максимуме."
    f.vol = (20, True)
    assert pipeline.handle("Громче", "ru").text == "Громкость 30%." and f.vol == (30, False), "громче на выключенном звуке включает звук"
    f.volume_sticks = False                               # драйвер не применил громкость
    r = pipeline.handle("Тише", "ru")
    assert r.verdict == "failed" and "не изменилась" in r.text


def test_without_audio_api_it_never_says_done():
    f, *_ = env(volume=None)
    r = pipeline.handle("Громче", "ru")
    assert r.verdict == "unchecked" and "не могу" in r.text and ("press", "volume up", 5) in f.actions
    r = pipeline.handle("Без звука", "ru")
    assert r.verdict == "unchecked" and ("press", "volume mute", 1) in f.actions


def test_mute_and_unmute_are_checked():
    f, *_ = env()
    assert pipeline.handle("Без звука", "ru").text == "Звук выключен." and f.vol[1] is True
    assert pipeline.handle("Включи звук", "ru").text == "Звук включён, громкость 30%."


def test_timer_and_reminder_are_checked_in_the_store():
    f, *_ = env()
    r = pipeline.handle("Поставь таймер на 5 минут", "ru")
    assert r.verdict == "verified" and r.text == "Таймер на 5 минут запущен, сработает в 12:05."
    assert f.rem[-1] == {"at": "2026-12-06T12:05:00", "text": "", "lang": "ru", "kind": "timer"}
    r = pipeline.handle("Напомни через час позвонить маме", "ru")
    assert r.text == "Напомню через 1 час, в 13:00: позвонить маме." and f.rem[-1]["kind"] == "reminder"
    f.reminders_stick = False                         # диск переполнен / файл занят: запись не легла
    r = pipeline.handle("Засеки 30 секунд", "ru")
    assert r.verdict == "failed" and "запись не появилась" in r.text


def test_dry_run_executes_nothing():
    f, j, _ = env()
    r = pipeline.handle("Открой телеграм и закрой блокнот", "ru", dry=True)
    assert r is None or r.verdict == "dry"
    r = pipeline.handle("Открой телеграм и дискорд", "ru", dry=True)
    assert r.verdict == "dry" and r.text.startswith("Ничего не выполняю. План: 1) открыл бы «телеграм»") and f.actions == []


def test_a_tool_without_verification_cannot_be_registered():
    try:
        tool("x.y", title="x", risk=Risk.CHANGE, params={}, verify=None)(lambda x: None)
    except ValueError as e:
        assert "без проверки" in str(e)
    else:
        raise AssertionError("инструмент без проверки зарегистрировался")
    assert "x.y" not in TOOLS


def test_crash_in_a_step_is_a_failure_with_its_reason():
    f, *_ = env()
    with mock.patch.object(f, "set_volume", side_effect=OSError("устройство занято")):
        r = pipeline.handle("Громкость 50", "ru")
    assert r.verdict == "failed" and "устройство занято" in r.text and not r.ok


def test_danger_tools_ask_yes_first():
    import test_stage36_wayvel_plus as s36
    s36.setup()
    import core
    f, *_ = env()
    ran = []
    tool("test.danger", title="опасное", risk=Risk.DANGER, params={},
         verify=lambda x, st: pipeline.Outcome(pipeline.Verdict.VERIFIED, "Сделал опасное."))(lambda x: ran.append(1))
    try:
        with mock.patch.object(understand, "parse", return_value=understand.Plan([understand.Step("test.danger", {})], "t")):
            r = pipeline.handle("сделай опасное", "ru")
        assert r.verdict == "asked" and "Скажите «да»" in r.text and ran == []
        assert core._handle_pending("да", "ru") == "Сделал опасное." and ran == [1]
    finally:
        TOOLS.pop("test.danger", None)
        core.PENDING.clear()


def test_metrics_count_turns_verdicts_and_latency():
    _, j, _ = env()
    r = pipeline.handle("Громче", "ru")
    j.add(r.turn, "turn", by="nova", secs=0.4)
    j.add(j.new_turn(), "turn", by="skill", secs=0.1)
    j.add(j.new_turn(), "turn", by="brain", secs=2.5, failed=True)
    m = j.metrics()
    assert m["turns"] == 3 and m["by"] == {"nova": 1, "skill": 1, "brain": 1} and m["failed"] == 1
    assert m["nova"]["verified"] == 1 and m["latency"]["p50"] == 0.4 and m["latency"]["max"] == 2.5


def test_core_routes_through_nova_only_where_the_old_skill_would_have():
    """Подключение к core.route: nova вступает там, где старый путь запустил бы заменяемый навык, и нигде больше."""
    import test_stage36_wayvel_plus as s36
    s36.setup()
    import core
    f, j, _ = env()
    core.NOVA_LIVE = True
    try:
        assert core.route("Открой телеграм", "ru", "текст", core.CONFIG) == "Открыл Telegram."
        assert core.LAST_ACTION["skill"] == "nova.app.open" and core.LAST_ACTION["verdict"] == "verified"
        assert core.route("Включи блокнот", "ru", "текст", core.CONFIG) == "Открыл блокнот."
        assert core.route("Громкость 40", "ru", "текст", core.CONFIG) == "Громкость 40%."
        # старая ошибка: «поставь громкость на сорок» уходило в music.artist как имя исполнителя
        assert core.route("Поставь громкость на сорок", "ru", "текст", core.CONFIG) == "Громкость 40%."
        n = len(f.actions)
        # «открой настройки» у Джарвиса — его собственное окно настроек (ui.settings раньше apps.open): не наше
        sk = next(x for x in core.SKILLS if x.name == "ui.settings")
        with mock.patch.object(sk, "handler", return_value="ОКНО НАСТРОЕК"):
            assert core.route("Открой настройки", "ru", "текст", core.CONFIG) == "ОКНО НАСТРОЕК"
        # «тише» в игре — только игра (v3.quieter раньше громкости системы)
        v3 = next(x for x in core.SKILLS if x.name == "v3.quieter")
        with mock.patch.object(v3, "handler", return_value="ТИШЕ В ИГРЕ"):
            assert core.route("Тише", "ru", "текст", core.CONFIG) == "ТИШЕ В ИГРЕ"
        assert len(f.actions) == n, "специальные навыки сработали без nova"
        with mock.patch.object(core, "reply_lang", return_value="en"):
            assert core._nova("Open telegram", "en", "текст") is None, "ответы nova только по-русски"
        core.CONFIG["nova"] = {"enabled": False}
        assert core._nova("Открой телеграм", "ru", "текст") is None, "выключатель в настройках работает"
    finally:
        core.NOVA_LIVE = False
        core.CONFIG.pop("nova", None)


def test_process_writes_one_turn_row_per_command():
    import test_stage36_wayvel_plus as s36
    s36.setup()
    import core
    f, j, _ = env()
    core.NOVA_LIVE = True
    try:
        core.process("Громче", "ru", "текст")
        core.process("Который час", "ru", "текст")
        core.process("Статистика Джарвиса", "ru", "текст")      # обычный навык, хоть и про Nova: не оборот ядра
    finally:
        core.NOVA_LIVE = False
    turns = j.recent(kind="turn")
    assert [t["by"] for t in turns] == ["skill", "skill", "nova"] and turns[2]["skill"] == "nova.audio.step"
    assert j.metrics()["nova"] == {"turns": 1, "verified": 1, "failed": 0, "pending": 0, "unchecked": 0}


def test_dry_run_api_follows_the_live_route():
    """Находка: сухой прогон обещал Nova для «Открой настройки», а живой маршрут отдаёт её окну настроек Джарвиса."""
    import asyncio
    import test_stage36_wayvel_plus as s36
    s36.setup()
    import core
    env()
    h = next(fn for m, path, fn in core.API_ROUTES if path == "/api/nova/dryrun")

    class Req:
        def __init__(self, text):
            self.text = text

        async def json(self):
            return {"text": self.text}

    def run(text):
        return json.loads(asyncio.run(h(Req(text))).text)
    assert run("Открой телеграм")["nova"] is True
    r = run("Открой настройки")
    assert r["nova"] is False and r["old_skill"] == "ui.settings"
    assert run("Громче телевизор")["old_skill"] == "prime.tv"


def test_tests_never_write_the_owners_data():
    """Находка: тесты писали в настоящую историю и память (фразы тестов в топе истории). Теперь — песочница данных."""
    import uuid
    import test_stage36_wayvel_plus as s36
    s36.setup()
    import core
    real = ROOT / "data"
    assert core.DATA != real and core.HISTORY_FILE.parent != real
    from cognition import db
    from learning import store
    assert db.DB.parent != real and store.DB.parent != real and journal.get().path.parent != real
    mark = "метка-песочницы-" + uuid.uuid4().hex[:8]
    core.process(f"Запомни, что {mark} в верхнем ящике", "ru", "текст")
    assert mark in core.HISTORY_FILE.read_text(encoding="utf-8"), "команда записана в историю песочницы"
    for name in ("history.jsonl", "jarvis_cognitive.db", "jarvis_cognitive.db-wal", "nova_events.db", "nova_events.db-wal"):
        f = real / name
        assert not f.exists() or mark.encode("utf-8") not in f.read_bytes(), f"метка теста попала в живой {name}"


if __name__ == "__main__":
    n = 0
    for name, fn in list(globals().items()):
        if name.startswith("test_") and callable(fn):
            fn()
            print("OK  ", name)
            n += 1
    print(f"stage59: all {n} passed")
