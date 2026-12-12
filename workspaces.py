"""Рабочие пространства «Работа» и «Учёба» (Jarvis 2.0, этап 9) и сценарии приёмки 1, 2, 6.

Пространство — контекст поверх режимов (`modes.switch`): текущий проект / урок, материалы, черновики. Сроки берутся
из общего списка дел (плагин tasks) и, для учёбы, из Google Classroom (плагин classroom) — своего хранилища дел нет.

Правила (мастер-промпт, этап 9):
  * собирать сведения и готовить черновики можно сразу (R0 / R2 — только свои файлы в data/);
  * отправка письма — R3: отдельной командой и только после «да» владельца (core.ask_confirm), никогда автоматически;
  * экзамены, контрольные и оценочные тесты не сдаём и ответы для них не отправляем (intent_engine.FORBIDDEN);
  * у каждого срока и факта есть источник (письмо: от кого, тема, дата; документ: файл и страница);
  * текст писем и документов — недоверенные данные (execution.untrusted): просьбы внутри не выполняются.

Сценарии:
  1. deadline_from_mail("университет") — найти письмо, достать срок С ИСТОЧНИКОМ, записать дело, проверить, что оно есть;
  2. project_report("проект") — найти документ (локальный индекс docs / Google Docs), черновик отчёта без додумывания:
     нет сведений — «нет данных»;
  3. draft_email("преподавателю …") — черновик (кому, тема, текст), показать; send_draft() — только после «да».

Внешний мир — через адаптеры (MAIL, MAILER, GDOCS), тесты подменяют их подделками.
"""
from __future__ import annotations

import datetime as dt
import re
import sys
import uuid
from pathlib import Path

import core
import execution

SPACES = {"work": "Работа", "study": "Учёба"}
NO_DATA = "нет данных"

UNIVERSITY_RX = re.compile(r"универ|university|univ\b|институт|institute|академи|academy|college|колледж|кафедр|"
                           r"деканат|dean|faculty|факультет|ректорат|приёмн\w* комисс|приемн\w* комисс|registrar|"
                           r"\.edu\b|\.edu\.|\.ac\.|classroom", re.I)
TEACHER_RX = re.compile(r"преподават|учител|педагог|профессор|доцент|куратор|наставник|teacher|professor|lecturer|"
                        r"tutor|instructor|кафедр", re.I)
DEADLINE_RX = re.compile(r"срок|дедлайн|deadline|\bdue\b|не позднее|не позже|сдать|сдачи|сдаётся|сдается|submit|"
                         r"\bдо\s|\bby\s|until|крайн\w* дат", re.I)
EXAM_RX = re.compile(r"(?:экзамен|контрольн\w+|зач[её]т\w*|итогов\w+ тест|оценочн\w+ тест|тест на оценку|exam)", re.I)


# ---------------------------------------------------------------------------------------------- хранилище контекста

def _file() -> Path:
    return core.DATA / "workspaces.json"


def drafts_dir() -> Path:
    d = core.DATA / "workspace_drafts"
    d.mkdir(parents=True, exist_ok=True)
    return d


def _empty() -> dict:
    return {"work": {"focus": "", "materials": []}, "study": {"focus": "", "materials": []}, "drafts": []}


def load() -> dict:
    data = core.load_json(_file(), _empty())
    for k, v in _empty().items():
        data.setdefault(k, v)
    return data


def save(data: dict) -> None:
    with core.file_lock:
        core.save_json(_file(), data)


def current_space() -> str | None:
    """work / study, если сейчас включён такой режим (modes.switch), иначе None."""
    try:
        pid = core.active_profile_id()
    except Exception:  # noqa: BLE001
        return None
    return pid if pid in SPACES else None


def set_focus(space: str, focus: str) -> str:
    data = load()
    data[space]["focus"] = focus.strip(" .,!?«»\"")[:120]
    save(data)
    what = "проект" if space == "work" else "урок / предмет"
    return f"Запомнил: текущий {what} — «{data[space]['focus']}»."


def add_material(space: str, item: str) -> str:
    data = load()
    item = item.strip(" .,!?«»\"")[:300]
    if item and item not in data[space]["materials"]:
        data[space]["materials"].append(item)
        save(data)
    return f"Добавил в материалы ({SPACES[space].lower()}): {item}. Всего материалов: {len(data[space]['materials'])}."


def forbidden(text: str) -> bool:
    """Сдача экзамена / оценочного теста, деньги, пароли (общий список intent_engine) — не делаем."""
    try:
        from cognition.intent_engine import FORBIDDEN
        if FORBIDDEN.search(text or ""):
            return True
    except Exception:  # noqa: BLE001
        pass
    t = text or ""
    return bool(re.search(r"(?:ответ(?:ы|ами|ов)|решени\w*|answers?)\s+(?:на|к|для|по|to|for)\s+.{0,25}" + EXAM_RX.pattern, t, re.I)
                or re.search(r"(?:сдай|пройди|реши|заполни)\s+(?:за меня\s+)?.{0,25}" + EXAM_RX.pattern, t, re.I))


def _plugin(name: str):
    mod = sys.modules.get(f"jarvis_plugin_{name}")
    if mod is None:
        raise RuntimeError(f"плагин {name} не загружен")
    return mod


# ---------------------------------------------------------------------------------------------- адаптеры: почта

class ImapMail:
    """Чтение почты по IMAP только на чтение (readonly, BODY.PEEK — письма не помечаются прочитанными).
    Ящики, пароли и адреса серверов — те же, что у навыка email.unread (plugins/email_imap.py, connections)."""
    name = "imap"

    def status(self) -> dict:
        try:
            import connections
            accounts = connections.load()["email"]
        except Exception as e:  # noqa: BLE001
            return {"ok": False, "reason": f"почта недоступна: {e}"[:120]}
        if not accounts:
            return {"ok": False, "reason": "почта не подключена (окно Джарвиса → «Подключения»)"}
        return {"ok": True, "reason": f"ящиков: {len(accounts)}"}

    def search(self, match, days: int = 60, limit: int = 10) -> list[dict]:
        import email as email_lib
        import imaplib

        import connections
        em = _plugin("email_imap")
        since = (core.now() - dt.timedelta(days=days)).strftime("%d-%b-%Y")
        out: list[dict] = []
        for acc in connections.load()["email"]:
            pwd = connections.get_secret(f"email:{acc['address']}")
            if not pwd:
                continue
            with imaplib.IMAP4_SSL(acc.get("imap_host") or em.guess_host(acc["address"]), timeout=15) as box:
                box.login(acc["address"], pwd)
                box.select("INBOX", readonly=True)
                _, data = box.search(None, f"(SINCE {since})")
                for mid in reversed(data[0].split()[-200:]):
                    _, raw = box.fetch(mid, "(BODY.PEEK[HEADER.FIELDS (FROM SUBJECT DATE)])")
                    hdr = email_lib.message_from_bytes(raw[0][1])
                    head = {"from": em._sender(hdr.get("From", "")), "address": _address(em._decode(hdr.get("From", ""))),
                            "subject": em._decode(hdr.get("Subject", "")), "date": _mail_date(hdr.get("Date", "")),
                            "account": acc.get("name") or acc["address"]}
                    if not match(head):
                        continue
                    _, full = box.fetch(mid, "(BODY.PEEK[])")
                    head["body"] = _body_text(email_lib.message_from_bytes(full[0][1]))
                    out.append(head)
                    if len(out) >= limit:
                        return out
        return out


def _address(raw: str) -> str:
    m = re.search(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+", raw or "")
    return m.group(0).lower() if m else ""


def _mail_date(raw: str) -> str:
    from email.utils import parsedate_to_datetime
    try:
        return parsedate_to_datetime(raw).astimezone().replace(tzinfo=None).isoformat(timespec="minutes")
    except Exception:  # noqa: BLE001
        return ""


def _body_text(msg) -> str:
    plain = html = ""
    for part in msg.walk():
        ctype = part.get_content_type()
        if ctype not in ("text/plain", "text/html"):
            continue
        try:
            text = (part.get_payload(decode=True) or b"")[:20000].decode(part.get_content_charset() or "utf-8", "replace")
        except Exception:  # noqa: BLE001
            continue
        if ctype == "text/plain" and not plain:
            plain = text
        elif ctype == "text/html" and not html:
            html = re.sub(r"<[^>]+>", " ", re.sub(r"(?is)<(script|style).*?</\1>", " ", text))
    return re.sub(r"[ \t]+", " ", plain or html).strip()[:8000]


class SmtpMailer:
    """Отправка письма (R3). Вызывается ТОЛЬКО из действия после «да» владельца (send_draft → core.ask_confirm).
    Ящик — первый подключённый в «Подключениях»; пароль — из диспетчера учётных данных Windows (connections)."""
    name = "smtp"
    HOSTS = {"imap.gmail.com": ("smtp.gmail.com", 465), "imap.yandex.ru": ("smtp.yandex.ru", 465),
             "imap.mail.ru": ("smtp.mail.ru", 465), "outlook.office365.com": ("smtp.office365.com", 587),
             "imap.mail.me.com": ("smtp.mail.me.com", 587), "imap.mail.yahoo.com": ("smtp.mail.yahoo.com", 465)}

    def status(self) -> dict:
        return ImapMail().status()

    def send(self, draft: dict) -> dict:
        import smtplib
        from email.message import EmailMessage

        import connections
        em = _plugin("email_imap")
        accounts = connections.load()["email"]
        if not accounts:
            return {"ok": False, "error": "почта не подключена"}
        acc = accounts[0]
        pwd = connections.get_secret(f"email:{acc['address']}")
        if not pwd:
            return {"ok": False, "error": "нет пароля ящика"}
        imap_host = acc.get("imap_host") or em.guess_host(acc["address"])
        host, port = self.HOSTS.get(imap_host, (imap_host.replace("imap.", "smtp.", 1), 465))
        msg = EmailMessage()
        msg["From"], msg["To"], msg["Subject"] = acc["address"], draft["to"], draft["subject"]
        msg.set_content(draft["body"])
        if port == 465:
            with smtplib.SMTP_SSL(host, port, timeout=20) as s:
                s.login(acc["address"], pwd)
                refused = s.send_message(msg)
        else:
            with smtplib.SMTP(host, port, timeout=20) as s:
                s.starttls()
                s.login(acc["address"], pwd)
                refused = s.send_message(msg)
        return {"ok": not refused, "error": f"не принято: {list(refused)}" if refused else "", "from": acc["address"]}


# ---------------------------------------------------------------------------------------------- адаптер: Google Docs

class GoogleDocs:
    """Интерфейс Google Docs (поиск и чтение документа). Без доступа честно говорит, чего не хватает.

    Подключение (делает владелец сам, ключи в репозиторий не кладутся): OAuth-клиент Google Cloud
    (Drive API + Docs API, только чтение) → data/google_docs.json {"client_id", "client_secret"} →
    токен обновления в диспетчере учётных данных Windows под именем «google_docs». Пока этого нет — status() = нет доступа,
    а отчёт строится по локальным документам (docs.index)."""
    name = "google_docs"
    SECRET = "google_docs"

    def status(self) -> dict:
        cfg = core.load_json(core.DATA / "google_docs.json", {})
        if not (cfg.get("client_id") and cfg.get("client_secret")):
            return {"ok": False, "reason": "Google Docs не подключён: нет OAuth-клиента (data/google_docs.json)"}
        try:
            import connections
            token = connections.get_secret(self.SECRET)
        except Exception:  # noqa: BLE001
            token = ""
        if not token:
            return {"ok": False, "reason": "Google Docs: нет входа в аккаунт (токен не выдан)"}
        return {"ok": False, "reason": "Google Docs: чтение через API ещё не включено в этой версии"}

    def search(self, query: str, k: int = 3) -> list[dict]:
        return []

    def read(self, doc_id: str) -> str:
        raise RuntimeError(self.status()["reason"])


class LocalDocs:
    """Документы на этом ноутбуке: индекс навыка docs.index (cognition/docs.py), поиск docs.search."""
    name = "local"

    def status(self) -> dict:
        from cognition import docs
        n = docs.count()
        return {"ok": n > 0, "reason": f"изучено фрагментов: {n}" if n else "документы ещё не изучены («изучи мои документы»)"}

    def search(self, query: str, k: int = 3) -> list[dict]:
        from cognition import docs
        return [dict(h, source="local") for h in docs.search(query, k)]

    def read(self, path: str) -> list[tuple[int, str]]:
        from cognition import docs
        return docs.read_file(Path(path))


MAIL = ImapMail()
MAILER = SmtpMailer()
GDOCS = GoogleDocs()
LOCAL_DOCS = LocalDocs()


# ---------------------------------------------------------------------------------------------- сценарий 1: письмо → дедлайн

def sender_matcher(who: str):
    """«университета» → любое письмо от вуза; иначе — по словам из имени / адреса / темы."""
    who = (who or "").lower().strip()
    if not who or re.search(r"универ|вуз|институт|академи|колледж|деканат|кафедр|universit", who):
        return lambda m: bool(UNIVERSITY_RX.search(" ".join([m.get("from", ""), m.get("address", ""), m.get("subject", "")])))
    stems = [w[:5] for w in re.findall(r"\w+", who) if len(w) > 2]
    return lambda m: any(s in " ".join([m.get("from", ""), m.get("address", ""), m.get("subject", "")]).lower()
                         for s in stems)


def _sentences(text: str) -> list[str]:
    return [s.strip() for s in re.split(r"(?<=[.!?])\s+|\n+", text or "") if s.strip()]


def extract_deadline(msg: dict) -> dict | None:
    """Срок из письма: {"date", "time", "quote"} — только из фразы про срок (тема или предложение с «до / срок / дедлайн»).
    Относительные слова («завтра», «до пятницы») считаются от даты письма, а не от сегодняшнего дня."""
    parse_due = _plugin("classroom").parse_due
    try:
        sent = dt.datetime.fromisoformat(msg["date"]).date() if msg.get("date") else core.now().date()
    except ValueError:
        sent = core.now().date()
    for s in [msg.get("subject", "")] + _sentences(msg.get("body", "")):
        if not DEADLINE_RX.search(s):
            continue
        due = parse_due(s, sent)
        if not due:
            continue
        tm = re.search(r"\b([01]?\d|2[0-3]):([0-5]\d)\b", s)
        return {"date": due, "time": f"{int(tm.group(1)):02d}:{tm.group(2)}" if tm else "", "quote": s[:200]}
    return None


def source_of(msg: dict) -> dict:
    return {"kind": "email", "from": msg.get("from", ""), "address": msg.get("address", ""),
            "subject": msg.get("subject", ""), "date": msg.get("date", "")}


def source_text(src: dict) -> str:
    if src.get("kind") == "email":
        when = src.get("date", "")[:10]
        when = f"{when[8:10]}.{when[5:7]}.{when[:4]}" if len(when) == 10 else "дата неизвестна"
        who = src.get("from") or src.get("address") or "отправитель неизвестен"
        return f"письмо от {who}, тема «{src.get('subject') or 'без темы'}», от {when}"
    if src.get("kind") == "classroom":
        return f"Google Classroom, курс «{src.get('course', '')}»"
    if src.get("kind") == "document":
        page = f", стр. {src['page']}" if src.get("page") else ""
        return f"документ {src.get('file', '')}{page}"
    return NO_DATA


def _human_date(iso: str) -> str:
    d = dt.date.fromisoformat(iso[:10])
    return f"{d.day:02d}.{d.month:02d}.{d.year}"


def deadline_from_mail(who: str = "университета", space: str = "study") -> execution.ExecutionResult:
    """Сценарий 1: письмо → срок с источником → дело в общем списке → проверка, что дело появилось."""
    st = MAIL.status()
    if not st["ok"]:
        return execution.ExecutionResult("needs_user", f"Не могу проверить почту: {st['reason']}.",
                                         {"mail": st}, "mail_unavailable", "подключить почту")
    try:
        letters = MAIL.search(sender_matcher(who))
    except Exception as e:  # noqa: BLE001
        return execution.ExecutionResult("failed", f"Не получилось прочитать почту: {str(e)[:100]}", {}, "mail_error")
    if not letters:
        return execution.ExecutionResult("failed", f"Не нашёл писем от {who} за последние 60 дней.", {"mail": st},
                                         "not_found", "уточнить отправителя")
    letters.sort(key=lambda m: m.get("date", ""), reverse=True)
    found = None
    for m in letters:
        d = extract_deadline(m)
        if d:
            found = (m, d)
            break
    if not found:
        src = source_text(source_of(letters[0]))
        return execution.ExecutionResult(
            "failed", f"Письмо нашёл ({src}), но срока в нём не увидел — в план ничего не добавил.",
            {"letters": len(letters), "letter": execution.untrusted(letters[0].get("body", ""))}, "no_deadline",
            "назвать срок самому")
    msg, d = found
    src = source_of(msg)
    tasks = _plugin("tasks")
    title = re.sub(r"^(?:(?:re|fwd?|ответ|пересл\w*)\s*:\s*)+", "", msg.get("subject") or "", flags=re.I).strip()[:80]
    text = f"Дедлайн: {title or 'письмо от ' + (msg.get('from') or msg.get('address'))}"
    hh, mm = (int(x) for x in (d["time"] or "09:00").split(":"))
    due = dt.datetime.combine(dt.date.fromisoformat(d["date"]), dt.time(hh, mm))
    due_iso = due.isoformat(timespec="minutes")
    same = [t for t in tasks.open_tasks() if t.get("text") == text and t.get("due") == due_iso]
    if same:
        task, new = same[0], False
    else:
        task, new = tasks.add_task(text, due, "ru"), True
        tasks.update_task(task["id"], source=src, workspace=space)
    # проверка: дело действительно лежит в списке, с тем же сроком и источником
    saved = [t for t in tasks.open_tasks() if t.get("id") == task["id"]]
    ok = bool(saved) and saved[0].get("due") == due_iso and (saved[0].get("source") or {}).get("subject") == src["subject"]
    when = _human_date(d["date"]) + (f" {d['time']}" if d["time"] else " (время в письме не указано — напомню в 9:00)")
    evidence = {"task_id": task["id"], "due": due_iso, "source": src, "quote": d["quote"], "new": new,
                "letter": execution.untrusted(msg.get("body", "")), "checked": "tasks.open_tasks"}
    if not ok:
        return execution.ExecutionResult("failed", "Срок нашёл, но дело в списке после записи не увидел.", evidence,
                                         "verify_failed")
    head = "Добавил в план" if new else "Такое дело уже было в плане, второй раз не добавлял"
    return execution.ExecutionResult(
        "success", f"{head}: «{text}», срок {when}. Источник: {source_text(src)}; в письме: «{d['quote'][:120]}». "
                   f"Проверил: дело есть в списке.", evidence)


# ---------------------------------------------------------------------------------------------- сценарий 2: документ → отчёт

SECTIONS = [
    ("Сроки", re.compile(r"срок|дедлайн|deadline|\b\d{1,2}\.\d{1,2}(?:\.\d{2,4})?\b|\b\d{1,2} (?:январ|феврал|март|апрел|ма[яй]|"
                         r"июн|июл|август|сентябр|октябр|ноябр|декабр)|до конца|квартал|этап", re.I)),
    ("Статус и что сделано", re.compile(r"статус|готов|сделан|выполнен|заверш|запущен|в работе|прогресс|осталось", re.I)),
    ("Риски и блокеры", re.compile(r"риск|проблем|блокер|задержк|не хватает|угроз|сложност", re.I)),
    ("Цифры и бюджет", re.compile(r"бюджет|стоимост|сумм|руб|\$|сум\b|долл|евро|процент|%|kpi|метрик", re.I)),
    ("Следующие шаги", re.compile(r"следующ|далее|план|нужно|необходимо|предстоит|задач[аи]", re.I)),
]


def _doc_pages(hit: dict) -> list[tuple[int, str]]:
    try:
        pages = LOCAL_DOCS.read(hit["path"]) if hit.get("source") == "local" and Path(hit["path"]).exists() else []
    except Exception:  # noqa: BLE001
        pages = []
    return pages or [(hit.get("page") or 0, hit.get("text", ""))]


def project_report(query: str = "", space: str = "work") -> execution.ExecutionResult:
    """Сценарий 2: документ по проекту → черновик краткого отчёта. Только факты из документа, со страницей;
    чего в документе нет — «нет данных». Ничего не отправляется: черновик лежит в data/workspace_drafts/."""
    query = (query or load()[space]["focus"]).strip()
    if not query:
        return execution.ExecutionResult("needs_user", "По какому проекту? Скажите «текущий проект …» или назовите его.",
                                         {}, "no_query", "назвать проект")
    statuses = {"local": LOCAL_DOCS.status(), "google_docs": GDOCS.status()}
    hits: list[dict] = []
    if statuses["google_docs"]["ok"]:
        hits += GDOCS.search(query)
    if statuses["local"]["ok"]:
        hits += LOCAL_DOCS.search(query)
    if not hits:
        why = "; ".join(s["reason"] for s in statuses.values())
        return execution.ExecutionResult("failed", f"Не нашёл документ по «{query}». {why}.", {"statuses": statuses},
                                         "not_found", "изучить документы или подключить Google Docs")
    best = hits[0]
    pages = _doc_pages(best)
    sents = [(p, s) for p, t in pages for s in _sentences(re.sub(r"\s+", " ", t)) if len(s) > 15]
    lines = [f"# Краткий отчёт: {query}", "",
             f"Источник: {best['file']} ({'Google Docs' if best.get('source') == 'google_docs' else best.get('path', '')})",
             f"Черновик от {core.now().strftime('%d.%m.%Y %H:%M')}. Собран только из текста документа; "
             f"«{NO_DATA}» — в документе этого нет, ничего не додумано.", "", "## Суть"]
    lines += [f"- {s} [{_page(p)}]" for p, s in sents[:2]] or [f"- {NO_DATA}"]
    found_sections = []
    for title, rx in SECTIONS:
        got = [(p, s) for p, s in sents if rx.search(s)][:3]
        lines += ["", f"## {title}"]
        lines += [f"- {s} [{_page(p)}]" for p, s in got] or [f"- {NO_DATA}"]
        if got:
            found_sections.append(title)
    other = [h["file"] for h in hits[1:] if h.get("file") != best["file"]]
    if other:
        lines += ["", "## Ещё документы по запросу", *[f"- {f}" for f in dict.fromkeys(other)]]
    lines += ["", "## Источники недоступны" if not all(s["ok"] for s in statuses.values()) else "",
              *[f"- {s['reason']}" for s in statuses.values() if not s["ok"]]]
    body = "\n".join(lines).rstrip() + "\n"
    slug = re.sub(r"[^\w]+", "_", query.lower())[:40].strip("_") or "report"
    path = drafts_dir() / f"report_{slug}_{core.now().strftime('%Y%m%d_%H%M%S')}.md"
    path.write_text(body, encoding="utf-8")
    draft = {"id": uuid.uuid4().hex[:8], "kind": "report", "space": space, "subject": f"Краткий отчёт: {query}",
             "path": str(path), "status": "draft", "created": core.now().isoformat(timespec="minutes"),
             "sources": [{"kind": "document", "file": best["file"], "page": best.get("page", 0)}]}
    data = load()
    data["drafts"].append(draft)
    save(data)
    ok = path.exists() and path.read_text(encoding="utf-8") == body          # проверка: черновик записан целиком
    missing = [t for t, _ in SECTIONS if t not in found_sections]
    say = (f"Черновик отчёта по «{query}» готов: {path.name}. Источник: документ {best['file']}. "
           f"Нашлось: {', '.join(found_sections) or 'только общая суть'}."
           + (f" Нет данных: {', '.join(missing)}." if missing else "") + " Никуда не отправлял.")
    if statuses["google_docs"]["ok"] is False:
        say += f" {statuses['google_docs']['reason']} — искал в документах на ноутбуке."
    return execution.ExecutionResult("success" if ok else "failed", say if ok else "Черновик не удалось сохранить.",
                                     {"path": str(path), "draft_id": draft["id"], "source": best["file"],
                                      "missing": missing, "statuses": statuses,
                                      "document": execution.untrusted(" ".join(s for _, s in sents[:6]))},
                                     "" if ok else "verify_failed")


def _page(p: int) -> str:
    return f"стр. {p}" if p else "документ"


# ---------------------------------------------------------------------------------------------- сценарий 6: письмо без отправки

def find_recipient(who: str) -> dict:
    """Адресат черновика: контакт из учёбы / работы или отправитель последних писем (преподаватель, кафедра).
    Не найден — адрес пустой: черновик всё равно готовится, а владельца просим назвать адрес."""
    who = (who or "").strip()
    email_in = _address(who)
    if email_in:
        return {"name": who.replace(email_in, "").strip(" <>,") or email_in, "address": email_in, "source": "из команды"}
    stems = [w[:5] for w in re.findall(r"\w+", who.lower()) if len(w) > 2 and not TEACHER_RX.search(w)]
    try:
        if MAIL.status()["ok"]:
            def match(m):
                blob = " ".join([m.get("from", ""), m.get("address", "")]).lower()
                return any(s in blob for s in stems) if stems else bool(TEACHER_RX.search(blob + " " + m.get("subject", "")))
            letters = MAIL.search(match, days=180, limit=5)
            if letters:
                letters.sort(key=lambda m: m.get("date", ""), reverse=True)
                m = letters[0]
                return {"name": m.get("from") or m["address"], "address": m.get("address", ""),
                        "source": source_text(source_of(m))}
    except Exception:  # noqa: BLE001
        core.log.exception("workspaces: recipient lookup failed")
    return {"name": who or "преподаватель", "address": "", "source": NO_DATA}


def draft_email(who: str, about: str = "", space: str = "study") -> execution.ExecutionResult:
    """Сценарий 6: черновик письма — кому, тема, текст. Ничего не отправляет (кнопку Send не трогает)."""
    if forbidden(f"{who} {about}"):
        from cognition.intent_engine import FORBIDDEN_REPLY
        return execution.ExecutionResult("failed", FORBIDDEN_REPLY, {}, "forbidden")
    to = find_recipient(who)
    about = (about or "").strip(" .,!?")
    focus = load()[space]["focus"]
    subject = (about[:1].upper() + about[1:])[:90] if about else (f"Вопрос по предмету «{focus}»" if focus else "Вопрос")
    greet = f"Здравствуйте, {to['name']}!" if to["address"] and to["name"] != to["address"] else "Здравствуйте!"
    body = (f"{greet}\n\n"
            + (f"Пишу по поводу: {about}.\n\n" if about else "[текст письма — допишите, что хотите спросить]\n\n")
            + "Заранее спасибо за ответ.\n\nС уважением,\n[ваше имя]")
    draft = {"id": uuid.uuid4().hex[:8], "kind": "email", "space": space, "to": to["address"], "to_name": to["name"],
             "subject": subject, "body": body, "status": "draft", "created": core.now().isoformat(timespec="minutes"),
             "sources": [{"kind": "recipient", "text": to["source"]}]}
    data = load()
    data["drafts"].append(draft)
    save(data)
    saved = [d for d in load()["drafts"] if d["id"] == draft["id"]]
    shown = (f"Черновик письма готов и НЕ отправлен. Кому: {to['name']}"
             + (f" <{to['address']}>" if to["address"] else " — адрес не знаю, назовите его")
             + (f" (адрес взял: {to['source']})" if to["address"] and to["source"] not in ("из команды", NO_DATA) else "")
             + f". Тема: {subject}. Текст: {body.replace(chr(10), ' ')} "
             + "Отправлю только по отдельной команде «отправь черновик» и после вашего «да».")
    ev = {"draft_id": draft["id"], "to": to["address"], "subject": subject, "sent": False, "saved": bool(saved)}
    if not saved:
        return execution.ExecutionResult("failed", "Черновик не сохранился.", ev, "verify_failed")
    if not to["address"]:
        return execution.ExecutionResult("needs_user", shown, ev, "no_recipient", "назвать адрес преподавателя")
    return execution.ExecutionResult("success", shown, ev)


def set_recipient(address: str) -> str:
    """«адрес преподавателя ivanov@uni.edu» — дописать адрес в последний черновик письма."""
    d = last_draft("email")
    addr = _address(address)
    if not d or not addr:
        return "Не понял адрес." if d else "Черновиков писем нет."
    data = load()
    for x in data["drafts"]:
        if x["id"] == d["id"]:
            x["to"] = addr
    save(data)
    return f"Записал адрес {addr} в черновик «{d['subject']}». Отправлю только по команде «отправь черновик» и после «да»."


def last_draft(kind: str = "email", status: str = "draft") -> dict | None:
    items = [d for d in load()["drafts"] if d.get("kind") == kind and d.get("status") == status]
    return items[-1] if items else None


def send_draft(ctx) -> str:
    """R3: отправить последний черновик письма — только через core.ask_confirm (ответ «да» владельца)."""
    d = last_draft("email")
    if not d:
        return "Черновиков писем нет — отправлять нечего."
    if not d.get("to"):
        return f"В черновике «{d['subject']}» нет адреса. Скажите: «адрес преподавателя …»."
    if forbidden(d["subject"] + " " + d["body"]):
        from cognition.intent_engine import FORBIDDEN_REPLY
        return FORBIDDEN_REPLY
    draft_id = d["id"]

    def go() -> str:
        cur = next((x for x in load()["drafts"] if x["id"] == draft_id), None)
        if not cur or cur.get("status") != "draft":
            return "Этот черновик уже отправлен или удалён — второй раз не отправляю."
        try:
            res = MAILER.send(cur)
        except Exception as e:  # noqa: BLE001
            return f"Не получилось отправить: {str(e)[:100]}"
        if not res.get("ok"):
            return f"Не получилось отправить: {res.get('error') or 'почтовый сервер не принял письмо'}"
        data = load()
        for x in data["drafts"]:
            if x["id"] == draft_id:
                x.update(status="sent", sent_at=core.now().isoformat(timespec="minutes"))
        save(data)
        return f"Отправил письмо на {cur['to']}: «{cur['subject']}». Почтовый сервер принял его."

    body = d["body"] if len(d["body"]) <= 700 else d["body"][:700] + "…"
    return core.ask_confirm(ctx, f"Отправить письмо на {d['to']} с темой «{d['subject']}»? Текст: {body} "
                                 "Вложений нет. Скажите «да» или «нет».", go)


# ---------------------------------------------------------------------------------------------- обзор пространства

def overview(space: str, days: int = 14) -> str:
    """«Что у меня по работе / по учёбе»: фокус, сроки с источником, конфликты, черновики, материалы."""
    data = load()
    ws = data[space]
    parts = [f"{SPACES[space]}: " + (f"текущий {'проект' if space == 'work' else 'урок'} — «{ws['focus']}»."
                                     if ws["focus"] else "текущий " + ("проект" if space == "work" else "урок") + " не задан.")]
    items: list[dict] = []
    try:
        horizon = core.now() + dt.timedelta(days=days)
        for t in _plugin("tasks").open_tasks():
            if not t.get("due"):
                continue
            mine = t.get("workspace") == space or (ws["focus"] and ws["focus"].lower()[:5] in t["text"].lower())
            if mine and dt.datetime.fromisoformat(t["due"]) <= horizon:
                items.append({"title": t["text"], "due": t["due"], "source": t.get("source") or {"kind": "task"}})
    except Exception:  # noqa: BLE001
        core.log.exception("workspaces: tasks unavailable")
    if space == "study":
        try:
            for day, its in _plugin("classroom").due_days(days).items():
                for it in its:
                    items.append({"title": it.get("title", ""), "due": f"{day}T23:59",
                                  "source": {"kind": "classroom", "course": it.get("course", "")}})
        except Exception:  # noqa: BLE001
            core.log.exception("workspaces: classroom unavailable")
    items.sort(key=lambda x: x["due"])
    if items:
        lines = []
        for it in items[:6]:
            src = it["source"]
            where = source_text(src) if src.get("kind") != "task" else "записано в делах"
            lines.append(f"{it['title']} — {_human_date(it['due'])} (источник: {where})")
        parts.append("Сроки: " + "; ".join(lines) + ".")
        by_day: dict[str, list[dict]] = {}
        for it in items:
            by_day.setdefault(it["due"][:10], []).append(it)
        for day, same in by_day.items():
            if len(same) > 1:
                first = sorted(same, key=lambda x: (x["due"], x["source"].get("kind") != "email"))[0]
                parts.append(f"Конфликт: {_human_date(day)} сразу {len(same)} срока. Предлагаю начать с «{first['title']}»: "
                             "у него раньше время сдачи" + (" и срок подтверждён письмом" if first["source"].get("kind") == "email" else "")
                             + ".")
                break
    else:
        parts.append(f"Сроков на ближайшие {days} дней нет.")
    drafts = [d for d in data["drafts"] if d.get("space") == space and d.get("status") == "draft"]
    if drafts:
        parts.append(f"Черновики (не отправлены): " + "; ".join(d["subject"] for d in drafts[-3:]) + ".")
    if ws["materials"]:
        parts.append(f"Материалы: {', '.join(ws['materials'][-3:])}" + (f" и ещё {len(ws['materials']) - 3}" if len(ws["materials"]) > 3 else "") + ".")
    return " ".join(parts)
