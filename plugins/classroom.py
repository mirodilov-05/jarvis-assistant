"""Google Classroom: домашка, дедлайны и оценки — без всякой настройки.

Два источника:
  1. Почта (сразу): Джарвис читает письма от classroom.google.com и достаёт
     курс, задание и срок сдачи. Ничего настраивать не надо — достаточно
     подключённой почты и включённых уведомлений Classroom.
  2. Google API (по желанию): точные задания, статусы «сдано» и оценки.
     Настройка один раз: консоль Google Cloud → OAuth-клиент → id и secret
     в data/classroom_api.json → «подключи гугл класс» → войти в Google.
     Токен обновления хранится в диспетчере учётных данных Windows.

Данные: data/classroom.json. Скажите «обнови домашку», чтобы перечитать почту.
"""

from __future__ import annotations

import datetime as dt
import re
import threading

import core
from core import Ctx, skill

FILE = core.DATA / "classroom.json"
API_FILE = core.DATA / "classroom_api.json"          # {"client_id": "...", "client_secret": "..."}
KINDS = {"assignment": "задание", "material": "материал", "grade": "оценка", "question": "вопрос"}

_MONTHS = {"январ": 1, "феврал": 2, "март": 3, "апрел": 4, "мая": 5, "мае": 5, "май": 5, "июн": 6, "июл": 7,
           "август": 8, "сентябр": 9, "октябр": 10, "ноябр": 11, "декабр": 12}
_EN_MON = {"jan": 1, "feb": 2, "mar": 3, "apr": 4, "may": 5, "jun": 6, "jul": 7, "aug": 8, "sep": 9, "sept": 9,
           "oct": 10, "nov": 11, "dec": 12}
_WEEKDAYS = {"понедельник": 0, "понедельника": 0, "вторник": 1, "вторника": 1, "среду": 2, "среда": 2, "среды": 2,
             "четверг": 3, "четверга": 3, "пятницу": 4, "пятница": 4, "пятницы": 4,
             "субботу": 5, "суббота": 5, "субботы": 5, "воскресенье": 6, "воскресенья": 6,
             "monday": 0, "tuesday": 1, "wednesday": 2, "thursday": 3, "friday": 4, "saturday": 5, "sunday": 6}

_LOCK = threading.Lock()


# ---------------------------------------------------------------------------
# Parsing (pure functions — the tests feed them sample subjects)
# ---------------------------------------------------------------------------

def _roll_future(d: dt.date, today: dt.date) -> dt.date:
    """Прошедшая дата без года — это следующий год (дедлайн не бывает в прошлом)."""
    return d.replace(year=d.year + 1) if d < today else d


def parse_due(text: str, today: dt.date | dt.datetime | None = None) -> str | None:
    """Find a due date in a subject/body -> ISO date (or None). Handles:
    «завтра», «послезавтра», «сегодня», 05.09 / 05.09.2026, «5 сентября», «Sept 5»,
    «до пятницы» / «в среду» (дни недели), «через 3 дня», «через неделю», «tomorrow».
    today может прийти и как datetime — берём его день."""
    if isinstance(today, dt.datetime):                        # иначе сравнение datetime с date падает
        today = today.date()
    today = today or dt.date.today()
    t = text.lower()
    if re.search(r"сегодня|today", t):
        return today.isoformat()
    if re.search(r"послезавтра", t):
        return (today + dt.timedelta(days=2)).isoformat()
    if re.search(r"завтра|tomorrow", t):
        return (today + dt.timedelta(days=1)).isoformat()
    m = re.search(r"через\s+(\d+|пару|недел\w*|месяц\w*)\s*(дн\w*|недел\w*|месяц\w*)?", t)
    if m:                                                                    # «через 3 дня», «через неделю», «через 2 недели»
        first, second = m.group(1), (m.group(2) or "")
        unit = second or first
        n = 2 if first == "пару" else max(1, min(365, int(first) if first.isdigit() else 1))
        mult = 7 if unit.startswith("недел") else 30 if unit.startswith("месяц") else 1
        return (today + dt.timedelta(days=n * mult)).isoformat()
    m = re.search(r"\b(\d{1,2})\.(\d{1,2})(?:\.(\d{2,4}))?\b", t)
    if m:
        d, mo, y = int(m.group(1)), int(m.group(2)), m.group(3)
        try:
            dt.date(2024, mo, d)                                              # валидность дня/месяца
        except ValueError:
            m = None
        else:
            if y:                                                             # год указан — верим ему
                y = int(y[:4])
                if y < 100:
                    y += 2000
                try:
                    return dt.date(y, mo, d).isoformat()
                except ValueError:
                    pass
            else:                                                             # года нет — прошедшее катится на следующий год
                try:
                    return _roll_future(dt.date(today.year, mo, d), today).isoformat()
                except ValueError:
                    pass
    for word, wd in _WEEKDAYS.items():                                       # «до пятницы», «в среду»
        if re.search(rf"\b{word}\b", t):
            delta = (wd - today.weekday()) % 7 or 7
            if re.search(r"следующ\w+", t) and delta < 7:
                delta += 7                                                   # «до СЛЕДУЮЩЕГО вторника» — через неделю
            return (today + dt.timedelta(days=delta)).isoformat()
    m = re.search(r"\b(\d{1,2})\s+([а-я]+|[a-z]+)", t)
    if m:
        word = m.group(2)
        for stem, num in _MONTHS.items():
            if word.startswith(stem):
                try:
                    return _roll_future(dt.date(today.year, num, int(m.group(1))), today).isoformat()
                except ValueError:
                    break
    m = re.search(r"\b([a-z]{3,4})\w*\.?\s+(\d{1,2})\b", t)          # English: «Sept 5», «Oct. 12»
    if m and m.group(1) in _EN_MON:
        try:
            d = dt.date(today.year, _EN_MON[m.group(1)], int(m.group(2)))
            if d >= today:
                return d.isoformat()
            return dt.date(today.year + 1, _EN_MON[m.group(1)], int(m.group(2))).isoformat()
        except ValueError:
            pass
    return None


_SUBJ = [
    # [Курс] Новое задание: Название — скобки впереди (реальный формат Google Classroom)
    (re.compile(r"^[\[«\"']\s*(?P<c>[^\]»\"']+?)\s*[\]»\"']\s*(?:нов(?:ая|ое) (?:работа|задание|задач\w*)|new (?:graded )?assignment)\s*[—:–-]\s*(?P<t>.+)$", re.I), "assignment"),
    (re.compile(r"^[\[«\"']\s*(?P<c>[^\]»\"']+?)\s*[\]»\"']\s*(?:нов(?:ый|ое) (?:материал|объявлени\w*)|new material)\s*[—:–-]\s*(?P<t>.+)$", re.I), "material"),
    (re.compile(r"new graded assignment posted in (?P<c>[^:]+):\s*(?P<t>.+)", re.I), "assignment"),
    (re.compile(r"new assignment posted in (?P<c>[^:]+):\s*(?P<t>.+)", re.I), "assignment"),
    (re.compile(r"new material added in (?P<c>[^:]+):\s*(?P<t>.+)", re.I), "material"),
    (re.compile(r"a new grade was posted in (?P<c>[^:]+):\s*(?P<t>.+)", re.I), "grade"),
    (re.compile(r"new question asked in (?P<c>[^:]+):\s*(?P<t>.+)", re.I), "question"),
    (re.compile(r"нов(?:ая|ое) (?:работа|задание|задач\w*)(?: в курсе| на курсе)?(?: по)?\s*[«\"']?\s*"
                r"(?P<c>[^:«»\"']+?)\s*[»\"']?\s*:\s*(?P<t>.+)", re.I), "assignment"),
    (re.compile(r"нов(?:ый|ое) (?:материал|объявлени\w*)(?: в курсе| на курсе)?(?: по)?\s*[«\"']?\s*"
                r"(?P<c>[^:«»\"']+?)\s*[»\"']?\s*:\s*(?P<t>.+)", re.I), "material"),
    (re.compile(r"нов(?:ая|ую|ых) оценк\w*(?: в курсе| на курсе)?(?: по| за)?\s*[«\"']?\s*"
                r"(?P<c>[^:«»\"']+?)\s*[»\"']?\s*:\s*(?P<t>.+)", re.I), "grade"),
]


def parse_email(subject: str, from_addr: str = "", body: str = "", today: dt.date | dt.datetime | None = None) -> dict | None:
    """Classroom notification -> {"course", "title", "kind", "due"} or None (not Classroom).
    from_addr терпит и dict/list из почтового парсера — вытаскивает адреса."""
    if from_addr and not isinstance(from_addr, str):          # {"from": [...]} / ["x@y"] -> строка
        try:
            from_addr = " ".join(str(v) for v in
                                (from_addr.values() if isinstance(from_addr, dict) else from_addr))
        except Exception:  # noqa: BLE001
            from_addr = ""
    if from_addr and "classroom" not in from_addr.lower():
        return None
    subject = re.sub(r"\s+", " ", subject or "").strip()
    if not subject:
        return None
    for rx, kind in _SUBJ:
        m = rx.search(subject)
        if not m:
            continue
        due = parse_due(subject, today) or parse_due(body or "", today)
        return {"course": m.group("c").strip(" \u200b«»\""), "title": m.group("t").strip(), "kind": kind,
                "due": due}
    if "classroom" in from_addr.lower():                       # unknown wording: keep it, sorted last
        course, _, title = subject.partition(":")
        if title:
            return {"course": course.strip(), "title": title.strip(), "kind": "material", "due": None}
    return None


# ---------------------------------------------------------------------------
# Store
# ---------------------------------------------------------------------------

def _load() -> list[dict]:
    return core.load_json(FILE, [])


def _save(items: list[dict]) -> None:
    with _LOCK:
        core.save_json(FILE, items)


def add_parsed(p: dict, created: str = "") -> bool:
    """Save one parsed item. True if it is new (not a duplicate)."""
    items = _load()
    for it in items:
        if it["course"].lower() == p["course"].lower() and it["title"].lower() == p["title"].lower():
            changed = False
            if p.get("due") and it.get("due") != p["due"]:
                it["due"] = p["due"]
                changed = True
            if p.get("link") and it.get("link") != p["link"]:          # ссылка на задание — для сдачи (Jarvis 3.0)
                it["link"] = p["link"]
                changed = True
            if changed:
                _save(items)
            return False
    items.append({"course": p["course"], "title": p["title"], "kind": p["kind"], "due": p.get("due"),
                  "done": False, "created": created or core.now().isoformat(timespec="minutes"),
                  **({"link": p["link"]} if p.get("link") else {})})
    _save(items)
    return True


def _stems(text: str) -> set[str]:
    """Слова-основы: «алгебру» и «алгебра» дают один ключ «алгеб», «химии» и «химия» — «хими».

    4 буквы режем до 3, 5–6 до 4, длинные до 5 — как в learning/autolearn."""
    out = set()
    for w in re.findall(r"[а-яёa-z0-9]{3,}", text.lower()):
        out.add(w[:5] if len(w) > 6 else w[:4] if len(w) > 4 else w[:3] if len(w) > 3 else w)
    return out


def mark_done(text: str) -> str | None:
    """«сдано алгебра» — mark the first undone item that matches. Returns its title."""
    items = _load()
    words = _stems(text)
    best, best_hits = None, 0
    for it in items:
        if it.get("done"):
            continue
        hits = len(words & _stems(it["title"] + " " + it["course"]))
        if hits > best_hits:
            best, best_hits = it, hits
    if not best or best_hits < 1:
        return None
    best["done"] = True
    _save(items)
    return f"{best['course']}: {best['title']}"


def for_day(day: dt.date, items: list[dict] | None = None) -> list[dict]:
    """Everything due that day, plus undone overdue items (they shout louder)."""
    items = items if items is not None else _load()
    out = []
    for it in items:
        if it.get("done") or not it.get("due"):
            continue
        d = dt.date.fromisoformat(it["due"])
        if d == day or (d < day):
            out.append(it)
    return sorted(out, key=lambda i: i["due"])


def due_days(days: int = 7, items: list[dict] | None = None) -> dict[str, list[dict]]:
    items = items if items is not None else _load()
    out: dict[str, list[dict]] = {}
    today = core.now().date()
    for it in items:
        if it.get("done") or not it.get("due"):
            continue
        d = dt.date.fromisoformat(it["due"])
        if today <= d <= today + dt.timedelta(days=days - 1):
            out.setdefault(d.isoformat(), []).append(it)
    return dict(sorted(out.items()))


def _fmt(it: dict, lang: str) -> str:
    s = f"{it['course']}: {it['title']}"
    if it.get("due") and dt.date.fromisoformat(it["due"]) < core.now().date():
        s += core.pick(lang, ru=" (просрочено)", uz=" (kechikkan)", en=" (overdue)", ja="（締切済み）")
    return s


# ---------------------------------------------------------------------------
# Source 1: school mail (IMAP, no setup)
# ---------------------------------------------------------------------------

def scan_mail(days: int = 14) -> int:
    """Read the last N days of Classroom emails. Returns the number of new items."""
    import connections
    from email.header import decode_header, make_header
    from email import message_from_bytes
    import imaplib

    def dec(v) -> str:
        try:
            return str(make_header(decode_header(v or "")))
        except Exception:  # noqa: BLE001
            return v or ""

    accounts = connections.load()["email"]
    if not accounts:
        return -1
    since = (core.now() - dt.timedelta(days=days)).strftime("%d-%b-%Y")
    added = 0
    for acc in accounts:
        pwd = connections.get_secret(f"email:{acc['address']}")
        if not pwd:
            continue
        try:
            host = acc.get("imap_host") or "imap.gmail.com"
            with imaplib.IMAP4_SSL(host, timeout=15) as box:
                box.login(acc["address"], pwd)
                box.select("INBOX", readonly=True)
                _, data = box.search(None, f'(SINCE {since} FROM "classroom")')
                for mid in data[0].split()[-60:]:
                    _, msg = box.fetch(mid, "(BODY.PEEK[])")
                    if not msg or not msg[0]:
                        continue
                    m = message_from_bytes(msg[0][1])
                    body = ""
                    for part in m.walk():
                        if part.get_content_type() == "text/plain" and not body:
                            try:
                                body = (part.get_payload(decode=True) or b"")[:3000].decode(
                                    part.get_content_charset() or "utf-8", "replace")
                            except Exception:  # noqa: BLE001
                                pass
                    p = parse_email(dec(m.get("Subject", "")), dec(m.get("From", "")), body)
                    if p:
                        added += add_parsed(p)
        except Exception:  # noqa: BLE001
            core.log.exception("classroom scan failed for %s", acc["address"])
    return added


# ---------------------------------------------------------------------------
# Source 2: Google Classroom API (exact statuses and grades, optional)
# ---------------------------------------------------------------------------

GOOGLE_AUTH = "https://accounts.google.com/o/oauth2/v2/auth"
GOOGLE_TOKEN = "https://oauth2.googleapis.com/token"
REDIRECT = "http://localhost:50778/api/classroom/oauth"
SCOPES = ("https://www.googleapis.com/auth/classroom.courses.readonly "
          "https://www.googleapis.com/auth/classroom.coursework.me.readonly "
          "https://www.googleapis.com/auth/classroom.student-submissions.me.readonly")


def api_config() -> dict:
    return core.load_json(API_FILE, {"client_id": "", "client_secret": ""})


def auth_url() -> str:
    import urllib.parse
    cfg = api_config()
    q = urllib.parse.urlencode({"client_id": cfg["client_id"], "redirect_uri": REDIRECT,
                                "response_type": "code", "scope": SCOPES, "access_type": "offline",
                                "prompt": "consent"})
    return f"{GOOGLE_AUTH}?{q}"


def _access_token() -> str:
    import connections
    import requests
    cfg = api_config()
    refresh = connections.get_secret("google:classroom_refresh")
    if not (cfg["client_id"] and cfg["client_secret"] and refresh):
        raise RuntimeError("Classroom API не настроен")
    r = requests.post(GOOGLE_TOKEN, data={"grant_type": "refresh_token", "refresh_token": refresh,
                                           "client_id": cfg["client_id"], "client_secret": cfg["client_secret"]},
                      timeout=15)
    r.raise_for_status()
    return r.json()["access_token"]


def api_sync() -> int:
    """Pull courses, courseWork and my submission states. TURNED_IN/GRADED -> done."""
    import requests
    tok = _access_token()
    head = {"Authorization": f"Bearer {tok}"}
    added = 0
    courses = requests.get("https://classroom.googleapis.com/v1/courses",
                           params={"studentId": "me", "courseStates": "ACTIVE"}, headers=head, timeout=20).json()
    for c in courses.get("courses", []):
        works = requests.get(f"https://classroom.googleapis.com/v1/courses/{c['id']}/courseWork",
                             params={"pageSize": 50}, headers=head, timeout=20).json().get("courseWork", [])
        for w in works:
            sub = requests.get(f"https://classroom.googleapis.com/v1/courses/{c['id']}/courseWork/{w['id']}"
                               f"/studentSubmissions", params={"userId": "me"}, headers=head,
                              timeout=20).json().get("studentSubmissions", [])
            state = (sub[0].get("state") if sub else "") or ""
            dd = w.get("dueDate") or {}
            due = None
            if dd.get("year"):
                due = f"{dd['year']}-{int(dd['month']):02d}-{int(dd['day']):02d}"
            p = {"course": c.get("name", ""), "title": w.get("title", ""), "kind": "assignment", "due": due,
                 "link": w.get("alternateLink", "")}
            if p["title"] and add_parsed(p):
                added += 1
            if state in ("TURNED_IN", "GRADED", "RETURNED") and state != "RETURNED":
                mark_done(p["title"])
            if state == "RETURNED":
                _mark_undone(p["title"])
    return added


def _mark_undone(title: str) -> None:
    items = _load()
    for it in items:
        if title.lower() in (it["course"] + " " + it["title"]).lower() and it.get("done"):
            it["done"] = False
    _save(items)


@core.api_route("GET", "/api/classroom/oauth")
async def api_oauth(r):
    import asyncio
    from aiohttp import web
    try:
        code = r.query.get("code", "")
        await asyncio.to_thread(_exchange, code)
        return web.Response(text="Готово: Classroom подключён. Можете закрыть эту страницу и сказать «обнови домашку».",
                            content_type="text/html", charset="utf-8")
    except Exception as e:  # noqa: BLE001
        return web.Response(text=f"Не вышло: {e}", content_type="text/html", charset="utf-8")


def _exchange(code: str) -> None:
    import connections
    import requests
    cfg = api_config()
    r = requests.post(GOOGLE_TOKEN, data={"code": code, "grant_type": "authorization_code",
                                          "redirect_uri": REDIRECT, "client_id": cfg["client_id"],
                                          "client_secret": cfg["client_secret"]}, timeout=15)
    r.raise_for_status()
    tok = r.json().get("refresh_token")
    if not tok:
        raise RuntimeError("Google не вернул токен обновления")
    connections.set_secret("google:classroom_refresh", tok)


# ---------------------------------------------------------------------------
# Skills
# ---------------------------------------------------------------------------

def _scan_and_say(ctx: Ctx) -> str:
    n = scan_mail()
    if n == -1:                                                   # почты нет — покажем то, что уже разобрано
        today = for_day(core.now().date())
        if today:
            return (ctx.t("Почта не подключена, показываю то, что уже знаю.",
                          "Pochta ulanmagan, bilganlarimni aytaman.",
                          "Mail is not connected, showing what I already know.",
                          "メールは未接続です。分かっていることを話します。") + " " +
                    ctx.t("На сегодня и просроченные:", "Bugun va kechikkanlari:",
                          "For today and overdue:", "今日と締切過ぎたもの：") + " " +
                    ". ".join(_fmt(i, ctx.lang) for i in today[:6]) + ".")
        return ctx.t("Почта не подключена. Настройки → Мессенджеры и почта → Почта.",
                     "Pochta ulanmagan. Sozlamalar → Pochta.",
                     "Mail is not connected. Settings → Messengers and mail → Mail.",
                     "メールは未接続です。設定 → メッセンジャーとメール → メール。")
    try:
        api_sync()
    except Exception:  # noqa: BLE001  — почтовый режим работает и без API
        pass
    today = for_day(core.now().date())
    s = ctx.t(f"Проверил, новых заданий {n}.", f"Tekshirdim, yangi topshiriq {n}.",
               f"Checked, new assignments: {n}.", f"確認しました。新しい課題は{n}件です。") if n else ""
    if today:
        s += " " + ctx.t("На сегодня и просроченные:", "Bugun va kechikkanlari:",
                        "For today and overdue:", "今日と締切過ぎたもの：") + " " + \
             ". ".join(_fmt(i, ctx.lang) for i in today[:6]) + "."
    elif not s:
        s = ctx.t("Ничего не задано.", "Hech narsa berilmagan.", "Nothing assigned.", "課題はありません。")
    return s.strip()


@skill(
    "classroom.today",
    title={"ru": "Что задали (домашка на сегодня)", "uz": "Uy ishi (bugun)"},
    # вся фраза целиком: жадное «домашк\w*» перехватывало «сделал домашку по физике» и «обнови домашку"
    patterns={"ru": [r"^(?:что задали|что задано|какая домашка|домашк\w*|что по учёбе|учёб\w* (?:на сегодня|дедлайн\w*))\??$",
                     r"^домашк\w*(?: на (?:сегодня|завтра|неделю))?\??$",
                     r"^(?:что|сколько) задани\w*(?: на (?:сегодня|завтра))?\??$"],
              "uz": [r"^(?:uy ishi|o'qishga nima) (?:nima|qanday|bor)?\??$"],
              "en": [r"^(?:what(?: s| is| was)? ?(?:my |the )?)?(?:homework|assignments)(?: for today| today| list)?\??$",
                     r"^what (?:did|have) (?:i|they) (?:been )?assigned\??$",
                     r"^(?:show|read)(?: me)? (?:my |the )?homework\??$"],
              "ja": [r"^(?:宿題|しゅくだい)(?:は|が)?(?:何|なに|ある)?(?:ですか|かな)?\??$",
                     r"^(?:今日|きょう|明日|あした)の?(?:宿題|課題)(?:は何|は)?(?:ですか)?\??$",
                     r"^宿題を?(?:教えて|見せて)(?:ください)?$"]},
    examples={"ru": ["Что задали?", "Домашка"], "uz": ["Uy ishi nima?"],
              "en": ["What's the homework?", "What have I been assigned?"], "ja": ["宿題は何ですか？", "今日の宿題は？"]},
    priority=46,
)
def homework(ctx: Ctx) -> str:
    return _scan_and_say(ctx)


@skill(
    "classroom.week",
    title={"ru": "Что сдать завтра и на неделе", "uz": "Ertaga va haftada nima topshirish kerak"},
    patterns={"ru": [r"что сдать (завтра|на неделе|на выходных)", r"дедлайны по учёбе", r"(?:дедлайн\w*|что сдать) на неделю"],
              "uz": [r"(?:ertaga|haftada) nima (?:topshirish|topshiraman)"],
              "en": [r"what(?: s| is) due (?:tomorrow|this week|on the weekend)", r"deadlines(?: for| this) week",
                     r"^deadlines\??$", r"what do i (?:have to )?submit (?:tomorrow|this week)"],
              "ja": [r"^(?:明日|あした)何を?(?:出す|提出)(?:します)?(?:か)?$", r"^(?:今週|こんしゅう)の?(?:宿題|課題|締切)(?:は)?(?:何|教えて)(?:ですか)?$",
                     r"^締め切りを?(?:教えて)(?:ください)?$"]},
    examples={"ru": ["Что сдать завтра?", "Дедлайны на неделю"], "uz": ["Ertaga nima topshirish kerak?"],
              "en": ["What's due tomorrow?", "Deadlines this week"], "ja": ["明日何を出す？", "今週の宿題は何"]},
    priority=46,
)
def week(ctx: Ctx) -> str:
    target = "завтра" in ctx.norm or "ertaga" in ctx.norm or "tomorrow" in ctx.norm or "明日" in ctx.norm
    if target:
        day = core.now().date() + dt.timedelta(days=1)
        items = [i for i in for_day(day) if i["due"] == day.isoformat()]
        if not items:
            return ctx.t("На завтра ничего не задано.", "Ertaga hech narsa yo'q.",
                         "Nothing is due tomorrow.", "明日の課題はありません。")
        return ctx.t("На завтра:", "Ertaga:", "Due tomorrow:", "明日：") + " " + ". ".join(_fmt(i, ctx.lang) for i in items) + "."
    days = due_days(7)
    if not days:
        return ctx.t("На этой неделе дедлайнов нет.", "Bu hafta deadline yo'q.",
                    "No deadlines this week.", "今週の締切はありません。")
    out = []
    for iso, items in days.items():
        d = dt.date.fromisoformat(iso)
        if ctx.lang == "ru":
            name = ("сегодня" if d == core.now().date() else "завтра" if d == core.now().date() + dt.timedelta(days=1)
                    else d.strftime("%d.%m"))
        elif ctx.lang == "en":
            name = ("today" if d == core.now().date() else "tomorrow" if d == core.now().date() + dt.timedelta(days=1)
                    else d.strftime("%d.%m"))
        elif ctx.lang == "ja":
            name = ("今日" if d == core.now().date() else "明日" if d == core.now().date() + dt.timedelta(days=1)
                    else d.strftime("%m/%d"))
        else:
            name = d.strftime("%d.%m")
        out.append(f"{name}: " + "; ".join(_fmt(i, ctx.lang) for i in items))
    return ". ".join(out) + "."


@skill(
    "classroom.done",
    title={"ru": "Отметить домашку сданной", "uz": "Uy ishini topshirilgan deb belgilash"},
    patterns={"ru": [r"(?:сдано|сдал)(?: (?:домашк\w*|задани\w*|урок\w*))?(?: по |: | )?(.+)$",
                     r"(?:сделал|выполнил|закончил) (?:домашк\w*|задани\w*|урок\w*)(?: по |: | )?(.+)$",
                     r"(?:отметь|отметить) (?:домашк\w*|задани\w*|урок\w*|выполненн\w*)? ?(?:по )?(.+?) (?:сдан\w*|выполнен\w*|готов\w*|сделан\w*)$"],
              "uz": [r"(.+) (?:uy ishini|topshiriqni) (?:bajardim|topshirdim)"],
              "en": [r"^(?:done|finished|completed|turned in|submitted)(?: with)?(?: the| my)?(?: homework| assignment| homework assignment)?"
                     r"(?: in| for)?[\s:]+(.+)$",
                     r"^mark (.+?)(?: as)? (?:done|submitted|completed)$"],
              "ja": [r"^(.+?)(?:の)?(?:宿題|課題)を?(?:やった|終わった|提出した|出した)$",
                     r"^(?:宿題|課題)を?完了に[して]?[：:]?(.+)$"]},
    examples={"ru": ["Сдано алгебра", "Сделал домашку по физике", "Отметь домашку по алгебре сданной"],
              "uz": ["Algebra topshiriqni topshirdim"],
              "en": ["Done algebra", "Finished the physics assignment"], "ja": ["代数の宿題をやった"]},
    priority=4,
)
def done_skill(ctx: Ctx) -> str | None:
    what = ctx.group(1) if ctx.match else ""
    if not what:
        return ctx.t("Что именно сдал? Например: сдано алгебра.", "Nima topshirding? Masalan: algebrani.",
                    "Which one exactly? For example: done algebra.", "どの課題ですか？例：代数の宿題をやった。")
    title = mark_done(what)
    if title:
        return ctx.t(f"Отлично, отметил: {title}.", f"Zo'r, belgiladim: {title}.",
                     f"Great, marked as done: {title}.", f"できました。完了にしました：{title}。")
    # «выполнил задачу номер три» — это дело, а не домашка: отдаём дальше в tasks
    if re.search(r"задач\w*|дело|номер|task", ctx.norm):
        return None
    return ctx.t("Не нашёл такое задание. Скажите «что задали» и посмотрите название.",
                 "Bunday topshiriq topilmadi.",
                 "I couldn't find that assignment. Say \"what's the homework\" and check the exact name.",
                 "その課題が見つかりません。「宿題は何」と言って正確な名前を確認してください。")


@skill(
    "classroom.refresh",
    title={"ru": "Обновить домашку (перечитать Classroom)", "uz": "Uy ishini yangilash"},
    patterns={"ru": [r"^(?:обнови|проверь|перечитай) (?:домашк\w*|задани\w*|классрум\w*|класс рум\w*|учёб\w*)\??$",
                     r"^(?:обнови|перечитай) классрум\??$"],
              "uz": [r"uy ishini (?:yangila|tekshir)"],
              "en": [r"^(?:update|refresh|check)(?: the)? (?:homework|assignments|classroom)\??$"],
              "ja": [r"^(?:宿題|課題)を?(?:更新して|確認して)(?:ください)?$"]},
    examples={"ru": ["Обнови домашку", "Проверь задания"], "uz": ["Uy ishini yangila"],
              "en": ["Update the homework"], "ja": ["宿題を更新して"]},
    priority=4,
)
def refresh(ctx: Ctx) -> str:
    return _scan_and_say(ctx)


@skill(
    "classroom.connect_api",
    title={"ru": "Подключить Google Classroom API"},
    patterns={"ru": [r"подключи (?:гугл )?класс(?:рум| рум)?(?: апи)?"]},
    examples={"ru": ["Подключи гугл класс"]},
    priority=46,
)
def connect_api(ctx: Ctx) -> str:
    cfg = api_config()
    if not (cfg["client_id"] and cfg["client_secret"]):
        return ("Classroom API: создайте OAuth-клиент в console.cloud.google.com, включите Google Classroom API "
                "и впишите client_id и client_secret в data/classroom_api.json. Потом скажите «подключи гугл класс» ещё раз.")
    core.open_target(auth_url())
    return "Открыл страницу Google. Разрешите доступ — и скажите «обнови домашку»."
