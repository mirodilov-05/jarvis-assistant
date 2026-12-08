"""Учёба: уроки в отдельных папках, память о них, карточки с повторением, ответы по конспекту, видео и тесты.

Каждый урок — папка `data/lessons/<название>/`:
    lesson.json    название, предмет, источники, даты
    notes.md       конспект, который Джарвис написал сам (кратко + главное + определения)
    my_notes.md    ваши заметки (Джарвис их не перезаписывает)
    sources/       всё, что вы добавили: текст, файлы, субтитры видео (001-….txt)
    cards.json     карточки «вопрос — ответ» с интервальным повторением (SM-2)
    quiz.json      тестовые вопросы с вариантами
    progress.json  когда и как вы повторяли

Всё работает и без интернета: если мозг (ИИ) недоступен, конспект и карточки собираются простым разбором текста,
а ответы по уроку ищутся по словам. С мозгом результат заметно лучше.
Модуль не зависит от голоса: его вызывают плагины (plugins/study.py, plugins/video.py), веб-панель и тесты.
"""

from __future__ import annotations

import datetime as dt
import difflib
import json
import os
import re
import shutil
import sys
import threading
import time
from pathlib import Path

import core

log = core.log.getChild("study") if hasattr(core, "log") else None
ROOT = core.DATA / "lessons"
TRASH = ROOT / "_trash"
LOCK = threading.RLock()
MAX_SOURCE_CHARS = 400_000          # дальше одного источника не читаем (книга целиком — это уже несколько уроков)
PART_CHARS = 9000                   # столько текста за один запрос к мозгу
MAX_PARTS = 6
_BAD = re.compile(r'[\\/:*?"<>|\r\n\t]+')


# ---------------------------------------------------------------------------
# мелочи
# ---------------------------------------------------------------------------

def _now() -> str:
    return dt.datetime.now().isoformat(timespec="seconds")


def _read(path: Path, default):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default


def _write(path: Path, data) -> None:
    """Запись через временный файл: обрыв питания не оставит половину урока."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    os.replace(tmp, path)


def clean_title(title: str) -> str:
    t = _BAD.sub(" ", title or "").strip(" .")
    t = re.sub(r"\s+", " ", t)
    t = t[:60].strip(" .")
    return t[:1].upper() + t[1:]


def stem(w: str) -> str:
    """Грубая основа слова: «функции», «функция», «функцию» дают одно и то же. Хватает для поиска по уроку."""
    w = w.lower().replace("ё", "е")
    return w[:max(4, len(w) - 2)] if len(w) > 4 else w


_STOP = set("и в во не что он на я с со как а то все она так его но да ты к у же вы за бы по только ее мне было вот от меня "
            "еще нет о из ему теперь когда даже ну вдруг ли если уже или ни быть был него до вас нибудь опять уж вам сказал "
            "это этот эта эти тот те там тут для при про над под без между через чем кто чего чему the a an of to in is are "
            "and or for on with as by it this that be from at".split())


def words(text: str) -> list[str]:
    return [stem(w) for w in re.findall(r"[a-zA-Zа-яА-ЯёЁ0-9]{2,}", text or "") if w.lower() not in _STOP]


# ---------------------------------------------------------------------------
# уроки: создать, найти, переименовать, удалить, сделать текущим
# ---------------------------------------------------------------------------

def _unique(title: str) -> str:
    name, n = title, 2
    while (ROOT / name).exists():
        name = f"{title} ({n})"
        n += 1
    return name


def create(title: str, subject: str = "") -> dict:
    """Новый урок: создаёт папку и пустые файлы. Если такой уже есть — возвращает его же."""
    title = clean_title(title)
    if not title:
        raise ValueError("Нет названия урока.")
    with LOCK:
        have = find(title, exact=True)
        if have:
            return have
        name = _unique(title)
        folder = ROOT / name
        (folder / "sources").mkdir(parents=True, exist_ok=True)
        meta = {"title": title, "folder": name, "subject": subject.strip(), "created": _now(), "updated": _now(),
                "sources": [], "videos": []}
        _write(folder / "lesson.json", meta)
        _write(folder / "cards.json", [])
        _write(folder / "quiz.json", [])
        _write(folder / "progress.json", {"sessions": [], "last": ""})
        for f, head in (("notes.md", f"# {title}\n\nКонспект появится, когда вы добавите материал.\n"),
                        ("my_notes.md", f"# Мои заметки: {title}\n\n")):
            if not (folder / f).exists():
                (folder / f).write_text(head, encoding="utf-8")
        set_active(name)
        return {**meta, "path": str(folder)}


def folder(name: str) -> Path:
    return ROOT / name


def all_lessons() -> list[dict]:
    out = []
    if not ROOT.exists():
        return out
    for p in sorted(ROOT.iterdir()):
        if p.is_dir() and not p.name.startswith("_") and (p / "lesson.json").exists():
            m = _read(p / "lesson.json", {})
            if m:
                cards = _read(p / "cards.json", [])
                out.append({**m, "folder": p.name, "path": str(p), "cards": len(cards),
                            "due": sum(1 for c in cards if c.get("due", "") <= _now()[:10])})
    return out


def find(name: str, exact: bool = False) -> dict | None:
    """Найти урок по названию «как сказали»: точно, по началу, по словам или похожее."""
    q = (name or "").strip().lower().replace("ё", "е")
    if not q:
        return None
    lessons = all_lessons()
    for l in lessons:
        if l["title"].lower().replace("ё", "е") == q:
            return l
    if exact:
        return None
    for l in lessons:
        t = l["title"].lower().replace("ё", "е")
        if t.startswith(q) or q in t:
            return l
    qw = set(words(q))
    best, score = None, 0.0
    for l in lessons:
        tw = set(words(l["title"]))
        s = len(qw & tw) / max(1, len(qw)) if qw else 0
        s = max(s, difflib.SequenceMatcher(None, q, l["title"].lower().replace("ё", "е")).ratio() * 0.9)
        if s > score:
            best, score = l, s
    return best if score >= 0.6 else None


def get(name: str) -> dict | None:
    p = ROOT / name / "lesson.json"
    m = _read(p, None)
    return {**m, "folder": name, "path": str(ROOT / name)} if m else None


def set_active(name: str) -> None:
    _write(ROOT / "_active.json", {"folder": name, "at": _now()})


def active() -> dict | None:
    name = _read(ROOT / "_active.json", {}).get("folder", "")
    return get(name) if name else None


def rename(name: str, new_title: str) -> dict:
    new_title = clean_title(new_title)
    if not new_title:
        raise ValueError("Нет нового названия.")
    with LOCK:
        l = get(name)
        if not l:
            raise KeyError(name)
        if find(new_title, exact=True):
            raise ValueError("Урок с таким названием уже есть.")
        new = _unique(new_title)
        (ROOT / name).rename(ROOT / new)
        meta = _read(ROOT / new / "lesson.json", {})
        meta.update(title=new_title, folder=new, updated=_now())
        _write(ROOT / new / "lesson.json", meta)
        if (active() or {}).get("folder") in (None, name) or _read(ROOT / "_active.json", {}).get("folder") == name:
            set_active(new)
        return get(new)


def trash(name: str) -> str:
    """Удаление — это перенос в `_trash` (его можно достать руками). Окончательно ничего не стирается."""
    with LOCK:
        src = ROOT / name
        if not (src / "lesson.json").exists():
            raise KeyError(name)
        TRASH.mkdir(parents=True, exist_ok=True)
        dst = TRASH / f"{name} {dt.datetime.now():%Y-%m-%d %H-%M-%S}"
        shutil.move(str(src), str(dst))
        if _read(ROOT / "_active.json", {}).get("folder") == name:
            (ROOT / "_active.json").unlink(missing_ok=True)
        return str(dst)


def open_folder(name: str = "") -> bool:
    path = ROOT / name if name else ROOT
    path.mkdir(parents=True, exist_ok=True)
    try:
        os.startfile(str(path))      # type: ignore[attr-defined]
        return True
    except Exception:  # noqa: BLE001 — не Windows или нет проводника
        return False


# ---------------------------------------------------------------------------
# мозг: один тонкий вызов, который можно подменить в тестах
# ---------------------------------------------------------------------------

def ask_brain(system: str, user: str, max_tokens: int = 1500) -> str:
    """Сырой ответ мозга (без чистки, чтобы JSON не портился). Пусто, если мозга нет — тогда работает разбор без ИИ."""
    llm = sys.modules.get("jarvis_plugin_llm")
    if not llm:
        return ""
    try:
        msgs = [{"role": "user", "content": user}]
        prov = llm.provider()
        if prov == "cloud":
            import cloud
            return cloud.ask(system, msgs, max_tokens) or ""
        if prov == "claude":
            return llm._ask_claude(system, msgs, max_tokens) or ""
        return llm._ask_local(system, msgs, max_tokens) or ""
    except Exception:  # noqa: BLE001
        core.log.exception("study: мозг не ответил")
        return ""


def parse_json(raw: str):
    """Достаёт JSON из ответа, даже если мозг обернул его в ```json или добавил слова вокруг."""
    if not raw:
        return None
    raw = re.sub(r"<think>.*?</think>", "", raw, flags=re.S)
    m = re.search(r"```(?:json)?\s*(.*?)```", raw, re.S)
    body = m.group(1) if m else raw
    for open_c, close_c in (("{", "}"), ("[", "]")):
        a, b = body.find(open_c), body.rfind(close_c)
        if a != -1 and b > a:
            try:
                return json.loads(body[a:b + 1])
            except ValueError:
                continue
    return None


# ---------------------------------------------------------------------------
# источники: текст, файлы, субтитры видео
# ---------------------------------------------------------------------------

def read_file(path: str) -> str:
    """Текст из pdf, docx, txt, md, csv, json — тем, что уже есть в проекте (pypdf, python-docx)."""
    p = Path(path.strip().strip('"'))
    if not p.exists():
        raise FileNotFoundError(str(p))
    ext = p.suffix.lower()
    if ext == ".pdf":
        from pypdf import PdfReader
        return "\n".join((pg.extract_text() or "") for pg in PdfReader(str(p)).pages)
    if ext == ".docx":
        import docx
        return "\n".join(par.text for par in docx.Document(str(p)).paragraphs)
    if ext in (".txt", ".md", ".csv", ".json", ".log", ".srt", ".vtt", ".py", ".html"):
        for enc in ("utf-8-sig", "cp1251", "utf-16"):
            try:
                return p.read_text(encoding=enc)
            except (UnicodeError, OSError):
                continue
    raise ValueError(f"Этот тип файла пока не читаю: {ext or 'без расширения'}")


def add_source(name: str, text: str, label: str, kind: str = "text", url: str = "") -> dict:
    """Кладёт материал в папку урока (sources/001-….txt). Дубль того же текста не добавляется второй раз."""
    text = (text or "").strip()
    if len(text) < 20:
        raise ValueError("Слишком мало текста, чтобы чему-то учиться.")
    text = text[:MAX_SOURCE_CHARS]
    with LOCK:
        meta = _read(ROOT / name / "lesson.json", None)
        if meta is None:
            raise KeyError(name)
        sig = re.sub(r"\W+", "", text.lower())[:400]
        for s in meta["sources"]:
            if s.get("sig") == sig:
                return {**s, "duplicate": True}
        n = len(meta["sources"]) + 1
        fname = f"{n:03d}-{clean_title(label)[:40] or kind}.txt"
        (ROOT / name / "sources").mkdir(parents=True, exist_ok=True)
        (ROOT / name / "sources" / fname).write_text(text, encoding="utf-8")
        src = {"id": n, "kind": kind, "label": label[:80], "file": fname, "chars": len(text), "added": _now(),
               "sig": sig, "url": url}
        meta["sources"].append(src)
        if kind == "video" and url:
            meta.setdefault("videos", []).append({"title": label, "url": url, "added": _now()})
        meta["updated"] = _now()
        _write(ROOT / name / "lesson.json", meta)
        return src


def source_text(name: str, src: dict) -> str:
    try:
        return (ROOT / name / "sources" / src["file"]).read_text(encoding="utf-8")
    except OSError:
        return ""


# ---------------------------------------------------------------------------
# разбор материала: с мозгом и без
# ---------------------------------------------------------------------------

DIGEST_SYSTEM = (
    "Ты помощник по учёбе. Из материала составь конспект для студента. Отвечай ТОЛЬКО JSON без пояснений: "
    '{"summary": "3-5 предложений: о чём материал", "points": ["главная мысль", "..."], '
    '"cards": [{"q": "короткий вопрос", "a": "короткий точный ответ"}], '
    '"quiz": [{"q": "вопрос", "options": ["вариант 1", "вариант 2", "вариант 3", "вариант 4"], "answer": 0, "why": "почему"}]}. '
    "Бери только то, что есть в материале, ничего не выдумывай. 6-12 карточек, 4-8 вопросов теста "
    "(answer — номер верного варианта с нуля), 5-10 главных мыслей. Язык ответа — язык материала."
)


def split_parts(text: str, size: int = PART_CHARS, limit: int = MAX_PARTS) -> list[str]:
    """Делит длинный текст на куски по границам абзацев и предложений; хвост, который не влез, отбрасывается."""
    if len(text) <= size:
        return [text]
    parts, cur = [], ""
    for para in re.split(r"(?<=[.!?…])\s+|\n{2,}", text):
        if len(cur) + len(para) + 1 > size and cur:
            parts.append(cur)
            cur = ""
        cur += (" " if cur else "") + para
    if cur:
        parts.append(cur)
    if len(parts) > limit:                       # равномерно по всему тексту, а не только начало
        step = len(parts) / limit
        parts = [parts[int(i * step)] for i in range(limit)]
    return parts


_DEF = re.compile(r"^(?P<t>[^.!?\n]{2,60}?)\s+(?:—|–|-|это|называется|означает|представляет собой|is|means|refers to)\s+(?P<d>.{15,})$", re.I)


def extractive(text: str) -> dict:
    """Конспект без ИИ: самые «нагруженные» предложения + определения как карточки."""
    sents = [s.strip() for s in re.split(r"(?<=[.!?…])\s+|\n+", text) if 30 <= len(s.strip()) <= 320]
    freq: dict[str, int] = {}
    for s in sents:
        for w in set(words(s)):
            freq[w] = freq.get(w, 0) + 1

    def score(s: str) -> float:
        ws = set(words(s))
        return sum(freq.get(w, 0) for w in ws) / (len(ws) ** 0.5 + 1) if ws else 0

    ranked = sorted(sents, key=score, reverse=True)
    points = [s for s in ranked[:8]]
    points.sort(key=sents.index)
    cards = []
    for s in sents:
        m = _DEF.match(s)
        if m:
            term = m.group("t").strip(" «»\"'")
            if 1 <= len(term.split()) <= 5:
                cards.append({"q": f"Что такое {term}?", "a": m.group("d").strip().rstrip(".") + "."})
        if len(cards) >= 12:
            break
    if len(cards) < 4:                           # определений мало — спрашиваем по главным мыслям
        for s in points:
            ws = [w for w in re.findall(r"[A-Za-zА-Яа-яЁё]{5,}", s)]
            if ws:
                key = max(ws, key=len)
                cards.append({"q": "Закончите мысль: " + s.replace(key, "…", 1), "a": key})
            if len(cards) >= 8:
                break
    return {"summary": " ".join(points[:3]), "points": points, "cards": cards, "quiz": []}


def digest_text(text: str) -> dict:
    """Конспект, карточки и тест по тексту. Идёт по частям, потом склеивает; без мозга — extractive()."""
    out = {"summary": "", "points": [], "cards": [], "quiz": [], "ai": False}
    for part in split_parts(text):
        data = parse_json(ask_brain(DIGEST_SYSTEM, part))
        if isinstance(data, list):
            data = {"cards": data}
        if not isinstance(data, dict) or not (data.get("cards") or data.get("points") or data.get("summary")):
            data = extractive(part)
        else:
            out["ai"] = True
        out["summary"] = (out["summary"] + " " + str(data.get("summary", ""))).strip()
        out["points"] += [str(x) for x in data.get("points", []) if x]
        out["cards"] += [c for c in data.get("cards", []) if isinstance(c, dict) and c.get("q") and c.get("a")]
        out["quiz"] += [q for q in data.get("quiz", []) if _valid_quiz(q)]
    out["summary"] = out["summary"][:1200]
    out["points"] = _dedupe(out["points"])[:30]
    return out


def _valid_quiz(q) -> bool:
    return (isinstance(q, dict) and q.get("q") and isinstance(q.get("options"), list) and len(q["options"]) >= 2
            and isinstance(q.get("answer"), int) and 0 <= q["answer"] < len(q["options"]))


def _dedupe(items: list[str]) -> list[str]:
    seen, out = set(), []
    for x in items:
        k = re.sub(r"\W+", "", x.lower())[:80]
        if k and k not in seen:
            seen.add(k)
            out.append(x)
    return out


def learn(name: str, text: str, label: str, kind: str = "text", url: str = "") -> dict:
    """Главный путь: материал → папка урока → конспект, карточки, тест. Возвращает, что получилось."""
    src = add_source(name, text, label, kind, url)
    if src.get("duplicate"):
        return {"duplicate": True, "source": src, "cards": 0, "points": 0, "quiz": 0}
    full = source_text(name, src)
    dg = digest_text(full)
    with LOCK:
        cards = _read(ROOT / name / "cards.json", [])
        have = {re.sub(r"\W+", "", c["q"].lower()) for c in cards}
        added = 0
        for c in dg["cards"]:
            k = re.sub(r"\W+", "", str(c["q"]).lower())
            if k in have:
                continue
            have.add(k)
            cards.append({"id": f"{src['id']}-{len(cards) + 1}", "q": str(c["q"]).strip(), "a": str(c["a"]).strip(),
                          "src": src["id"], "ease": 2.5, "interval": 0, "reps": 0, "lapses": 0,
                          "due": _now()[:10]})
            added += 1
        _write(ROOT / name / "cards.json", cards)
        quiz = _read(ROOT / name / "quiz.json", [])
        qk = {re.sub(r"\W+", "", q["q"].lower()) for q in quiz}
        nq = 0
        for q in dg["quiz"]:
            k = re.sub(r"\W+", "", q["q"].lower())
            if k not in qk:
                quiz.append({**q, "src": src["id"]})
                qk.add(k)
                nq += 1
        _write(ROOT / name / "quiz.json", quiz)
        _append_notes(name, src, dg)
    return {"duplicate": False, "source": src, "cards": added, "points": len(dg["points"]), "quiz": nq,
            "summary": dg["summary"], "ai": dg["ai"]}


def _append_notes(name: str, src: dict, dg: dict) -> None:
    p = ROOT / name / "notes.md"
    cur = p.read_text(encoding="utf-8") if p.exists() else ""
    if "Конспект появится" in cur:
        cur = f"# {(get(name) or {}).get('title', name)}\n"
    block = [f"\n## {src['id']}. {src['label']}  ({dt.date.today():%d.%m.%Y})\n"]
    if dg["summary"]:
        block.append(dg["summary"] + "\n")
    if dg["points"]:
        block.append("\n**Главное:**\n" + "\n".join(f"- {x}" for x in dg["points"]) + "\n")
    p.write_text(cur.rstrip() + "\n" + "".join(block), encoding="utf-8")


def search_all(question: str, k: int = 3) -> list[dict]:
    """Поиск по ВСЕМ урокам сразу: «что я учил про …». Каждый кусок знает свой урок."""
    out = []
    for l in all_lessons():
        for h in retrieve(l["folder"], question, k):
            out.append({**h, "lesson": l["title"], "folder": l["folder"]})
    q = set(words(question))
    out.sort(key=lambda h: -len(q & set(words(h["text"]))))
    return out[:k]


# ---------------------------------------------------------------------------
# вопросы к уроку
# ---------------------------------------------------------------------------

def chunks(name: str, size: int = 700) -> list[dict]:
    """Кусочки всех материалов урока + конспект + ваши заметки. Каждый знает, откуда он."""
    out = []
    meta = _read(ROOT / name / "lesson.json", {})
    for src in meta.get("sources", []):
        text = source_text(name, src)
        buf = ""
        for s in re.split(r"(?<=[.!?…])\s+|\n+", text):
            if len(buf) + len(s) > size and buf:
                out.append({"text": buf.strip(), "src": src["label"]})
                buf = ""
            buf += s + " "
        if buf.strip():
            out.append({"text": buf.strip(), "src": src["label"]})
    for fname, label in (("my_notes.md", "мои заметки"), ("notes.md", "конспект"), ("deep.md", "разбор глубже")):
        try:
            t = (ROOT / name / fname).read_text(encoding="utf-8")
        except OSError:
            continue
        for para in re.split(r"\n{2,}", t):
            if len(para.strip()) > 40:
                out.append({"text": para.strip()[:size], "src": label})
    return out


def retrieve(name: str, question: str, k: int = 4) -> list[dict]:
    q = set(words(question))
    if not q:
        return []
    cs = chunks(name)
    df: dict[str, int] = {}
    toks = []
    for c in cs:
        ws = set(words(c["text"]))
        toks.append(ws)
        for w in ws:
            df[w] = df.get(w, 0) + 1
    n = max(1, len(cs))
    scored = []
    for c, ws in zip(cs, toks):
        s = sum(1.0 + 1.5 * (1 - df.get(w, 0) / n) for w in q & ws)
        if s:
            scored.append((s / (len(q) ** 0.5), c))
    scored.sort(key=lambda x: -x[0])
    return [c for _, c in scored[:k]]


def answer(name: str, question: str) -> str:
    """Ответ строго по материалам урока. Нет в уроке — так и говорим, не выдумываем."""
    hits = retrieve(name, question)
    if not hits:
        return ""
    ctx = "\n\n".join(f"[{h['src']}] {h['text']}" for h in hits)
    reply = ask_brain("Отвечай на вопрос студента ТОЛЬКО по приведённым материалам урока, по-русски, коротко: 1–3 предложения, "
                      "без списков и разметки. Если ответа в материалах нет, скажи: «В уроке об этом нет».",
                      f"Материалы:\n{ctx}\n\nВопрос: {question}", 300)
    reply = re.sub(r"[*#`_]+", "", reply or "").strip()
    if reply:
        return re.sub(r"\s*\n+\s*", " ", reply)
    best = hits[0]["text"]                      # без мозга: самое подходящее предложение
    qw = set(words(question))
    sents = re.split(r"(?<=[.!?…])\s+", best)
    sents.sort(key=lambda s: -len(qw & set(words(s))))
    return " ".join(sents[:2]).strip()


def summary(name: str) -> str:
    notes = ""
    try:
        notes = (ROOT / name / "notes.md").read_text(encoding="utf-8")
    except OSError:
        pass
    m = re.findall(r"^## .*?\n+(.+?)(?:\n\n|\Z)", notes, re.M | re.S)
    return " ".join(x.strip() for x in m if x.strip() and not x.startswith("**"))[:600]


# ---------------------------------------------------------------------------
# карточки: интервальное повторение (SM-2) и проверка ответа
# ---------------------------------------------------------------------------

def cards(name: str) -> list[dict]:
    return _read(ROOT / name / "cards.json", [])


def due_cards(name: str, n: int = 10, all_if_none: bool = True) -> list[dict]:
    cs = cards(name)
    today = _now()[:10]
    due = sorted((c for c in cs if c.get("due", "") <= today), key=lambda c: (c.get("due", ""), c.get("ease", 2.5)))
    if not due and all_if_none:
        due = sorted(cs, key=lambda c: c.get("due", ""))
    return due[:n]


def review(name: str, card_id: str, quality: int) -> dict | None:
    """quality 0..5 (как в SM-2): 0–2 забыл, 3 с трудом, 4 хорошо, 5 легко."""
    with LOCK:
        cs = _read(ROOT / name / "cards.json", [])
        for c in cs:
            if c["id"] != card_id:
                continue
            if quality < 3:
                c["reps"], c["interval"] = 0, 0
                c["lapses"] = c.get("lapses", 0) + 1
                c["due"] = _now()[:10]                      # забытое вернётся в этой же сессии/сегодня
            else:
                c["interval"] = 1 if c["reps"] == 0 else 3 if c["reps"] == 1 else max(1, round(c["interval"] * c["ease"]))
                c["reps"] += 1
                c["due"] = (dt.date.today() + dt.timedelta(days=c["interval"])).isoformat()
            c["ease"] = max(1.3, round(c.get("ease", 2.5) + 0.1 - (5 - quality) * (0.08 + (5 - quality) * 0.02), 2))
            _write(ROOT / name / "cards.json", cs)
            return c
    return None


def grade(card: dict, said: str) -> tuple[int, str]:
    """Сравнивает ответ с эталоном по смыслу слов. (качество 0..5, вердикт: верно / частично / неверно)."""
    want = set(words(card["a"]))
    got = set(words(said))
    if not got:
        return 0, "неверно"
    if not want:
        return 4, "верно"
    hit = len(want & got) / len(want)
    # опечатки и формы слов: похожие основы тоже считаются
    fuzzy = sum(1 for w in want - got if any(difflib.SequenceMatcher(None, w, g).ratio() >= 0.8 for g in got)) / len(want)
    score = min(1.0, hit + 0.8 * fuzzy)
    if score >= 0.6 or (len(want) <= 2 and score >= 0.5):
        return (5 if score >= 0.9 else 4), "верно"
    if score >= 0.3:
        return 3, "частично"
    return 1, "неверно"


def log_session(name: str, asked: int, right: int) -> None:
    with LOCK:
        pr = _read(ROOT / name / "progress.json", {"sessions": [], "last": ""})
        pr["sessions"].append({"at": _now(), "asked": asked, "right": right})
        pr["sessions"] = pr["sessions"][-200:]
        pr["last"] = _now()
        _write(ROOT / name / "progress.json", pr)


def stats(name: str) -> dict:
    cs = cards(name)
    pr = _read(ROOT / name / "progress.json", {"sessions": []})
    asked = sum(s["asked"] for s in pr["sessions"])
    right = sum(s["right"] for s in pr["sessions"])
    today = _now()[:10]
    return {"cards": len(cs), "due": sum(1 for c in cs if c.get("due", "") <= today),
            "learned": sum(1 for c in cs if c.get("interval", 0) >= 7), "sessions": len(pr["sessions"]),
            "accuracy": round(100 * right / asked) if asked else None, "last": pr.get("last", "")}


def quiz(name: str) -> list[dict]:
    return _read(ROOT / name / "quiz.json", [])


# ---------------------------------------------------------------------------
# видео: субтитры YouTube без ключей и без сторонних библиотек
# ---------------------------------------------------------------------------

_UA = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Safari/537.36",
       "Accept-Language": "ru,en;q=0.8", "Cookie": "CONSENT=YES+1; SOCS=CAI"}


def video_id(url: str) -> str:
    m = re.search(r"(?:v=|youtu\.be/|/shorts/|/embed/)([\w-]{11})", url or "")
    return m.group(1) if m else ""


def _pick_track(tracks: list[dict], prefer: tuple[str, ...] = ("ru", "en")) -> dict | None:
    for lang in prefer:
        for t in tracks:
            if t.get("languageCode", "").startswith(lang) and t.get("kind") != "asr":
                return t
    for lang in prefer:
        for t in tracks:
            if t.get("languageCode", "").startswith(lang):
                return t
    return tracks[0] if tracks else None


def _tracks_innertube(vid: str) -> tuple[list[dict], str]:
    import requests
    r = requests.post("https://www.youtube.com/youtubei/v1/player?prettyPrint=false", headers=_UA, timeout=10, json={
        "context": {"client": {"clientName": "ANDROID", "clientVersion": "20.10.38", "hl": "ru"}},
        "videoId": vid})
    j = r.json()
    tr = (j.get("captions", {}).get("playerCaptionsTracklistRenderer", {}) or {}).get("captionTracks", [])
    return tr, (j.get("videoDetails", {}) or {}).get("title", "")


def _tracks_page(vid: str) -> tuple[list[dict], str]:
    import requests
    html = requests.get(f"https://www.youtube.com/watch?v={vid}&hl=ru", headers=_UA, timeout=10).text
    m = re.search(r'"captionTracks":(\[.*?\])', html)
    tr = json.loads(m.group(1)) if m else []
    t = re.search(r'<title>(.*?) - YouTube</title>', html)
    return tr, (t.group(1) if t else "")


def _fetch_track(track: dict) -> str:
    import requests
    url = track["baseUrl"].replace("\\u0026", "&")
    r = requests.get(url + ("&" if "?" in url else "?") + "fmt=json3", headers=_UA, timeout=12)
    text = []
    try:
        for ev in r.json().get("events", []):
            seg = "".join(s.get("utf8", "") for s in ev.get("segs", []) or [])
            if seg.strip():
                text.append(seg.replace("\n", " ").strip())
    except ValueError:
        # формат 3 (<p t= d=>…</p>, внутри бывают <s>) или старый (<text>…</text>)
        text = [re.sub(r"<[^>]+>", "", x) for x in re.findall(r"<(?:p|text)(?: [^>]*)?>(.*?)</(?:p|text)>", r.text, re.S)]
    import html as _h
    return re.sub(r"\s+", " ", _h.unescape(" ".join(text))).strip()


def video_transcript(url: str) -> tuple[str, str]:
    """(название, текст субтитров). Бросает RuntimeError с понятной причиной."""
    vid = video_id(url)
    if not vid:
        raise RuntimeError("Не вижу ссылки на видео YouTube.")
    title, tracks = "", []
    for fn in (_tracks_innertube, _tracks_page):
        try:
            tracks, title = fn(vid)
        except Exception:  # noqa: BLE001
            tracks = []
        if tracks:
            break
    t = _pick_track(tracks)
    if not t:
        raise RuntimeError("У этого видео нет субтитров, поэтому прочитать его я не могу. "
                           "Можно сказать «прочитай экран и добавь в урок» на нужном слайде.")
    text = _fetch_track(t)
    if len(text) < 40:
        raise RuntimeError("Субтитры пустые.")
    return title or f"Видео {vid}", text


# ---------------------------------------------------------------------------
# тесты на экране: прочитать вопросы, найти ответы по урокам, при желании отметить
# ---------------------------------------------------------------------------

SOLVE_SYSTEM = (
    "Ты решаешь тест, показанный на снимке экрана. Найди все вопросы с вариантами ответа и верни ТОЛЬКО JSON-массив: "
    '[{"q": "текст вопроса", "kind": "single|multi|text", "options": [{"text": "вариант", "box": [ymin, xmin, ymax, xmax]}], '
    '"answer": [номера верных вариантов с нуля], "text_answer": "", "confidence": 0.0-1.0, "why": "одна фраза"}]. '
    "box — рамка кружка/флажка выбора ИЛИ текста варианта, в координатах 0–1000 от размеров снимка. "
    "Если вопрос открытый, kind=text и ответ в text_answer. Если вопросов не видно — верни []. "
    "Отвечай по знаниям и по материалам урока, если они даны. Не придумывай уверенность: сомневаешься — confidence ниже 0.6."
)
_DANGER = re.compile(r"отправ|заверш|сдать|submit|finish|send|завершить|закончить тест|готово", re.I)


def parse_solution(raw: str) -> list[dict]:
    data = parse_json(raw)
    if isinstance(data, dict):
        data = data.get("questions") or [data]
    out = []
    for q in data or []:
        if not isinstance(q, dict) or not q.get("q"):
            continue
        opts = [o for o in q.get("options", []) if isinstance(o, dict) and o.get("text")]
        ans = [a for a in q.get("answer", []) if isinstance(a, int) and 0 <= a < len(opts)] if isinstance(q.get("answer"), list) else []
        try:
            conf = float(q.get("confidence", 0.5))
        except (TypeError, ValueError):
            conf = 0.5
        out.append({"q": str(q["q"]), "kind": q.get("kind", "single"), "options": opts, "answer": ans,
                    "text_answer": str(q.get("text_answer", "")), "confidence": max(0.0, min(1.0, conf)),
                    "why": str(q.get("why", ""))})
    return out


def solve_screen(lesson: str = "") -> tuple[list[dict], tuple[int, int, int, int], str]:
    """Снимок активного окна → вопросы и ответы. (вопросы, прямоугольник окна на экране, название окна)."""
    import base64

    import cloud
    import vision
    title, img, rect = vision.capture_ex()
    if vision._is_blank(img):
        raise RuntimeError("Экран для меня чёрный: сверните игру или окно с защитой от снимков.")
    data = base64.b64encode(vision.png(vision.shrink(img))).decode()
    context = ""
    if lesson:
        hits = []
        for ch in chunks(lesson)[:400]:
            hits.append(ch["text"])
        # материалы урока подмешиваем целиком, если помещаются: так точнее, чем поиск по одному вопросу
        context = "\n\nМатериалы урока:\n" + "\n".join(hits)[:9000]
    raw = cloud.look(SOLVE_SYSTEM + context, "Реши тест на снимке.", data, max_tokens=1800)
    return parse_solution(raw), rect, title


def option_point(opt: dict, rect: tuple[int, int, int, int]) -> tuple[int, int] | None:
    """Центр рамки варианта в пикселях экрана. None — рамки нет или она выглядит неправдоподобно."""
    box = opt.get("box")
    if not (isinstance(box, list) and len(box) == 4 and all(isinstance(v, (int, float)) for v in box)):
        return None
    y0, x0, y1, x1 = box
    if not (0 <= x0 < x1 <= 1000 and 0 <= y0 < y1 <= 1000):
        return None
    l, t, r, b = rect
    return int(l + (x0 + x1) / 2000 * (r - l)), int(t + (y0 + y1) / 2000 * (b - t))


def click_answers(questions: list[dict], rect: tuple[int, int, int, int], min_conf: float = 0.6) -> tuple[int, int]:
    """Отмечает уверенные ответы. Кнопки «отправить/завершить» не нажимает никогда. (отмечено, пропущено)."""
    import ctypes
    u32 = ctypes.windll.user32
    done = skipped = 0
    for q in questions:
        if q["kind"] == "text" or q["confidence"] < min_conf or not q["answer"]:
            skipped += 1
            continue
        for i in q["answer"]:
            opt = q["options"][i]
            pt = option_point(opt, rect)
            if not pt or _DANGER.search(opt["text"]):
                skipped += 1
                continue
            u32.SetCursorPos(*pt)
            time.sleep(0.15)
            u32.mouse_event(0x0002, 0, 0, 0, 0)
            u32.mouse_event(0x0004, 0, 0, 0, 0)
            time.sleep(0.35)
            done += 1
    return done, skipped


def describe_solution(questions: list[dict], limit: int = 4) -> str:
    """Короткий текст для голоса: «Вопрос 1: ответ Б — …». Длинный список остаётся на экране в журнале."""
    if not questions:
        return "Не вижу на экране вопросов с вариантами."
    parts = []
    for n, q in enumerate(questions[:limit], 1):
        if q["answer"]:
            letters = ", ".join(f"{chr(1040 + min(i, 30))}: {q['options'][i]['text'][:60]}" for i in q["answer"])
            parts.append(f"Вопрос {n}: {letters}")
        elif q["text_answer"]:
            parts.append(f"Вопрос {n}: {q['text_answer'][:80]}")
        else:
            parts.append(f"Вопрос {n}: не уверен")
    more = f" И ещё {len(questions) - limit}." if len(questions) > limit else ""
    return ". ".join(parts) + "." + more


# ---------------------------------------------------------------------------
# самопроверка и слайды
# ---------------------------------------------------------------------------

def self_test(name: str, limit: int = 10) -> dict:
    """Джарвис сам решает тест по уроку, опираясь только на конспект: так видно, выучил ли он тему.
    Ошибки превращаются в карточки. Без мозга возвращает {"asked": 0}."""
    items = quiz(name)[:limit]
    right = asked = 0
    wrong = []
    for it in items:
        ctx = "\n".join(h["text"] for h in retrieve(name, it["q"] + " " + " ".join(it["options"]), 3))
        opts = "\n".join(f"{i + 1}) {o}" for i, o in enumerate(it["options"]))
        raw = ask_brain("Ответь на тестовый вопрос по материалам. Верни только номер верного варианта цифрой.",
                        f"Материалы:\n{ctx}\n\nВопрос: {it['q']}\n{opts}", 8)
        m = re.search(r"\d", raw or "")
        if not m:
            continue
        asked += 1
        if int(m.group()) - 1 == it["answer"]:
            right += 1
        else:
            wrong.append(it)
    if wrong:
        with LOCK:
            cs = _read(ROOT / name / "cards.json", [])
            have = {re.sub(r"\W+", "", c["q"].lower()) for c in cs}
            for it in wrong:
                k = re.sub(r"\W+", "", it["q"].lower())
                if k not in have:
                    cs.append({"id": f"t-{len(cs) + 1}", "q": it["q"], "a": it["options"][it["answer"]], "src": 0,
                               "ease": 2.5, "interval": 0, "reps": 0, "lapses": 0, "due": _now()[:10]})
            _write(ROOT / name / "cards.json", cs)
    if asked:
        log_session(name, asked, right)
    return {"asked": asked, "right": right, "wrong": len(wrong)}


SLIDES_SYSTEM = (
    "Сделай слайды для короткой лекции по конспекту. Верни ТОЛЬКО JSON-массив: "
    '[{"title": "заголовок слайда", "bullets": ["короткий тезис", "..."]}]. 6-10 слайдов: вступление, основные идеи, '
    "примеры, вывод. На слайде 2-4 коротких тезиса (до 12 слов). Ничего не выдумывай сверх конспекта.")


def slides_data(name: str) -> list[dict]:
    meta = _read(ROOT / name / "lesson.json", {})
    title = meta.get("title", name)
    try:
        notes = (ROOT / name / "notes.md").read_text(encoding="utf-8")
    except OSError:
        notes = ""
    data = parse_json(ask_brain(SLIDES_SYSTEM, notes[:9000], 1800))
    out = []
    for s in data if isinstance(data, list) else []:
        if isinstance(s, dict) and s.get("title"):
            b = [str(x) for x in s.get("bullets", []) if x][:5]
            out.append({"title": str(s["title"])[:90], "bullets": b})
    if len(out) < 3:                                   # без мозга: слайды из конспекта
        out = [{"title": title, "bullets": [meta.get("subject") or "Конспект по материалам урока"]}]
        for sec in re.split(r"\n(?=## )", notes)[1:]:
            head = re.match(r"## (?:\d+\. )?(.+)", sec)
            pts = [p.strip() for p in re.findall(r"^- (.+)$", sec, re.M)]
            for i in range(0, min(len(pts), 12), 4):
                out.append({"title": (head.group(1) if head else "Главное")[:80] + (f" ({i // 4 + 1})" if i else ""),
                            "bullets": pts[i:i + 4]})
        qs = [c["q"] for c in cards(name)[:4]]
        if qs:
            out.append({"title": "Проверьте себя", "bullets": qs})
    return out


_DECK = """<!doctype html><html lang="ru"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>__TITLE__</title><style>
:root{--bg:#0f1420;--fg:#eef2fb;--mut:#9aa6c0;--ac:#6ea8ff}
@media (prefers-color-scheme:light){:root{--bg:#f6f8fc;--fg:#141a2a;--mut:#56617d;--ac:#2563eb}}
*{box-sizing:border-box}html,body{margin:0;height:100%;background:var(--bg);color:var(--fg);font-family:Segoe UI,system-ui,sans-serif}
.s{position:absolute;inset:0;display:none;flex-direction:column;justify-content:center;padding:8vh 9vw;animation:in .4s ease}
.s.on{display:flex}@keyframes in{from{opacity:0;transform:translateY(14px)}to{opacity:1;transform:none}}
h1{font-size:clamp(28px,5vw,60px);margin:0 0 4vh;color:var(--ac);line-height:1.1}
li{font-size:clamp(18px,2.6vw,32px);margin:1.4vh 0;line-height:1.35}
.n{position:fixed;right:20px;bottom:14px;color:var(--mut);font-size:14px}.h{position:fixed;left:20px;bottom:14px;color:var(--mut);font-size:14px}
</style></head><body>__SLIDES__<div class="h">← → листать · F — на весь экран</div><div class="n" id="n"></div>
<script>var s=[].slice.call(document.querySelectorAll('.s')),i=0;function g(k){i=Math.max(0,Math.min(s.length-1,k));
s.forEach(function(e,j){e.classList.toggle('on',j==i)});document.getElementById('n').textContent=(i+1)+' / '+s.length}
document.addEventListener('keydown',function(e){if(e.key=='ArrowRight'||e.key==' '||e.key=='PageDown')g(i+1);
if(e.key=='ArrowLeft'||e.key=='PageUp')g(i-1);if(e.key=='f'||e.key=='F')document.documentElement.requestFullscreen&&document.documentElement.requestFullscreen()});
document.addEventListener('click',function(e){g(e.clientX>innerWidth/2?i+1:i-1)});g(0)</script></body></html>"""


def make_slides(name: str) -> Path:
    """Слайды урока одним HTML-файлом (без интернета и библиотек): data/lessons/<урок>/slides/index.html."""
    import html as _h
    meta = _read(ROOT / name / "lesson.json", {})
    slides = slides_data(name)
    body = "".join("<section class=\"s\"><h1>%s</h1><ul>%s</ul></section>" % (
        _h.escape(s["title"]), "".join(f"<li>{_h.escape(b)}</li>" for b in s["bullets"])) for s in slides)
    path = ROOT / name / "slides" / "index.html"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(_DECK.replace("__TITLE__", _h.escape(meta.get("title", name))).replace("__SLIDES__", body), encoding="utf-8")
    return path


# ---------------------------------------------------------------------------
# автопилот: тема → видео → конспект → самопроверка → слайды, без участия человека
# ---------------------------------------------------------------------------

AUTO = {"running": False, "cancel": threading.Event(), "topic": "", "step": "", "log": [], "result": None}


def find_videos(topic: str, n: int = 8) -> list[dict]:
    apps = sys.modules.get("jarvis_plugin_apps")
    return apps.youtube_list(topic, n) if apps else []


def autopilot(topic: str, videos: int = 3, slides: bool = True, say=None) -> dict:
    """Изучает тему сам. Каждый шаг пишет в AUTO["log"]; между шагами проверяет, не сказали ли «стоп».
    say(текст) — голосовые отчёты по ходу. Возвращает итог. Ничего не нажимает на экране, только читает субтитры."""
    say = say or (lambda t: None)
    cancel = AUTO["cancel"]
    cancel.clear()
    AUTO.update(running=True, topic=topic, step="старт", log=[], result=None)
    res = {"topic": topic, "videos": [], "skipped": 0, "cards": 0, "self_test": None, "slides": "", "stopped": False}

    def note(step: str) -> None:
        AUTO["step"] = step
        AUTO["log"].append(f"{_now()[11:]} {step}")

    try:
        lesson = create(topic)
        name = lesson["folder"]
        res["lesson"] = lesson["title"]
        note("ищу видео")
        found = find_videos(topic + " лекция объяснение", 10)
        if not found:
            raise RuntimeError("Не нашёл видео по этой теме: проверьте интернет.")
        for v in found:
            if len(res["videos"]) >= videos or cancel.is_set():
                break
            note(f"читаю: {v['title'][:60]}")
            try:
                title, text = video_transcript(f"https://www.youtube.com/watch?v={v['id']}")
                if len(text) < 800:
                    res["skipped"] += 1
                    continue
                r = learn(name, text, title, "video", f"https://www.youtube.com/watch?v={v['id']}")
                if not r.get("duplicate"):
                    res["videos"].append(title)
                    res["cards"] += r["cards"]
                    say(f"Изучил видео {len(res['videos'])} из {videos}.")
            except Exception:  # noqa: BLE001 — нет субтитров или сеть мигнула: берём следующее
                res["skipped"] += 1
        if cancel.is_set():
            res["stopped"] = True
        elif not res["videos"]:
            raise RuntimeError("У найденных видео нет субтитров, учиться не по чему. Попробуйте другую формулировку темы.")
        if not res["stopped"]:
            note("проверяю себя тестом")
            res["self_test"] = self_test(name)
        if slides and not res["stopped"] and not cancel.is_set():
            note("делаю слайды")
            res["slides"] = str(make_slides(name))
        res["stopped"] = res["stopped"] or cancel.is_set()
        note("готово" if not res["stopped"] else "остановлено")
        return res
    finally:
        AUTO.update(running=False, result=res)


def autopilot_report(res: dict) -> str:
    if not res.get("videos") and not res.get("stopped"):
        return "Изучить тему не получилось."
    bits = [f"Тема «{res.get('lesson', res['topic'])}»: изучил видео {len(res['videos'])}, карточек {res['cards']}."]
    st = res.get("self_test")
    if st and st["asked"]:
        bits.append(f"Сам себя проверил: {st['right']} из {st['asked']} верно" +
                    (", ошибки добавил в карточки." if st["wrong"] else "."))
    if res.get("slides"):
        bits.append("Слайды готовы, скажите «открой слайды».")
    if res.get("stopped"):
        bits.insert(0, "Остановился по вашей команде.")
    return " ".join(bits)


# ---------------------------------------------------------------------------
# разбор глубже: Gemini объясняет урок подробнее (грамматика / IT), «объясни подробнее», «чем отличается X от Y»
# ---------------------------------------------------------------------------

DEEP_SYSTEM = (
    "Ты опытный преподаватель. По материалам урока напиши «Разбор глубже» для студента, по-русски, в Markdown. "
    "Сначала определи тип урока.\n"
    "Если это грамматика языка (например японского): для КАЖДОЙ грамматической конструкции урока — заголовок ### с "
    "конструкцией; **Форма** (как присоединяется: к какой форме глагола/прилагательного/существительного, схема); "
    "**Смысл и нюанс** (когда говорят, вежливость, оттенок); **Чем отличается от похожих** (1-3 близкие конструкции, "
    "коротко разница); **Новые примеры** — 3 НОВЫХ предложения (не из урока): оригинал (кана/кандзи), чтение в скобках, "
    "перевод; **Частые ошибки** (2-3 пункта).\n"
    "Если это IT/программирование: для каждого понятия — заголовок ###; **Суть**; **Зачем это нужно**; **Пример** — "
    "маленький пример кода в блоке ```; **Подводные камни** (2-3 пункта).\n"
    "Иначе — главные идеи урока, объяснение каждой, пример и типичные заблуждения.\n"
    "Опирайся на материалы урока; что добавляешь от себя (новые примеры, сравнения) — пиши уверенно, но не противоречь "
    "уроку. Без вступлений и без заключения.")

EXPLAIN_SYSTEM = (
    "Ты репетитор. Объясни студенту тему подробно, но для голоса: по-русски, 5-8 связных предложений, без списков, "
    "без Markdown и без кода в блоках. Опирайся на материалы урока ниже. Если в материалах этого нет, объясни из общих "
    "знаний и прямо скажи, что в уроке этого не было. Японские слова и примеры пиши японскими буквами, а рядом "
    "чтение и перевод.")
BEGINNER_SYSTEM = (
    "Ты добрый репетитор и объясняешь новичку, который видит тему впервые: по-русски, 5-7 коротких предложений, "
    "простыми словами, без терминов (а если термин нужен — сразу объясни его), с одной бытовой аналогией и одним "
    "очень простым примером. Без списков и Markdown — ответ читается голосом. Опирайся на материалы урока ниже; "
    "если в них этого нет, объясни из общих знаний и скажи, что в уроке этого не было.")
COMPARE_SYSTEM = (
    "Ты репетитор. Объясни, чем отличаются две вещи из урока: смысл, форма/как используется, когда выбрать одно, а когда "
    "другое, и по одному короткому примеру на каждое (японские примеры — японскими буквами с чтением и переводом). "
    "По-русски, 4-7 предложений, без списков и Markdown — ответ читается голосом. Опирайся на материалы урока; чего в "
    "них нет — добавь из общих знаний и скажи об этом.")


def ask_gemini(system: str, user: str, max_tokens: int = 2500) -> str:
    """Длинное объяснение: сначала Gemini (облако, только модели Gemini), при неудаче — обычный мозг."""
    try:
        import cloud
        if cloud.has("gemini"):
            text, _ = cloud.chat([{"role": "system", "content": system}, {"role": "user", "content": user}],
                                 max_tokens=max_tokens, temperature=0.4, vision=True, timeout=90)
            if text:
                return text
    except Exception:  # noqa: BLE001 — нет ключа, лимит, сеть: работает обычный мозг
        core.log.warning("study: Gemini не ответил, беру обычный мозг", exc_info=True)
    return ask_brain(system, user, max_tokens)


def _voice(text: str) -> str:
    """Ответ для голоса: без разметки и блоков кода, одной строкой."""
    text = re.sub(r"<think>.*?</think>", "", text or "", flags=re.S)
    text = re.sub(r"```.*?```", " ", text, flags=re.S)
    text = re.sub(r"[*#`_>|]+", "", text)
    text = re.sub(r"^\s*[-•]\s*", "", text, flags=re.M)
    return re.sub(r"\s*\n+\s*", " ", text).strip()


def deep_dive(name: str, src: dict | None = None) -> str:
    """«Разбор глубже» по источнику (по умолчанию — последнему) → deep.md в папке урока. Возвращает текст или ""."""
    meta = _read(ROOT / name / "lesson.json", {})
    if src is None:
        src = (meta.get("sources") or [None])[-1]
    if not src:
        return ""
    text = source_text(name, src)
    if len(text) < 40:
        return ""
    title = meta.get("title", name)
    user = (f"Урок: {title}" + (f" ({meta['subject']})" if meta.get("subject") else "") + f"\nМатериал «{src.get('label', '')}»:\n\n"
            + text[:24000])
    out = ask_gemini(DEEP_SYSTEM, user, 4000).strip()
    out = re.sub(r"<think>.*?</think>", "", out, flags=re.S).strip()
    if len(out) < 80:
        return ""
    with LOCK:
        p = ROOT / name / "deep.md"
        cur = p.read_text(encoding="utf-8") if p.exists() else f"# Разбор глубже: {title}\n"
        p.write_text(cur.rstrip() + f"\n\n## {src['id']}. {src.get('label', '')}  ({dt.date.today():%d.%m.%Y})\n\n{out}\n",
                     encoding="utf-8")
        meta = _read(ROOT / name / "lesson.json", {})
        if meta:
            meta["deep"] = sorted(set(meta.get("deep", [])) | {src["id"]})
            meta["updated"] = _now()
            _write(ROOT / name / "lesson.json", meta)
    return out


def lesson_context(name: str, topic: str = "", limit: int = 7000) -> str:
    """Материалы урока к вопросу: подходящие куски (с разбором глубже) или, без темы, конспект и разбор целиком."""
    if not name:
        return ""
    hits = retrieve(name, topic, 6) if topic else []
    if hits:
        return "\n\n".join(f"[{h['src']}] {h['text']}" for h in hits)[:limit]
    parts = []
    for fname in ("notes.md", "deep.md", "my_notes.md"):
        try:
            parts.append((ROOT / name / fname).read_text(encoding="utf-8"))
        except OSError:
            pass
    return "\n\n".join(parts)[:limit]


_NO_LESSON = "Урока по этой теме нет: объясняй из общих знаний и не упоминай урок.\n\n"


def explain(name: str, topic: str, beginner: bool = False) -> str:
    """«Объясни подробнее <тема>» / «объясни как новичку»: по материалам урока, голосом. Без мозга — кусок урока."""
    topic = (topic or "").strip()
    ctx = lesson_context(name, topic)
    title = (get(name) or {}).get("title", "") if name else ""
    user = ((f"Урок «{title}». Материалы:\n{ctx}\n\n" if ctx else _NO_LESSON)
            + (f"Объясни: {topic}" if topic else "Объясни главное из этого урока."))
    reply = _voice(ask_gemini(BEGINNER_SYSTEM if beginner else EXPLAIN_SYSTEM, user, 900))
    if reply:
        return reply
    if name and topic:
        hits = retrieve(name, topic, 2)
        if hits:
            return "Мозг сейчас недоступен, вот что есть в уроке: " + _voice(hits[0]["text"])[:500]
    if name and not topic:
        s = summary(name)
        if s:
            return "Мозг сейчас недоступен. Кратко урок: " + s
    return ""


def compare(name: str, a: str, b: str) -> str:
    """«Чем отличается X от Y»: по материалам урока (оба понятия), голосом."""
    ctx = lesson_context(name, f"{a} {b}")
    if name:
        extra = [h["text"] for h in retrieve(name, a, 2) + retrieve(name, b, 2) if h["text"] not in ctx]
        ctx = (ctx + "\n\n" + "\n\n".join(dict.fromkeys(extra)))[:8000] if extra else ctx
    user = (f"Материалы урока:\n{ctx}\n\n" if ctx else _NO_LESSON) + f"Чем отличается «{a}» от «{b}»?"
    reply = _voice(ask_gemini(COMPARE_SYSTEM, user, 800))
    if reply:
        return reply
    if name:
        ha, hb = retrieve(name, a, 1), retrieve(name, b, 1)
        if ha or hb:
            return "Мозг сейчас недоступен. В уроке: " + " ".join(_voice(h[0]["text"])[:250] for h in (ha, hb) if h)
    return ""
