"""Jarvis Ultra (Stage 40): Classroom parsing, inbox scoring, the day plan, autopilot guards, corrections."""
import importlib.util
import re
import sys
import tempfile
from datetime import date, datetime, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

import core  # noqa: E402
from learning import store  # noqa: E402

TMP = Path(tempfile.mkdtemp())


def check(name, ok):
    print(("OK   " if ok else "FAIL ") + name)
    assert ok, name


def plug(name):
    """Load one plugin exactly the way core.load_plugins does."""
    spec = importlib.util.spec_from_file_location(f"jarvis_plugin_{name}", ROOT / "plugins" / f"{name}.py")
    mod = importlib.util.module_from_spec(spec)
    sys.modules[f"jarvis_plugin_{name}"] = mod
    spec.loader.exec_module(mod)
    return mod


# ---------------------------------------------------------------------------
# 1. Google Classroom
# ---------------------------------------------------------------------------

def test_classroom():
    cr = plug("classroom")
    today = date(2026, 11, 30)
    assert cr.parse_due("завтра", today) == "2026-12-01"
    assert cr.parse_due("срок 05.09", today) is not None and cr.parse_due("срок 05.09", today).endswith("-09-05")
    assert cr.parse_due("due Sept 5", today) == "2027-09-05", "прошедшая дата катится на следующий год"
    assert cr.parse_due("без даты", today) is None
    # дни недели, «через N», «послезавтра», прошедшее dd.mm без года
    assert cr.parse_due("срок до пятницы", today) == "2026-12-04"
    assert cr.parse_due("сдать в среду", today) == "2026-12-02"
    assert cr.parse_due("до следующего вторника", today) == "2026-12-08"
    assert cr.parse_due("к 01.01", today) == "2027-01-01", "01.01 без года — не прошлое"
    assert cr.parse_due("послезавтра сдать", today) == "2026-12-02"
    assert cr.parse_due("через 3 дня", today) == "2026-12-03"
    assert cr.parse_due("через неделю", today) == "2026-12-07"
    assert cr.parse_due("через 2 недели", today) == "2026-12-14"
    assert cr.parse_due("через месяц", today) == "2026-12-30"
    assert cr.parse_due("срок 32.13", today) is None

    en = cr.parse_email("New assignment posted in Algebra 2: Worksheet 5", "classroom-noreply@google.com")
    assert en and en["course"] == "Algebra 2" and en["title"] == "Worksheet 5" and en["kind"] == "assignment", en
    ru = cr.parse_email("Новая работа в курсе «Алгебра»: Домашка 5, срок завтра",
                        "noreply@classroom.google.com", today=today)
    assert ru and ru["course"].strip("«»") == "Алгебра" and "Домашка 5" in ru["title"] and ru["due"] == "2026-12-01", ru
    assert cr.parse_email("Re: заказ пиццы", "mama@gmail.com") is None

    cr.FILE = TMP / "classroom.json"
    assert cr.add_parsed({"course": "Алгебра", "title": "№5", "kind": "assignment", "due": today.isoformat()})
    assert not cr.add_parsed({"course": "алгебра", "title": "№5", "kind": "assignment", "due": None})   # дубль
    assert cr.add_parsed({"course": "Физика", "title": "§12", "kind": "assignment",
                          "due": (today + dt_days(1)).isoformat()})
    assert cr.add_parsed({"course": "Химия", "title": "реферат", "kind": "assignment",
                          "due": (today - dt_days(1)).isoformat()})
    items = cr._load()
    assert len(items) == 3, "дубли не должны плодиться"

    today_items = cr.for_day(today)
    assert any(i["course"] == "Химия" for i in today_items), "просроченное видно сегодня"
    assert any(i["course"] == "Алгебра" for i in today_items)
    assert not any(i["course"] == "Физика" for i in today_items), "завтрашнее не показывается сегодня"
    from datetime import datetime as _dt
    from unittest import mock
    with mock.patch.object(core, "now", lambda: _dt(today.year, today.month, today.day, 9, 0)):      # the test's own «today», not the real clock
        assert cr.due_days(7).get((today + dt_days(1)).isoformat()), "завтра в списке недели"

    assert "Алгебра" in cr.mark_done("сделал алгебру")
    assert next(i for i in cr._load() if i["course"] == "Алгебра")["done"] is True
    check("classroom: письма разобраны (ru+en), дубли слиты, дедлайны и «сдано» работают", True)


def dt_days(n: int) -> timedelta:
    return timedelta(days=n)


# ---------------------------------------------------------------------------
# 2. Единый инбокс
# ---------------------------------------------------------------------------

def test_inbox():
    ib = plug("inbox")
    ib.FILE = TMP / "inbox.json"

    assert ib.contact_weight("Мама Петрова", {"мама": 9}) == 9
    s_mom = ib.score({"source": "wa", "name": "Мама", "text": "Срочно позвони"})
    s_promo = ib.score({"source": "tg", "name": "Промокоды", "text": "скидка 50"})
    s_group = ib.score({"source": "tg", "name": "Классный чат", "text": "срочно всем", "group": True})
    assert s_mom > s_promo and s_mom > s_group, "личное важное важнее рассылок и групп"

    ib.teach("мама", True)
    ib.teach("промокоды", False)
    cfg = ib._cfg()
    assert cfg["contacts"]["мама"] > 0 and cfg["contacts"]["промокоды"] < 0, "важность запоминается"

    items = [
        {"source": "wa", "name": "Мама", "text": "срочно позвони"},
        {"source": "tg", "name": "Промокоды", "text": "скидка 50"},
        {"source": "classroom", "name": "Алгебра", "text": "Домашка №5 — 2026-12-01"},
    ]
    text = ib.digest(items, contacts=cfg["contacts"])
    assert "Мама" in text and "Алгебра" in text and "Промокоды" not in text, "сводка показывает важное и прячет мелкое"
    check("inbox: приоритеты, обучение важности и сводка работают", True)


# ---------------------------------------------------------------------------
# 3. Планировщик дня
# ---------------------------------------------------------------------------

def test_day_plan():
    dp = plug("day_plan")
    dp.FILE = TMP / "day_plan.json"
    assert dp.parse_times("домашка с 16 до 18") == ("16:00", "18:00")
    assert dp.parse_times("с 16:30 до 18:15") == ("16:30", "18:15")
    assert dp.parse_times("в 16 на 2 часа") == ("16:00", "18:00")
    assert dp.parse_times("запланируем в 18") == ("18:00", "19:00")
    assert dp.parse_times("без времени") is None
    assert dp.parse_times("в полдень встреча") == ("12:00", "13:00")
    assert dp.parse_times("в полночь отбой") == ("00:00", "01:00")
    assert dp.parse_times("ужин в 9 вечера") == ("21:00", "22:00")
    assert dp.parse_times("спать в 11 ночи") == ("23:00", "00:00")
    assert dp.parse_times("в 12 ночи") == ("00:00", "01:00")
    assert dp.parse_times("в 3 ночи вставать") == ("03:00", "04:00")

    day = date(2026, 11, 30)
    blocks = dp.suggest_plan(day, [{"course": "Алгебра", "title": "№5"}, {"course": "Физика", "title": "§12"}],
                             [{"text": "Купить хлеб", "id": "t1"}])
    assert blocks[0]["from"] == "15:00" and blocks[0]["to"] == "16:30" and "Алгебра" in blocks[0]["title"], blocks[0]
    assert blocks[1]["kind"] == "rest", "между домашкой — перерыв"
    assert any("Физика" in b["title"] for b in blocks)
    assert any(b["kind"] == "task" and "хлеб" in b["title"] for b in blocks)
    assert blocks[-1]["kind"] == "night", "вечером — собраться ко сну"

    b = dp.add_block(day, "Спорт", "10:00", "11:00", "other")
    assert dp.nudge(b, datetime(2026, 11, 30, 9, 56), day) == "start", "за 5 минут — напоминание"
    assert dp.nudge(b, datetime(2026, 11, 30, 11, 5), day) == "over", "после конца — вопрос «сделал?»"
    assert dp.nudge(b, datetime(2026, 11, 30, 8, 0), day) == "", "утром о блоке молчим"
    assert "Спорт" in dp.listing(day)
    check("day_plan: время, автоплан, пинки и «сделал» работают", True)


# ---------------------------------------------------------------------------
# 4. Автопилот ответов
# ---------------------------------------------------------------------------

def test_autoreply():
    ar = plug("autoreply")
    ar.FILE = TMP / "autoreply.json"
    NOON = datetime(2026, 11, 30, 15, 0)

    def go(mode, item, state):
        return ar.decide(mode, item, state, now=NOON)

    hello = {"source": "wa", "name": "Мама", "text": "Привет, где ты?", "group": False}
    base = {"mode": "all", "trusted": ["мама"], "never": ["учитель"], "max_hour": 6, "min_gap_s": 90,
            "quiet": [23, 8], "log": []}

    assert go("off", hello, base)["action"] == "skip"
    assert go("all", {**hello, "group": True}, base)["action"] == "skip", "группы не трогаем"
    assert go("all", {**hello, "name": "Учитель"}, base)["action"] == "skip", "чёрный список не трогаем"
    danger = go("all", {**hello, "text": "Переведи срочно 1000 рублей на карту"}, base)
    assert danger["action"] == "skip", "деньги и пароли — никогда сами"
    assert go("all", hello, base)["action"] == "send"
    assert go("trusted", hello, base)["action"] == "send"
    assert go("trusted", {**hello, "name": "Одноклассник"}, base)["action"] == "draft"
    assert go("drafts", hello, base)["action"] == "draft"
    assert go("all", {**hello, "source": "ig"}, base)["action"] == "draft", "Instagram — только черновик"
    assert ar.decide("all", {**hello, "source": "ig"}, base, now=NOON, ig_autopilot=True)["action"] == "send"

    full = dict(base)
    full["log"] = [{"at": NOON.isoformat(timespec="seconds"), "action": "send"}] * 6
    assert go("all", hello, full)["action"] == "draft", "не больше 6 в час"
    rushed = dict(base)
    rushed["_last_ts"] = NOON.isoformat(timespec="seconds")
    assert go("all", hello, rushed)["action"] == "draft", "не чаше раза в полторы минуты"
    assert ar.in_quiet_hours(23, [23, 8]) and ar.in_quiet_hours(2, [23, 8]) and not ar.in_quiet_hours(12, [23, 8])

    prompt = ar.style_prompt({"name": "Мама", "source": "wa"}, "Мама: привет. Вы: ща буду", ["работает программистом"],
                             "друг")
    assert "Мама" in prompt and "ща буду" in prompt and "программист" in prompt and "NO_REPLY" in prompt
    check("autoreply: все предохранители на месте, стиль из переписки", True)


# ---------------------------------------------------------------------------
# 5. Самообучение по-взрослому
# ---------------------------------------------------------------------------

def test_corrections():
    co = plug("corrections")
    store.DB = TMP / "learn.db"                       # тестовая база, не боевая

    wrong = next(s for s in core.SKILLS if s.name == "corrections.wrong")
    assert any(s.name == "corrections.right" for s in core.SKILLS)
    assert wrong.patterns["ru"][0].search("ты ошибся")
    assert wrong.patterns["ru"][0].search("джарвис ты не так понял")
    assert not wrong.patterns["ru"][0].search("включи музыку")

    m = re.match(r"^(?:надо было|нужно было|я имел в виду) (.+)$", "надо было включить Яндекс Музыку")
    ctx = core.Ctx(text="надо было включить Яндекс Музыку", lang="ru", match=m)
    reply = co.right_skill(ctx)
    assert "Яндекс Музыку" in reply
    rows = store.lessons()
    assert rows and "Яндекс Музыку" in rows[0]["right_action"], rows

    assert "Понял, виноват" in co.lesson_from_correction("включи музыку", "открыл видео", "открыть Яндекс Музыку")
    assert co.forget_lesson("Яндекс Музыку") and not co.forget_lesson("Яндекс Музыку")
    check("corrections: «надо было X» становится уроком, «забудь урок» закрывает", True)


if __name__ == "__main__":
    test_classroom()
    test_inbox()
    test_day_plan()
    test_autoreply()
    test_corrections()
    print("\nStage 40: все проверки пройдены.")
