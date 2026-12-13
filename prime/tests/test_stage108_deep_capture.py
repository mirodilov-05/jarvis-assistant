"""Stage 108: глубокий сбор дел — все новые сообщения с прошлой проверки, а не одно последнее непрочитанное.

Telegram: все входящие личных чатов новее курсора, в том числе прочитанные на телефоне; свои, боты, группы — нет;
отметка «прочитано» не ставится. WhatsApp: из хранилища моста, группы и свои — нет. Почта: письма по UID с текстом
(тема + текст), курсор UID сдвигается. Первый запуск — только сутки. Второй проход без новых сообщений — пусто.
Дело из середины переписки и из текста письма попадает в дела со сроком.
"""
import datetime as dt
import email
import json
import sys
import tempfile
import time
import types
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "prime" / "tests"))

import skill_sweep  # noqa: E402,F401
import core  # noqa: E402
import capture  # noqa: E402

FAILS: list[str] = []
TMP = Path(tempfile.mkdtemp(prefix="jarvis108_"))


def check(name, ok, detail=""):
    print(("OK   " if ok else "FAIL ") + name + (f" — {detail}" if detail and not ok else ""), flush=True)
    if not ok:
        FAILS.append(name)


class Dlg:
    def __init__(self, name, ts, msgs, is_user=True, bot=False):
        self.name, self.is_user, self.archived = name, is_user, False
        self.entity = types.SimpleNamespace(bot=bot)
        self.date = dt.datetime.fromtimestamp(ts, dt.timezone.utc)
        self.msgs = msgs


class Msg:
    def __init__(self, text, ts, out=False):
        self.message, self.out = text, out
        self.date = dt.datetime.fromtimestamp(ts, dt.timezone.utc)


def main():
    core.load_plugins()
    tg = sys.modules["jarvis_plugin_telegram"]
    mail = sys.modules["jarvis_plugin_email_imap"]
    now = time.time()
    dialogs = [
        Dlg("Староста", now - 60, [Msg("ок, спасибо", now - 60), Msg("Кстати, курсовую сдать до пятницы", now - 300),
                                   Msg("привет", now - 400), Msg("старое", now - 3 * 86400)]),
        Dlg("Группа 101", now - 30, [Msg("экзамен завтра", now - 30)], is_user=False),
        Dlg("SomeBot", now - 20, [Msg("оплатить подписку до завтра", now - 20)], bot=True),
        Dlg("Я сам", now - 10, [Msg("надо купить хлеб завтра", now - 10, out=True)]),
    ]
    acked = []

    class Client:
        async def get_dialogs(self, limit):
            return dialogs

        async def get_messages(self, entity, limit):
            return next(d.msgs for d in dialogs if d.entity is entity)[:limit]

        async def send_read_acknowledge(self, *a):
            acked.append(a)

    def fake_run(fn, timeout=60):
        coro = fn(Client())
        try:
            coro.send(None)
        except StopIteration as stop:
            return stop.value
    with mock.patch.object(tg, "run", fake_run):
        got = tg.recent_messages(now - 86400)
    check("Telegram: все новые входящие из личных чатов, в том числе не последние", [m["text"] for m in got] ==
          ["ок, спасибо", "Кстати, курсовую сдать до пятницы", "привет"], [m["text"] for m in got])
    check("Telegram: группы, боты, свои и старые — нет; «прочитано» не ставится", not acked)

    m = email.message_from_bytes("Content-Type: text/html; charset=utf-8\nContent-Transfer-Encoding: 8bit\n\n<p>Здравствуйте!</p><style>x{}</style><p>Отчёт сдать до 20.12</p>".encode("utf-8"))
    check("почта: текст из HTML без разметки", mail._body_text(m) == "Здравствуйте! Отчёт сдать до 20.12", mail._body_text(m))

    capture.PATH = TMP / "capture.json"
    capture.WA_STORE = TMP / "wa.json"
    capture.WA_STORE.write_text(json.dumps({"chats": {
        "998901@s.whatsapp.net": {"name": None, "messages": [{"fromMe": False, "text": "Принеси паспорт в понедельник", "ts": now - 100},
                                                            {"fromMe": True, "text": "ок", "ts": now - 50}]},
        "123@g.us": {"name": "Курс", "messages": [{"fromMe": False, "text": "контрольная в среду", "ts": now - 90}]}},
        "contacts": {"998901@s.whatsapp.net": {"notify": "Ахмад"}}}), encoding="utf-8")
    mails = [{"from": "Деканат", "subject": "Важно", "text": "Необходимо оплатить общежитие до 25.12.2026", "uid": 41}]
    asked_uid = []
    with mock.patch.object(tg, "connected", lambda: True), \
         mock.patch.object(tg, "recent_messages", lambda since: [{"name": "Староста", "text": "Кстати, курсовую сдать до пятницы",
                                                                  "ts": now - 300, "group": False}] if since < now - 300 else []), \
         mock.patch.object(mail, "new_messages", lambda acc, after: (asked_uid.append(after) or (mails if after < 41 else [], 41))), \
         mock.patch("connections.load", lambda: {"email": [{"address": "me@uni.uz"}]}), \
         mock.patch.object(sys.modules["jarvis_plugin_tasks"], "FILE", TMP / "tasks.json"), \
         mock.patch.object(capture, "tell", lambda *a, **k: True):
        d = capture.load()
        items = capture.gather(d)
        srcs = sorted({i["source"] for i in items})
        check("собраны Telegram, WhatsApp (личный, без своих и групп), почта с текстом",
              {"tg", "wa", "mail"} <= set(srcs) and any(i["source"] == "wa" and i["name"] == "Ахмад" and "паспорт" in i["text"] for i in items)
              and not any(i["source"] == "wa" and ("контрольная" in i["text"] or i["text"] == "ок") for i in items)
              and any(i["source"] == "mail" and "оплатить общежитие" in i["text"] for i in items), items)
        check("курсоры сдвинулись: Telegram, WhatsApp, UID почты", d["cursor"]["mail:me@uni.uz"] == 41 and d["cursor"]["tg"] >= now - 300
              and d["cursor"]["wa"] >= now - 100, d["cursor"])
        new = capture.scan(use_ai=False)            # настоящий проход: курсоры из файла (пробный их не сохранял)
        tasks = sys.modules["jarvis_plugin_tasks"].open_tasks()
        check("дело из середины переписки и из текста письма — в делах со сроком",
              any("курсовую" in t["text"] and t["due"] for t in tasks) and any("общежитие" in t["text"] and t["due"] for t in tasks),
              [(t["text"][:40], t["due"]) for t in tasks])
        again = capture.scan(use_ai=False)
        check("второй проход без новых сообщений — ничего нового", again == [] and asked_uid[-1] == 41, (again, asked_uid))
    d = {"cursor": {}}
    first = capture._cursor(d, "tg", time.time() - capture.FIRST_LOOK_H * 3600)
    check("первый запуск смотрит только последние сутки", now - first <= 24 * 3600 + 5)
    capture.PATH = None
    capture.WA_STORE = None
    print("stage 108:", "FAIL" if FAILS else "OK")
    sys.exit(1 if FAILS else 0)


if __name__ == "__main__":
    main()
