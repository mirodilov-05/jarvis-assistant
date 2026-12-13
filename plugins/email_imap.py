"""Email: unread mail from every connected mailbox (IMAP, read-only — nothing is
marked as read). Mailboxes are added in the app (Connections tab); passwords
live in Windows Credential Manager.
"""

import email
import email.header
import imaplib
import re
from concurrent.futures import ThreadPoolExecutor

import connections
from core import Ctx, skill

IMAP_HOSTS = {"gmail.com": "imap.gmail.com", "googlemail.com": "imap.gmail.com", "yandex.ru": "imap.yandex.ru",
              "ya.ru": "imap.yandex.ru", "mail.ru": "imap.mail.ru", "bk.ru": "imap.mail.ru", "inbox.ru": "imap.mail.ru",
              "list.ru": "imap.mail.ru", "outlook.com": "outlook.office365.com", "hotmail.com": "outlook.office365.com",
              "live.com": "outlook.office365.com", "icloud.com": "imap.mail.me.com", "yahoo.com": "imap.mail.yahoo.com"}


MX_PROVIDERS = [("google.com", "imap.gmail.com"), ("googlemail.com", "imap.gmail.com"),
                ("outlook.com", "outlook.office365.com"), ("yandex", "imap.yandex.ru"), ("mail.ru", "imap.mail.ru")]


def _mx(domain: str) -> str:
    """Mail servers of a domain (company / university addresses on Google Workspace, Microsoft 365…)."""
    import subprocess
    try:
        return subprocess.run(["nslookup", "-type=mx", domain], capture_output=True, text=True, timeout=6,
                              creationflags=subprocess.CREATE_NO_WINDOW).stdout.lower()
    except Exception:  # noqa: BLE001
        return ""


def guess_host(address: str) -> str:
    domain = address.split("@")[-1].lower()
    if domain in IMAP_HOSTS:
        return IMAP_HOSTS[domain]
    mx = _mx(domain)
    for marker, host in MX_PROVIDERS:
        if marker in mx:
            return host
    return "imap." + domain


def _decode(value: str) -> str:
    out = []
    for chunk, enc in email.header.decode_header(value or ""):
        try:
            out.append(chunk.decode(enc or "utf-8", errors="replace") if isinstance(chunk, bytes) else chunk)
        except LookupError:
            out.append(chunk.decode("utf-8", errors="replace"))
    return re.sub(r"\s+", " ", "".join(out)).strip()


def _sender(raw: str) -> str:
    name = _decode(raw)
    m = re.match(r'^"?([^"<]+?)"?\s*<', name)
    return m.group(1).strip() if m else name


def check_box(acc: dict, limit: int = 5) -> dict:
    """Return {"account", "unread", "items": [{"from", "subject"}], "error"}."""
    res = {"account": acc.get("name") or acc["address"], "address": acc["address"], "unread": 0, "items": [], "error": ""}
    pwd = connections.get_secret(f"email:{acc['address']}")
    if not pwd:
        res["error"] = "нет пароля"
        return res
    try:
        with imaplib.IMAP4_SSL(acc.get("imap_host") or guess_host(acc["address"]), timeout=15) as box:
            box.login(acc["address"], pwd)
            box.select("INBOX", readonly=True)
            _, data = box.search(None, "UNSEEN")
            ids = data[0].split()
            res["unread"] = len(ids)
            for mid in reversed(ids[-limit:]):
                _, msg = box.fetch(mid, "(BODY.PEEK[HEADER.FIELDS (FROM SUBJECT)])")
                hdr = email.message_from_bytes(msg[0][1])
                res["items"].append({"from": _sender(hdr.get("From", "")), "subject": _decode(hdr.get("Subject", ""))})
    except Exception as e:  # noqa: BLE001
        res["error"] = str(e)[:120]
    return res


def check_all(limit: int = 5) -> list[dict]:
    accounts = connections.load()["email"]
    if not accounts:
        return []
    with ThreadPoolExecutor(max_workers=len(accounts)) as ex:
        return list(ex.map(lambda a: check_box(a, limit), accounts))


def summary(lang: str, detailed: bool = True) -> str:
    boxes = check_all()
    if not boxes:
        return ""
    total = sum(b["unread"] for b in boxes)
    errors = [b for b in boxes if b["error"]]
    if total == 0:
        s = "Новых писем нет." if lang == "ru" else "Yangi xatlar yo'q."
    else:
        s = (f"Непрочитанных писем: {total}." if lang == "ru" else f"O'qilmagan xatlar: {total} ta.")
        if detailed:
            items = [f"{i['from']}: {i['subject'] or ('без темы' if lang == 'ru' else 'mavzusiz')}"
                     for b in boxes for i in b["items"]][:5]
            s += (" Последние: " if lang == "ru" else " Oxirgilari: ") + ". ".join(items) + "."
    if errors:
        s += (" Не удалось проверить: " if lang == "ru" else " Tekshirib bo'lmadi: ") + ", ".join(b["account"] for b in errors) + "."
    return s


@skill(
    "email.unread",
    title={"ru": "Прочитать новые письма (все ящики)", "uz": "Yangi xatlarni o'qish (barcha pochtalar)"},
    patterns={
        "ru": [r"(почт|письм|имейл|емейл|мейл|email|ящик)\w*.*(прочитай|сколько|проверь|есть|новые|новых|покажи|что|какие|непрочитан)",
               r"(прочитай|сколько|проверь|есть|новые|новых|покажи|что|какие|непрочитан)\w*.*(почт|письм|имейл|емейл|мейл|email|ящик)"],
        "uz": [r"(pochta|xat|email|imeyl|meyl)\w*.*(oqi|nechta|tekshir|bormi|yangi|korsat|qancha)",
               r"(yangi|nechta) (xat|email|imeyl)"],
    },
    examples={"ru": ["Прочитай почту", "Есть новые письма?"], "uz": ["Pochtani o'qi", "Yangi xatlar bormi?"]},
    priority=45,
)
def unread(ctx: Ctx) -> str:
    s = summary(ctx.lang)
    return s or ctx.t("Почта не подключена. Добавьте ящик в окне Джарвиса, вкладка «Подключения».",
                      "Pochta ulanmagan. Jarvis oynasidagi «Подключения» bo'limida pochtani qo'shing.")


def _body_text(msg) -> str:
    """Текст письма: text/plain, иначе text/html без разметки. Не больше 3000 символов."""
    import html as _html
    plain, rich = "", ""
    for part in (msg.walk() if msg.is_multipart() else [msg]):
        ctype = part.get_content_type()
        if part.get_filename() or ctype not in ("text/plain", "text/html"):
            continue
        try:
            raw = part.get_payload(decode=True) or b""
            text = raw.decode(part.get_content_charset() or "utf-8", errors="replace")
        except (LookupError, AttributeError):
            continue
        if ctype == "text/plain" and not plain:
            plain = text
        elif ctype == "text/html" and not rich:
            rich = _html.unescape(re.sub(r"<[^>]+>", " ", re.sub(r"(?is)<(style|script)[^>]*>.*?</\1>", " ", text)))
    return re.sub(r"\s+", " ", plain or rich).strip()[:3000]


def new_messages(acc: dict, after_uid: int, limit: int = 15, max_size: int = 300_000) -> tuple[list[dict], int]:
    """Письма с UID больше after_uid (первый раз — за последние сутки): от кого, тема, текст.
    -> (письма, последний UID). Ничего не помечается прочитанным (BODY.PEEK), большие письма — только заголовок."""
    import datetime as _dt
    pwd = connections.get_secret(f"email:{acc['address']}")
    if not pwd:
        return [], after_uid
    out, last = [], after_uid
    with imaplib.IMAP4_SSL(acc.get("imap_host") or guess_host(acc["address"]), timeout=20) as box:
        box.login(acc["address"], pwd)
        box.select("INBOX", readonly=True)
        if after_uid:
            _, data = box.uid("search", None, f"UID {after_uid + 1}:*")
        else:
            since = (_dt.date.today() - _dt.timedelta(days=1)).strftime("%d-%b-%Y")
            _, data = box.uid("search", None, f"SINCE {since}")
        uids = [int(u) for u in (data[0] or b"").split() if int(u) > after_uid][-limit:]
        for uid in uids:
            last = max(last, uid)
            _, meta = box.uid("fetch", str(uid), "(RFC822.SIZE BODY.PEEK[HEADER.FIELDS (FROM SUBJECT)])")
            hdr = email.message_from_bytes(meta[0][1])
            size = int(re.search(rb"RFC822.SIZE (\d+)", meta[0][0]).group(1)) if re.search(rb"RFC822.SIZE (\d+)", meta[0][0]) else 0
            body = ""
            if size and size <= max_size:
                _, full = box.uid("fetch", str(uid), "(BODY.PEEK[])")
                body = _body_text(email.message_from_bytes(full[0][1]))
            out.append({"from": _sender(hdr.get("From", "")), "subject": _decode(hdr.get("Subject", "")), "text": body, "uid": uid})
    return out, last
