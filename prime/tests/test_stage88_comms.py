"""Stage 88 (Jarvis 2.0, фаза 7): почта только на чтение, по частям, без дублей; задачи из писем — предложения.

Сеть и ящики поддельные: IMAP — фальшивый объект, Gmail / Outlook — подменённый HTTP, OAuth — подменённый секрет.
"""
import datetime as dt
import json
import sys
import tempfile
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "prime" / "tests"))

import skill_sweep  # noqa: E402,F401
import core  # noqa: E402
import comms_sync as cs  # noqa: E402
import executive as ex  # noqa: E402

FAILS: list[str] = []
TMP = Path(tempfile.mkdtemp(prefix="jarvis88_"))
NOW = dt.datetime(2026, 12, 12, 9, 0)


def check(name, ok, detail=""):
    print(("OK   " if ok else "FAIL ") + name + (f" — {detail}" if detail and not ok else ""), flush=True)
    if not ok:
        FAILS.append(name)


def say(text):
    return core.route(text, "ru", "текст", core.CONFIG)


def hdr(frm, subj, date="Fri, 11 Dec 2026 10:00:00 +0000"):
    return f"From: {frm}\r\nSubject: {subj}\r\nDate: {date}\r\n\r\n".encode()


class FakeBox:
    """IMAP-ящик: UID → заголовок. Помнит, просили ли тело/флаги (нельзя помечать прочитанным)."""

    def __init__(self, mails, validity="7", unseen=()):
        self.mails, self.validity, self.unseen, self.cmds = mails, validity, set(unseen), []

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def login(self, *a):
        self.cmds.append("LOGIN")

    def select(self, box, readonly=False):
        self.cmds.append(f"SELECT readonly={readonly}")

    def response(self, name):
        return name, [self.validity.encode()]

    def uid(self, cmd, *args):
        self.cmds.append(f"{cmd} {' '.join(str(a) for a in args if a)}")
        if cmd == "SEARCH":
            crit = args[-1]
            if crit == "UNSEEN":
                return "OK", [" ".join(map(str, sorted(self.unseen))).encode()]
            if crit.startswith("UID "):
                lo = int(crit.split()[1].split(":")[0])
                return "OK", [" ".join(str(u) for u in sorted(self.mails) if u >= lo).encode()]
            return "OK", [" ".join(map(str, sorted(self.mails))).encode()]
        if cmd == "FETCH":
            return "OK", [(b"x", self.mails[int(args[0])])]
        return "NO", []


def main():
    cs.DB_PATH = TMP / "comms.db"
    ex.PATH = TMP / "projects.json"
    secrets = {"email:me@mail.example": "app-pass"}
    with mock.patch("connections.get_secret", lambda k: secrets.get(k, "")), mock.patch.object(core, "now", lambda: NOW):
        box = FakeBox({101: hdr("Иван <ivan@corp.example>", "Пришлите отчёт до 15.12"),
                       102: hdr("noreply@shop.example", "Напоминаем оплатить заказ"),
                       103: hdr("Анна <anna@corp.example>", "Привет, как дела")}, unseen={101, 103})
        imap = cs.ImapAdapter({"address": "me@mail.example", "imap_host": "imap.mail.example"}, opener=lambda: box)
        cs.ADAPTERS = [imap, cs.GmailAdapter(), cs.OutlookAdapter()]

        res = cs.sync()
        check("IMAP: 3 новых письма", res[imap.name] == "+3", res)
        check("Gmail/Outlook без OAuth → «не подключено», без ошибок", res["gmail"] == "не подключено" and res["outlook"] == "не подключено", res)
        check("ящик открыт только на чтение, письма через BODY.PEEK",
              "SELECT readonly=True" in box.cmds and all("PEEK" in c for c in box.cmds if c.startswith("FETCH")), box.cmds)
        check("курсор = UIDVALIDITY:последний UID", cs.cursor(imap.name) == "7:103", cs.cursor(imap.name))
        res = cs.sync()
        check("повторный проход: новых нет, дублей нет", res[imap.name] == "+0", res)
        box.mails[104] = hdr("Пётр <petr@corp.example>", "Созвон завтра по проекту")
        res = cs.sync()
        check("инкрементально: только новое письмо", res[imap.name] == "+1" and cs.cursor(imap.name) == "7:104", res)
        box.validity = "8"
        res = cs.sync()
        check("сменился UIDVALIDITY → перечитан ящик, но письма с новым id (старые записи не трогаются)",
              res[imap.name] == "+4" and cs.cursor(imap.name) == "8:104", res)

        s = cs.suggestions()
        texts = [x["text"] for x in s]
        check("задача со сроком найдена в письме Ивана", any("отчёт" in t and x["due"] == "2026-12-15" for t, x in zip(texts, s)), s)
        check("рассылка noreply не превращается в задачу", not any("оплатить" in t for t in texts), texts)
        check("«привет, как дела» — не задача", not any("Привет" in t for t in texts), texts)
        aw = cs.awaiting_reply()
        check("ждут ответа: непрочитанные от людей", any("Пришлите отчёт" in m["subject"] for m in aw)
              and not any("noreply" in m["from"] for m in aw), aw)

        # Gmail через официальный API
        secrets["gmail:oauth"] = json.dumps({"client_id": "cid", "client_secret": "cs", "refresh_token": "rt"})
        calls = []

        def fake_post(url, data=None, timeout=None):
            calls.append(("POST", url, data))
            return SimpleNamespace(status_code=200, json=lambda: {"access_token": "AT"})

        def fake_get(url, headers=None, params=None, timeout=None):
            calls.append(("GET", url, params, headers))
            if url.endswith("/messages"):
                return SimpleNamespace(status_code=200, raise_for_status=lambda: None,
                                       json=lambda: {"messages": [{"id": "g1"}, {"id": "g2"}]})
            mid = url.rsplit("/", 1)[1]
            return SimpleNamespace(status_code=200, json=lambda: {
                "id": mid, "internalDate": str(int(NOW.timestamp() * 1000)), "labelIds": ["INBOX", "UNREAD"],
                "snippet": "Нужно подписать договор до пятницы" if mid == "g1" else "Фото с выходных",
                "payload": {"headers": [{"name": "From", "value": "Юрист <law@corp.example>"},
                                        {"name": "Subject", "value": "Договор" if mid == "g1" else "Фото"}]}})
        http = SimpleNamespace(post=fake_post, get=fake_get)
        with mock.patch.object(cs, "_http", lambda: http):
            res = cs.sync()
        check("Gmail: 2 письма через API", res["gmail"] == "+2", res)
        check("Gmail: токен обновлён по refresh_token, запрос metadata без тела",
              calls[0][0] == "POST" and calls[0][2]["grant_type"] == "refresh_token"
              and all(c[2].get("format") == "metadata" for c in calls if c[0] == "GET" and c[1].endswith(("g1", "g2"))), calls[:3])
        check("Gmail: «нужно подписать договор» → предложение", any("Договор" in x["text"] for x in cs.suggestions()))

        # Outlook: delta с двумя страницами
        secrets["outlook:oauth"] = json.dumps({"client_id": "cid", "refresh_token": "rt"})
        pages = {"first": {"value": [{"id": "o1", "subject": "Встреча в понедельник", "bodyPreview": "", "isRead": False,
                                      "receivedDateTime": "2026-12-12T08:00:00Z", "from": {"emailAddress": {"name": "Босс"}}}],
                           "@odata.nextLink": "https://graph.example/next"},
                 "next": {"value": [{"id": "o2", "@removed": {"reason": "deleted"}}], "@odata.deltaLink": "https://graph.example/delta1"}}
        seen = []

        def o_get(url, headers=None, params=None, timeout=None):
            seen.append(url)
            d = pages["next"] if url.endswith("/next") else pages["first"]
            return SimpleNamespace(status_code=200, raise_for_status=lambda: None, json=lambda: d)
        with mock.patch.object(cs, "_http", lambda: SimpleNamespace(post=fake_post, get=o_get)):
            res = cs.sync()
            check("Outlook: 1 письмо (удалённое пропущено), курсор — deltaLink",
                  res["outlook"] == "+1" and cs.cursor("outlook") == "https://graph.example/delta1", res)
            cs.sync()
            check("Outlook: следующий проход идёт по deltaLink", "https://graph.example/delta1" in seen, seen)

        # сбой одного адаптера не роняет остальные
        bad = SimpleNamespace(name="bad", connected=lambda: True, fetch=lambda c: (_ for _ in ()).throw(TimeoutError()))
        cs.ADAPTERS.append(bad)
        res = cs.sync()
        check("ошибка одного источника изолирована", res["bad"] == "ошибка TimeoutError" and res[imap.name] == "+0", res)
        cs.ADAPTERS.pop()
        check("пауза удваивается при ошибках и не больше 4 ч",
              cs.next_pause(15, 0) == 900 and cs.next_pause(15, 2) == 3600 and cs.next_pause(15, 10) == 4 * 3600)
        check("фоновая синхронизация выключена по умолчанию", cs.start() is False)

        # голос
        r = say("Что из почты нужно сделать")
        check("«Что из почты нужно сделать» — список предложений", "предложения" in r and "Пришлите отчёт" in r, r)
        added = []
        fake_tasks = SimpleNamespace(add_task=lambda text, due=None: added.append((text, due)))
        with mock.patch.dict(sys.modules, {"jarvis_plugin_tasks": fake_tasks}):
            n = len(cs.suggestions())
            r = say("Добавь задачи из почты в дела")
            check("перенос в дела спрашивает «да»", "Да или нет" in r and not added, r)
            r = say("да")
            check("после «да» задачи в делах, предложения закрыты", len(added) == n and not cs.suggestions()
                  and any(d and d.date() == dt.date(2026, 12, 15) for _, d in added), (r, added))
        r = say("Что из почты нужно сделать")
        check("после переноса — новых нет", "нет" in r, r)
        r = say("Какие ящики подключены")
        check("статус ящиков", "Подключено" in r and "gmail" in r, r)
        ex.MESSAGE_SOURCES[:] = [lambda: cs.awaiting_reply()]
        sec = ex.report(NOW)
        check("отчёт руководителя: пункт 6 из почты", any("Пришлите отчёт" in s for s in sec["Ждут ответа"]), sec["Ждут ответа"])
        ex.MESSAGE_SOURCES[:] = [lambda: None]
        check("отчёт: источник не подключён → честно", ex.report(NOW)["Ждут ответа"] == ["почта не подключена — проверить не могу"])
        ex.MESSAGE_SOURCES.clear()

        cs.ADAPTERS = []
        r = say("Синхронизируй почту")
        check("ничего не подключено → объясняет, как подключить", "не подключена" in r and "OAuth" in r, r)
    with __import__("sqlite3").connect(TMP / "comms.db") as c:
        cols = [r[1] for r in c.execute("PRAGMA table_info(messages)")]
    check("тело письма не хранится", "body" not in cols and "snippet" in cols, cols)
    cs.ADAPTERS = None
    cs.DB_PATH = None
    ex.PATH = None
    print("stage 88:", "OK" if not FAILS else f"FAIL ({len(FAILS)}): {FAILS}")
    return 1 if FAILS else 0


if __name__ == "__main__":
    sys.exit(main())
