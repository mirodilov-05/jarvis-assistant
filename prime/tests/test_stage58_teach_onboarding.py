"""Stage 58: Teach a Task (цепочка шагов с проверкой каждого), флаг «навык упал», онбординг с ключами и облаком.

Запуск: pytest prime/tests/test_stage58_teach_onboarding.py или python prime/tests/test_stage58_teach_onboarding.py
"""
import re
import sys
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "prime" / "tests"))

import test_stage36_wayvel_plus as s36  # noqa: E402


def env():
    s36.setup()
    import core
    from cognition import action_verifier as av
    t = sys.modules["jarvis_plugin_teach"]
    al = sys.modules["jarvis_plugin_aliases"]
    al.FILE = core.DATA / "aliases_test.json"
    if al.FILE.exists():
        al.FILE.unlink()
    j = av.DefectJournal()
    return core, t, al, av, j


def say(core, text):
    return core.route(text, "ru", "текст", core.CONFIG)


def test_steps_are_split_by_any_natural_joiner():
    _, t, *_ = env()
    assert t.split_steps("открой телеграм, потом включи музыку, затем какая погода") == ["открой телеграм", "включи музыку", "какая погода"]
    assert t.split_steps("открой телеграм; включи музыку") == ["открой телеграм", "включи музыку"]
    assert t.split_steps("открой телеграм, включи музыку, какая погода") == ["открой телеграм", "включи музыку", "какая погода"]
    assert len(t.split_steps(", потом ".join(["шаг"] * 30))) == t.MAX_STEPS


def test_teach_and_run_a_real_task_end_to_end():
    core, t, al, av, j = env()
    with mock.patch.object(av, "get_journal", return_value=j):
        r = say(core, "Научись задаче проверка дня: сколько времени, потом какое сегодня число")
        assert "Запомнил задачу «проверка дня» из 2" in r, r
        a = al.find("проверка дня")
        assert a and a["folder"] == "задачи" and a["command"] == "сколько времени потом какое сегодня число"
        out = say(core, "проверка дня")
    assert out.startswith("Задача «проверка дня» выполнена: 2 из 2 шагов"), out
    assert j.recent() == []


def test_forbidden_steps_are_never_learned_or_run():
    core, t, al, av, j = env()
    r = say(core, "Научись задаче оплата: открой банк, потом переведи 100 долларов маме")
    assert "не запишу" in r and al.find("оплата") is None
    ran = []
    with mock.patch.object(core, "route", lambda *a: ran.append(a[0]) or "ок"):
        out = t.run_chain(["открой браузер", "введи пароль от почты"], name="x")
    assert ran == [] and "Не выполняю" in out


def run_with(t, av, j, core, replies, defect_at=None, fail_at=None, pending_at=None, steps=None):
    """run_chain с поддельным маршрутом: replies[i] — ответ шага; defect_at/fail_at/pending_at — номер шага (с 1)."""
    steps = steps or [f"шаг {i}" for i in range(1, len(replies) + 1)]
    ran = []

    def route(text, lang, source, cfg):
        i = steps.index(text) + 1
        ran.append(i)
        core.LAST_ACTION["failed"] = i == fail_at
        if i == defect_at:
            from cognition.schemas import DiagnosticFailure
            j.add(DiagnosticFailure(action="открыть чат", root_cause_code="chat_not_found", human_reason="в поиске Telegram нет чата «Ахмад»"))
        if i == pending_at:
            core.PENDING["action"] = lambda: None
        return replies[i - 1]
    core.PENDING.clear()
    with mock.patch.object(av, "get_journal", return_value=j), mock.patch.object(core, "route", route):
        out = t.run_chain(steps, name="утро")
    core.PENDING.clear()
    return out, ran


def test_a_failed_step_stops_the_chain_with_its_reason():
    core, t, al, av, j = env()
    out, ran = run_with(t, av, j, core, ["Открыл Telegram.", "Готово", "Погода +5"], defect_at=2)
    assert ran == [1, 2], "после провала шаг 3 не запускается"
    assert out.startswith("Шаг 2 из 3 («шаг 2») не выполнен: в поиске Telegram нет чата «Ахмад»"), out
    assert "Выполнен шаг 1" in out and "Не запускал: 1" in out
    chain = [d for d in j.recent() if d.module == "teach.chain"]
    assert chain and chain[0].step_id == "step2" and [s.status.value for s in chain[0].steps] == ["passed", "failed"]


def test_crash_empty_and_failure_replies_are_not_success():
    core, t, al, av, j = env()
    out, ran = run_with(t, av, j, core, ["ок", "Ошибка в навыке музыка", "ок"], fail_at=2)
    assert ran == [1, 2] and "не выполнен" in out
    out, ran = run_with(t, av, j, core, ["ок", "", "ок"])
    assert ran == [1, 2] and "ни навык, ни ИИ не ответили" in out
    out, ran = run_with(t, av, j, core, ["Не открыл чат «Ахмад»: нет такого чата.", "ок"])
    assert ran == [1] and out.startswith("Шаг 1 из 2")


def test_a_step_that_needs_yes_pauses_the_chain():
    core, t, al, av, j = env()
    out, ran = run_with(t, av, j, core, ["ок", "Удалить 3 файла? Скажите «да».", "ок"], pending_at=2)
    assert ran == [1, 2] and "ждёт вашего ответа" in out and "не запускал" in out
    assert not [d for d in j.recent() if d.module == "teach.chain"], "ожидание «Да» — не косяк"


def test_stop_between_steps():
    core, t, al, av, j = env()
    steps = ["шаг 1", "шаг 2", "шаг 3"]

    def route(text, *a):
        if text == "шаг 1":
            t.STOP.set()
        return "ок"
    with mock.patch.object(av, "get_journal", return_value=j), mock.patch.object(core, "route", route):
        original = t.STOP.clear
        with mock.patch.object(t.STOP, "clear", original):
            out = t.run_chain(steps, name="утро")
    assert out.startswith("Остановил задачу «утро» перед шагом 2 из 3"), out


def test_dry_run_check_and_unknown_task():
    core, t, al, av, j = env()
    say(core, "Научись задаче вечер: сколько времени, потом какое сегодня число")
    r = say(core, "Проверь задачу вечер")
    assert r.startswith("Задача «вечер», ничего не выполняю") and "1) «сколько времени»" in r and "2) «какое сегодня число»" in r
    assert "у меня нет" in say(core, "Проверь задачу полёт")
    assert say(core, "Останови задачу") == "Остановлю задачу перед следующим шагом." and t.STOP.is_set()


def test_a_crashing_skill_is_marked_failed_and_the_flag_resets():
    core, *_ = env()

    class Sk:
        name = "x.y"
    ctx = core.Ctx(text="t", lang="ru", match=None, norm="t")
    core.skill_failed(Sk(), ctx, RuntimeError("boom"))
    assert core.LAST_ACTION["failed"] is True
    say(core, "сколько времени")
    assert core.LAST_ACTION["failed"] is False


def test_onboarding_has_a_keys_step_and_settings_have_the_cloud_token():
    js = (ROOT / "web" / "jv-settings.js").read_text(encoding="utf-8")
    assert '...(ONB.cloud ? ["Ключи и облако"] : [])' in js, "шаг ключей только при выборе облака"
    assert re.search(r'id="onbGroq" type="password"', js) and re.search(r'id="onbNode" type="password"', js)
    assert 'api("/api/keys", "POST", { name: "groq"' in js and 'api("/api/cloud/connect", "POST", { token: v })' in js
    assert 'if (s === 3' not in js and 'nm === "Ваш город"' in js, "шаги по именам: вставка шага не сдвигает остальные"
    assert 'id="cnTok"' in js and "/api/cloud/status" in js
    assert '$("#onbGroq").value = ""' in js and '$("#cnTok").value = ""' in js, "ключ не остаётся в поле после сохранения"


def test_built_in_programs_are_never_played_as_an_artist():
    """Живая проверка нашла: «включи блокнот» без собранного списка программ уходил в music.artist."""
    core, *_ = env()
    mu = sys.modules["jarvis_plugin_music"]
    sk = next(x for x in core.SKILLS if x.name == "music.artist")
    with mock.patch.object(mu, "play", lambda q, **k: "PLAY " + q):
        for text, want in (("Включи блокнот", None), ("Включи калькулятор", None), ("Включи проводник", None),
                           ("Включи Скриптонит", "PLAY скриптонит"), ("Поставь Imagine Dragons", "PLAY imagine dragons")):
            n = core.normalize(text, "ru")
            got = sk.handler(core.Ctx(text=text, lang="ru", match=sk.patterns["ru"][0].search(n), norm=n))
            assert got == want, (text, got)


if __name__ == "__main__":
    n = 0
    for name, fn in list(globals().items()):
        if name.startswith("test_") and callable(fn):
            fn()
            print("OK  ", name)
            n += 1
    print(f"stage58: all {n} passed")
