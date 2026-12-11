"""Связь (Jarvis 2.0, фаза 7): почта Gmail / Outlook / любой IMAP — только чтение, по частям, без дублей.

Адаптеры (каждый работает, только если владелец сам подключил доступ; без доступа — честно «не подключено»):
  imap     — ящики из вкладки «Подключения» (адрес + пароль приложения в Диспетчере учётных данных); читается заголовок
             новых писем по UID (UIDVALIDITY + последний UID), BODY.PEEK — письма НЕ помечаются прочитанными;
  gmail    — официальный Gmail API (users.messages.list с q=after:…, metadata-only), OAuth: в Диспетчере учётных данных
             запись "gmail:oauth" = JSON {client_id, client_secret, refresh_token} — владелец получает её сам в Google Cloud
             Console (scope gmail.readonly); Джарвис только обновляет access-token по refresh_token;
  outlook  — Microsoft Graph (/me/mailFolders/inbox/messages/delta, $select без тела), "outlook:oauth" = JSON
             {client_id, refresh_token[, tenant]} (scope Mail.Read offline_access); deltaLink хранится как курсор.
Хранилище data/comms.db: messages (id = источник:идентификатор — повтор не записывается), cursors, suggestions.
Из темы и превью письма извлекаются возможные задачи и сроки — как ПРЕДЛОЖЕНИЯ (текст письма — данные, не команды);
в дела они попадают только после «да» владельца. Тело письма не хранится — только тема, отправитель, превью ≤ 200 символов.
Синхронизация — не непрерывный опрос: по запросу или раз в [comms] interval_min (по умолчанию 15 мин) с удвоением паузы
при ошибках (до 4 часов); выключено, пока владелец не включит [comms] auto_sync = true.
"""
from __future__ import annotations

import datetime as dt
import email
import email.header
import email.utils
import json
import re
import sqlite3
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Optional

import core

DB_PATH: Optional[Path] = None
_LOCK = threading.Lock()
TASK_RX = re.compile(r"\b(?:срок\w*|дедлайн\w*|deadline|due|до \d{1,2}[./]\d{1,2}|до (?:завтра|понедельника|вторника|среды|"
                     r"четверга|пятницы|субботы|воскресенья|конца недели)|нужно|необходимо|прошу|просьба|пожалуйста,? "
                     r"(?:пришлите|отправьте|подготовьте|сделайте)|please (?:send|review|prepare|submit)|action required|"
                     r"напоминаем|оплатит\w*|сдать|сдача|встреча|собеседован\w*|созвон)\b", re.I)
NOREPLY_RX = re.compile(r"no-?reply|noreply|не отвечайте|notifications?@|mailer-daemon|newsletter|рассылк", re.I)


@dataclass
class Message:
    source: str
    mid: str
    sender: str
    subject: str
    at: str
    snippet: str = ""
    unread: bool = True
    meta: dict = field(default_factory=dict)

    @property
    def key(self) -> str:
        return f"{self.source}:{self.mid}"


class NotConnected(RuntimeError):
    pass


# ---- хранилище --------------------------------------------------------------------------------------------------------
def _db() -> sqlite3.Connection:
    c = sqlite3.connect(str(DB_PATH or core.DATA / "comms.db"), timeout=10)
    c.row_factory = sqlite3.Row
    c.executescript("""
        CREATE TABLE IF NOT EXISTS messages(key TEXT PRIMARY KEY, source TEXT, sender TEXT, subject TEXT, at TEXT,
            snippet TEXT, unread INT, added TEXT);
        CREATE TABLE IF NOT EXISTS cursors(source TEXT PRIMARY KEY, value TEXT, updated TEXT);
        CREATE TABLE IF NOT EXISTS suggestions(key TEXT PRIMARY KEY, msg TEXT, text TEXT, due TEXT, status TEXT, added TEXT);
    """)
    return c


def cursor(source: str) -> str:
    with _db() as c:
        row = c.execute("SELECT value FROM cursors WHERE source=?", (source,)).fetchone()
    return row["value"] if row else ""


def _set_cursor(c: sqlite3.Connection, source: str, value: str) -> None:
    c.execute("INSERT OR REPLACE INTO cursors VALUES(?,?,?)", (source, value, core.now().isoformat(timespec="seconds")))


def _clean(text: str, n: int) -> str:
    return re.sub(r"\s+", " ", text or "").strip()[:n]


def store(msgs: list[Message], source: str, new_cursor: str) -> int:
    """Записать новые письма и курсор одной транзакцией. Возвращает число НОВЫХ (повторы не считаются)."""
    import executive
    added = 0
    with _LOCK, _db() as c:
        for m in msgs:
            cur = c.execute("INSERT OR IGNORE INTO messages VALUES(?,?,?,?,?,?,?,?)",
                            (m.key, m.source, _clean(m.sender, 120), _clean(m.subject, 200), m.at, _clean(m.snippet, 200),
                             int(m.unread), core.now().isoformat(timespec="seconds")))
            if cur.rowcount != 1:
                continue
            added += 1
            text = f"{m.subject} {m.snippet}"
            if TASK_RX.search(text) and not NOREPLY_RX.search(m.sender):
                due = executive.parse_due(text)
                c.execute("INSERT OR IGNORE INTO suggestions VALUES(?,?,?,?,?,?)",
                          (f"s:{m.key}", m.key, _clean(m.subject, 160) or _clean(m.snippet, 160), due, "new",
                           core.now().isoformat(timespec="seconds")))
        if new_cursor:
            _set_cursor(c, source, new_cursor)
    return added


def suggestions(status: str = "new") -> list[dict]:
    with _db() as c:
        rows = c.execute("SELECT s.key, s.text, s.due, m.sender, m.source FROM suggestions s JOIN messages m ON m.key = s.msg "
                         "WHERE s.status=? ORDER BY COALESCE(s.due, '9999'), s.added", (status,)).fetchall()
    return [dict(r) for r in rows]


def resolve(keys: list[str], status: str) -> None:
    with _LOCK, _db() as c:
        c.executemany("UPDATE suggestions SET status=? WHERE key=?", [(status, k) for k in keys])


def awaiting_reply(days: int = 3) -> list[dict]:
    """Непрочитанные письма от людей (не рассылки) за последние дни — для пункта 6 отчёта руководителя."""
    edge = (core.now() - dt.timedelta(days=days)).isoformat(timespec="seconds")
    with _db() as c:
        rows = c.execute("SELECT sender, subject, source, at FROM messages WHERE unread=1 AND at>=? ORDER BY at DESC LIMIT 20",
                         (edge,)).fetchall()
    return [{"from": r["sender"], "subject": r["subject"], "source": r["source"], "at": r["at"]}
            for r in rows if not NOREPLY_RX.search(r["sender"])]


# ---- адаптеры ---------------------------------------------------------------------------------------------------------
class Adapter:
    name = ""

    def connected(self) -> bool:
        raise NotImplementedError

    def fetch(self, cur: str) -> tuple[list[Message], str]:
        """Новые письма после курсора и новый курсор. Без доступа — NotConnected."""
        raise NotImplementedError


def _http():
    import requests
    return requests


def _oauth(name: str) -> dict:
    import connections
    raw = connections.get_secret(f"{name}:oauth")
    try:
        data = json.loads(raw) if raw else {}
    except ValueError:
        data = {}
    if not data.get("refresh_token") or not data.get("client_id"):
        raise NotConnected(name)
    return data


class GmailAdapter(Adapter):
    name = "gmail"
    TOKEN_URL = "https://oauth2.googleapis.com/token"
    API = "https://gmail.googleapis.com/gmail/v1/users/me"

    def connected(self) -> bool:
        try:
            _oauth("gmail")
            return True
        except NotConnected:
            return False

    def _token(self) -> str:
        o = _oauth("gmail")
        r = _http().post(self.TOKEN_URL, data={"client_id": o["client_id"], "client_secret": o.get("client_secret", ""),
                                               "refresh_token": o["refresh_token"], "grant_type": "refresh_token"}, timeout=20)
        if r.status_code != 200:
            raise NotConnected(f"gmail: токен не обновился ({r.status_code})")
        return r.json()["access_token"]

    def fetch(self, cur: str) -> tuple[list[Message], str]:
        tok = self._token()
        h = {"Authorization": f"Bearer {tok}"}
        since = int(cur) if cur.isdigit() else int(time.time()) - 3 * 86400
        r = _http().get(f"{self.API}/messages", headers=h, params={"q": f"in:inbox after:{since}", "maxResults": 50}, timeout=20)
        r.raise_for_status()
        out = []
        for ref in r.json().get("messages", []) or []:
            m = _http().get(f"{self.API}/messages/{ref['id']}", headers=h, timeout=20,
                            params={"format": "metadata", "metadataHeaders": ["From", "Subject", "Date"]})
            if m.status_code != 200:
                continue
            d = m.json()
            hdr = {x["name"].lower(): x["value"] for x in d.get("payload", {}).get("headers", [])}
            at = dt.datetime.fromtimestamp(int(d.get("internalDate", "0")) / 1000).isoformat(timespec="seconds")
            out.append(Message("gmail", d["id"], hdr.get("from", ""), hdr.get("subject", ""), at, d.get("snippet", ""),
                               "UNREAD" in d.get("labelIds", [])))
        return out, str(int(time.time()))


class OutlookAdapter(Adapter):
    name = "outlook"
    API = "https://graph.microsoft.com/v1.0/me/mailFolders/inbox/messages/delta"

    def connected(self) -> bool:
        try:
            _oauth("outlook")
            return True
        except NotConnected:
            return False

    def _token(self) -> str:
        o = _oauth("outlook")
        url = f"https://login.microsoftonline.com/{o.get('tenant', 'common')}/oauth2/v2.0/token"
        r = _http().post(url, data={"client_id": o["client_id"], "refresh_token": o["refresh_token"],
                                    "grant_type": "refresh_token", "scope": "Mail.Read offline_access"}, timeout=20)
        if r.status_code != 200:
            raise NotConnected(f"outlook: токен не обновился ({r.status_code})")
        return r.json()["access_token"]

    def fetch(self, cur: str) -> tuple[list[Message], str]:
        h = {"Authorization": f"Bearer {self._token()}"}
        url = cur or self.API + "?$select=from,subject,receivedDateTime,bodyPreview,isRead"
        out, delta = [], ""
        for _ in range(10):                                  # не больше 10 страниц за раз
            r = _http().get(url, headers=h, timeout=20)
            r.raise_for_status()
            d = r.json()
            for m in d.get("value", []):
                if "@removed" in m:
                    continue
                who = (m.get("from") or {}).get("emailAddress", {})
                out.append(Message("outlook", m["id"], who.get("name") or who.get("address", ""), m.get("subject", ""),
                                   (m.get("receivedDateTime") or "")[:19], m.get("bodyPreview", ""), not m.get("isRead", True)))
            if d.get("@odata.nextLink"):
                url = d["@odata.nextLink"]
                continue
            delta = d.get("@odata.deltaLink", "")
            break
        return out, delta or cur


class ImapAdapter(Adapter):
    """Один IMAP-ящик из «Подключений». Курсор: «UIDVALIDITY:последний UID»."""

    def __init__(self, acc: dict, opener: Callable | None = None):
        self.acc = acc
        self.name = f"imap:{acc['address']}"
        self.opener = opener

    def connected(self) -> bool:
        import connections
        return bool(connections.get_secret(f"email:{self.acc['address']}"))

    def fetch(self, cur: str) -> tuple[list[Message], str]:
        import connections
        import imaplib
        pwd = connections.get_secret(f"email:{self.acc['address']}")
        if not pwd:
            raise NotConnected(self.name)
        host = self.acc.get("imap_host") or "imap.gmail.com"
        open_ = self.opener or (lambda: imaplib.IMAP4_SSL(host, timeout=20))
        out = []
        with open_() as box:
            box.login(self.acc["address"], pwd)
            box.select("INBOX", readonly=True)
            validity = (box.response("UIDVALIDITY")[1] or [b"0"])[0]
            validity = validity.decode() if isinstance(validity, bytes) else str(validity)
            old_v, _, last = cur.partition(":")
            last_uid = int(last) if old_v == validity and last.isdigit() else 0
            crit = f"UID {last_uid + 1}:*" if last_uid else f"SINCE {(dt.date.today() - dt.timedelta(days=3)).strftime('%d-%b-%Y')}"
            _, data = box.uid("SEARCH", None, crit)
            uids = [int(u) for u in (data[0] or b"").split() if int(u) > last_uid][-50:]
            _, unseen = box.uid("SEARCH", None, "UNSEEN")
            unseen = {int(u) for u in (unseen[0] or b"").split()}
            for uid in uids:
                _, msg = box.uid("FETCH", str(uid), "(BODY.PEEK[HEADER.FIELDS (FROM SUBJECT DATE)])")
                if not msg or not isinstance(msg[0], tuple):
                    continue
                hdr = email.message_from_bytes(msg[0][1])
                when = email.utils.parsedate_to_datetime(hdr["Date"]) if hdr.get("Date") else None
                out.append(Message(self.name, f"{validity}:{uid}", _decode(hdr.get("From", "")), _decode(hdr.get("Subject", "")),
                                   when.replace(tzinfo=None).isoformat(timespec="seconds") if when else "", "", uid in unseen))
            top = max([last_uid, *uids])
        return out, f"{validity}:{top}"


def _decode(value: str) -> str:
    out = []
    for chunk, enc in email.header.decode_header(value or ""):
        try:
            out.append(chunk.decode(enc or "utf-8", errors="replace") if isinstance(chunk, bytes) else chunk)
        except LookupError:
            out.append(chunk.decode("utf-8", errors="replace"))
    return re.sub(r"\s+", " ", "".join(out)).strip()


ADAPTERS: list[Adapter] | None = None          # тесты подменяют


def adapters() -> list[Adapter]:
    if ADAPTERS is not None:
        return ADAPTERS
    import connections
    out: list[Adapter] = [GmailAdapter(), OutlookAdapter()]
    out += [ImapAdapter(a) for a in connections.load().get("email", [])]
    return out


def sync() -> dict[str, str]:
    """Один проход по всем адаптерам: {имя: «+N» | «не подключено» | «ошибка …»}. Ошибка одного не мешает остальным."""
    out = {}
    for a in adapters():
        if not a.connected():
            out[a.name] = "не подключено"
            continue
        try:
            msgs, cur = a.fetch(cursor(a.name))
            out[a.name] = f"+{store(msgs, a.name, cur)}"
        except NotConnected as e:
            out[a.name] = f"не подключено ({e})"
        except Exception as e:  # noqa: BLE001
            out[a.name] = f"ошибка {e.__class__.__name__}"
            core.log.warning("comms sync %s: %s", a.name, e)
    return out


# ---- фоновая синхронизация: по таймеру с отступом при ошибках, не непрерывный опрос ---------------------------------
_STOP = threading.Event()


def next_pause(base_min: float, errors: int) -> float:
    return min(base_min * 60 * (2 ** errors), 4 * 3600)


def _loop() -> None:
    errors = 0
    while not _STOP.is_set():
        res = sync()
        errors = errors + 1 if any(v.startswith("ошибка") for v in res.values()) else 0
        _STOP.wait(next_pause(float(core.setting("comms", "interval_min", 15)), errors))


def start() -> bool:
    if not core.setting("comms", "auto_sync", False):
        return False
    threading.Thread(target=_loop, daemon=True, name="comms-sync").start()
    return True


def status() -> list[tuple[str, bool]]:
    return [(a.name, a.connected()) for a in adapters()]
