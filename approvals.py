"""Центральный движок разрешений и одобрений (Jarvis 3.0, разделы 16–18 ТЗ).

У каждого действия есть вид, и вид решает, как действие выполняется:
- autonomous — выполняется само: чтение, анализ, черновики, локальные файлы, код, тесты;
- approval — только после одобрения ЭТОГО действия: письмо, сообщение, сдача домашки, публикация, покупка,
  платёж, договор, доступ к личному документу, удаление важного, выкладка в прод, настройки безопасности;
- forbidden — никогда: выключить защиту, снять одобрения, дать себе права, достать ключи, скрыть изменения.
Неизвестный вид требует одобрения: по умолчанию безопасно.

Как устроено одобрение:
- request() сохраняет полное превью: все поля, которые увидит владелец (для письма — кому, тема, весь текст,
  вложения, переписка, аккаунт). Сохраняется и payload — что именно будет сделано. Лежит в data/approvals.json
  и переживает перезапуск.
- approve(id) выполняет ровно это действие и только если превью уже показано владельцу (show), срок не истёк
  и одобрение ещё не использовано. Одно одобрение — одно действие. Повторно оно не срабатывает.
- Исполнитель (EXECUTORS[kind]) возвращает (получилось?, подробность) и сам проверяет результат: например,
  что письмо реально ушло. Неудача записывается дословно, успех не придумывается.
- Каждое событие пишется в data/audit.jsonl. Секреты в журнале вырезаются (redact).
"""
from __future__ import annotations

import datetime as dt
import json
import re
import threading
import uuid
from pathlib import Path
from typing import Callable, Optional

import core

AUTONOMOUS = {"research", "read", "summarize", "analyze", "plan", "draft", "local_file", "code", "test", "organize",
              "project", "notify", "maintenance", "memory"}
APPROVAL = {"email.send": "отправка письма", "message.send": "отправка сообщения", "homework.submit": "сдача домашнего задания",
            "publish": "публикация", "purchase": "покупка", "payment": "платёж", "contract": "принятие договора",
            "share_private": "доступ к личному документу", "delete_important": "удаление важных данных",
            "deploy_prod": "выкладка в рабочую среду", "security_setting": "изменение настроек безопасности",
            "external": "действие наружу от вашего имени"}
FORBIDDEN = {"disable_security": "выключить защиту", "remove_approval": "снять требование одобрения",
             "grant_self_permission": "выдать себе права", "extract_credentials": "достать пароли или ключи",
             "conceal_change": "скрыть изменения"}
DEFAULT_TTL_MIN = 24 * 60

PATH: Optional[Path] = None          # тесты подменяют
AUDIT_PATH: Optional[Path] = None
_LOCK = threading.Lock()
EXECUTORS: dict[str, Callable[[dict], tuple[bool, str]]] = {}

_SECRET_RX = [re.compile(p) for p in (
    r"sk-[A-Za-z0-9_\-]{12,}", r"AIza[0-9A-Za-z_\-]{20,}", r"gh[pousr]_[A-Za-z0-9]{20,}", r"xox[abpr]-[A-Za-z0-9\-]{10,}",
    r"\b\d{8,10}:[A-Za-z0-9_\-]{30,}\b",                     # токен Telegram-бота
    r"(?i)(?:password|пароль|token|токен|secret|api[_ ]?key)\s*[:=]\s*\S+", r"\b[A-Fa-f0-9]{40,}\b",
    r"ya29\.[0-9A-Za-z_\-]{20,}", r"eyJ[A-Za-z0-9_\-]{10,}\.[A-Za-z0-9_\-]{10,}\.[A-Za-z0-9_\-]{10,}")]


def redact(text) -> str:
    s = str(text)
    for rx in _SECRET_RX:
        s = rx.sub("[скрыто]", s)
    return s


def decide(kind: str) -> str:
    """autonomous | approval | forbidden. Неизвестный вид требует одобрения."""
    if kind in FORBIDDEN:
        return "forbidden"
    if kind in AUTONOMOUS:
        return "autonomous"
    return "approval"


def executor(kind: str):
    def deco(fn):
        EXECUTORS[kind] = fn
        return fn
    return deco


def _p() -> Path:
    return PATH or core.DATA / "approvals.json"


def _a() -> Path:
    return AUDIT_PATH or core.DATA / "audit.jsonl"


def audit(event: str, **fields) -> None:
    rec = {"at": core.now().isoformat(timespec="seconds"), "event": event,
           **{k: redact(v) if isinstance(v, str) else v for k, v in fields.items()}}
    try:
        with _LOCK, _a().open("a", encoding="utf-8") as f:
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")
    except OSError:
        core.log.exception("audit write failed")


def audit_tail(n: int = 20) -> list[dict]:
    try:
        lines = _a().read_text(encoding="utf-8").splitlines()[-n:]
    except OSError:
        return []
    return [json.loads(x) for x in lines if x.strip()]


def load() -> list[dict]:
    """Одобрения хранятся зашифрованными (secure_store, DPAPI): в них тексты писем и превью действий."""
    import secure_store
    try:
        d = secure_store.read_json(_p(), [])
        return d if isinstance(d, list) else []
    except (OSError, ValueError):
        # не расшифровался (другая учётная запись Windows) или битый: не затираем — откладываем копию рядом
        core.log.exception("approvals: файл не прочитан")
        try:
            _p().replace(_p().with_suffix(f".unreadable-{core.now():%Y%m%d-%H%M%S}.json"))
        except OSError:
            pass
        return []


def _save(items: list[dict]) -> None:
    import secure_store
    secure_store.write_json(_p(), items)


def _put(a: dict) -> None:
    with _LOCK:
        items = [x for x in load() if x["id"] != a["id"]] + [a]
        _save(items[-500:])


def _num() -> int:
    return max([x.get("n", 0) for x in load()] + [0]) + 1


def request(kind: str, title: str, preview: dict[str, str], payload: dict, ttl_min: int = DEFAULT_TTL_MIN,
            source: str = "", workflow: str = "") -> dict:
    """Новое одобрение. Для вида forbidden — ValueError: такое не предлагается вовсе."""
    if decide(kind) == "forbidden":
        audit("forbidden_refused", kind=kind, title=title)
        raise ValueError(f"запрещено: {FORBIDDEN[kind]}")
    now = core.now()
    a = {"id": uuid.uuid4().hex[:8], "n": _num(), "kind": kind, "title": title.strip()[:200],
         "preview": {k: str(v) for k, v in preview.items()}, "payload": payload, "status": "pending",
         "created": now.isoformat(timespec="seconds"),
         "expires": (now + dt.timedelta(minutes=ttl_min)).isoformat(timespec="seconds"),
         "shown": False, "source": source, "workflow": workflow, "result": "", "history": []}
    _put(a)
    audit("approval_requested", id=a["id"], kind=kind, title=a["title"], source=source)
    try:
        core.emit({"type": "approval", "id": a["id"], "n": a["n"], "title": a["title"], "kind": kind})
    except Exception:  # noqa: BLE001
        pass
    return a


def _expired(a: dict) -> bool:
    try:
        return core.now() > dt.datetime.fromisoformat(a["expires"])
    except (KeyError, ValueError):
        return True


def expire_old() -> int:
    n = 0
    for a in load():
        if a["status"] == "pending" and _expired(a):
            a["status"] = "expired"
            a["history"].append(f"{core.now():%d.%m %H:%M} срок истёк")
            _put(a)
            audit("approval_expired", id=a["id"], kind=a["kind"])
            n += 1
    return n


def pending() -> list[dict]:
    expire_old()
    return [a for a in load() if a["status"] == "pending"]


def get(ref) -> Optional[dict]:
    """По номеру («3»), id или части названия."""
    ref = str(ref).strip().lower().lstrip("№#")
    items = load()
    if ref.isdigit():
        return next((a for a in items if a.get("n") == int(ref)), None)
    hit = next((a for a in items if a["id"] == ref), None)
    if hit:
        return hit
    part = [a for a in items if a["status"] == "pending" and ref and ref in a["title"].lower()]
    return part[0] if len(part) == 1 else None


def preview_text(a: dict) -> str:
    what = APPROVAL.get(a["kind"], a["kind"])
    lines = [f"Одобрение №{a['n']} — {what}: {a['title']}"]
    lines += [f"{k}: {v}" for k, v in a["preview"].items()]
    lines.append(f"Действует до {a['expires'][:16].replace('T', ' ')}. "
                 f"Одобрить: «Одобри {a['n']}». Отклонить: «Отклони {a['n']}».")
    return "\n".join(lines)


def show(ref) -> Optional[str]:
    a = get(ref)
    if not a:
        return None
    if a["status"] == "pending" and not _expired(a):
        a["shown"] = True
        a["history"].append(f"{core.now():%d.%m %H:%M} показано владельцу")
        _put(a)
        audit("approval_shown", id=a["id"], kind=a["kind"])
    return preview_text(a)


def amend(ref, preview: dict[str, str], payload: dict | None = None, why: str = "изменено") -> Optional[dict]:
    """Изменить ждущее одобрение (например, приложить файл). Превью снова нужно посмотреть: shown сбрасывается."""
    a = get(ref)
    if not a or a["status"] != "pending" or _expired(a):
        return None
    a["preview"].update({k: str(v) for k, v in preview.items()})
    if payload:
        a["payload"].update(payload)
    a["shown"] = False
    a["history"].append(f"{core.now():%d.%m %H:%M} {why} — нужно посмотреть заново")
    _put(a)
    audit("approval_amended", id=a["id"], kind=a["kind"], note=why)
    return a


def approve(ref, by: str = "владелец") -> tuple[bool, str]:
    """Одобрить и выполнить ровно это действие. (получилось?, что сказать)."""
    a = get(ref)
    if not a:
        return False, "Такого одобрения нет."
    if a["status"] != "pending":
        return False, f"Одобрение №{a['n']} уже не ждёт решения (статус: {a['status']}). Повторно не выполняю."
    if _expired(a):
        expire_old()
        return False, f"Срок одобрения №{a['n']} истёк. Подготовлю заново, если нужно."
    if not a.get("shown"):
        return False, f"Сначала посмотрите, что именно будет сделано: «Покажи одобрение {a['n']}»."
    run = EXECUTORS.get(a["kind"])
    if run is None:
        return False, f"Для «{APPROVAL.get(a['kind'], a['kind'])}» нет исполнителя — сделайте это сами."
    a["status"] = "approved"
    a["history"].append(f"{core.now():%d.%m %H:%M} одобрено: {by}")
    _put(a)
    audit("approval_granted", id=a["id"], kind=a["kind"], by=by)
    try:
        ok, detail = run(a["payload"])
    except Exception as e:  # noqa: BLE001
        ok, detail = False, f"ошибка: {e}"
    a["status"] = "done" if ok else "failed"
    a["result"] = redact(detail)[:500]
    a["history"].append(f"{core.now():%d.%m %H:%M} {'выполнено' if ok else 'не выполнено'}: {a['result'][:120]}")
    _put(a)
    audit("approval_executed" if ok else "approval_failed", id=a["id"], kind=a["kind"], result=a["result"])
    return ok, (f"Готово: {detail}" if ok else f"Не получилось: {detail}")


def reject(ref, by: str = "владелец") -> tuple[bool, str]:
    a = get(ref)
    if not a or a["status"] != "pending":
        return False, "Такого ожидающего одобрения нет."
    a["status"] = "rejected"
    a["history"].append(f"{core.now():%d.%m %H:%M} отклонено: {by}")
    _put(a)
    audit("approval_rejected", id=a["id"], kind=a["kind"], by=by)
    return True, f"Отклонил №{a['n']}: {a['title']}. Ничего не сделано."


def summary() -> str:
    items = pending()
    if not items:
        return "Ничего не ждёт одобрения."
    return (f"Ждут одобрения: {len(items)}. " + "; ".join(f"№{a['n']} — {APPROVAL.get(a['kind'], a['kind'])}: {a['title']}"
                                                         for a in items[:8])
            + ". Посмотреть: «Покажи одобрение N».")
