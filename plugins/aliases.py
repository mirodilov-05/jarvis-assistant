"""Your own words for any command, and folders for your commands.

«Когда я говорю погнали, делай включи режим игры» — «погнали» now runs «включи режим игры».
«Какие у меня алиасы» · «удали алиас погнали» · «положи команду вечер дома в папку дом» · «какие команды в папке дом».
Aliases and chain folders are edited in the window too: Команды → Алиасы / Цепочки.

Links with names, made in the chat (text or voice):
«Когда я говорю универ задачи, открывай https://classroom.google.com/h/st» · «Запомни ссылку почта https://mail.google.com» ·
«Когда я говорю вечер, делай включи музыку потом выключи свет» (a command with «потом» is a chain).
Then «универ задачи» (or «открой универ задачи») opens the page. «Мои ссылки» · «удали ссылку универ задачи».
"""
from __future__ import annotations

import re
import sys
import uuid
import webbrowser

import core
from core import Ctx, skill

FILE = core.DATA / "aliases.json"     # [{"id", "phrase", "command", "folder"}]
_busy: dict = {"on": False}


def _norm(text: str) -> str:
    t = core.normalize(text, "ru").strip(" .!?,")
    return re.sub(r"^(?:эй |хей )?(?:джарвис|jarvis)\s+", "", t)


def load() -> list[dict]:
    return core.load_json(FILE, []) or []


def save(items: list[dict]) -> None:
    with core.file_lock:
        core.save_json(FILE, items)
    core.emit({"type": "macros"})


URL_RE = re.compile(r"(?:https?://|www\.)[^\s«»\"<>]+|\b[\w-]+(?:\.[\w-]+)*\.(?:com|ru|uz|org|net|io|edu|app|ai|me|tv|gg|dev|co|info|by|kz)(?:/[^\s«»\"<>]*)?", re.I)
_OPEN_VERB = re.compile(r"^(?:открой|открыть|открывай|открывать|запусти|зайди на|зайди в|перейди на|покажи)\s+(?:мне\s+)?(?:сайт |ссылку |страницу )?", re.I)
_CHAIN = re.compile(r"\s+(?:и потом|а потом|потом|затем|и затем|после этого)\s+", re.I)


def extract_url(text: str) -> str:
    """The first web address in the text, as typed (the router lowercases and strips punctuation, so this is read from the raw text)."""
    m = URL_RE.search(text or "")
    if not m:
        return ""
    u = m.group(0).rstrip(".,;)!?")
    return u if "://" in u else "https://" + u


def upsert(phrase: str, command: str, folder: str = "", aid: str = "") -> dict:
    phrase, command = phrase.strip(), command.strip()
    url = extract_url(command)
    only_link = bool(url) and not _CHAIN.search(command) and len(_OPEN_VERB.sub("", command).strip().split()) == 1
    items = [a for a in load() if a["id"] != aid and _norm(a["phrase"]) != _norm(phrase)]
    item = {"id": aid or uuid.uuid4().hex[:6], "phrase": phrase, "command": command, "folder": folder.strip()}
    if only_link:
        item["url"] = url
    save(items + [item])
    return item


def find(text: str) -> dict | None:
    n = _norm(text)
    items = load()
    hit = next((a for a in items if _norm(a["phrase"]) == n), None)
    if hit:
        return hit
    n2 = _norm(_OPEN_VERB.sub("", n))               # «открой универ задачи» = «универ задачи»
    return next((a for a in items if a.get("url") and _norm(a["phrase"]) == n2), None) if n2 != n else None


def _open(url: str) -> bool:
    try:
        return bool(webbrowser.open(url))
    except Exception:  # noqa: BLE001
        return False


def _run(a: dict, lang: str, source: str) -> str:
    if a.get("url"):
        return f"Открываю {a['phrase']}." if _open(a["url"]) else f"Не получилось открыть {a['url']}."
    parts = [p.strip() for p in _CHAIN.split(a["command"]) if p.strip()]
    teach = sys.modules.get("jarvis_plugin_teach")
    if teach and len(parts) > 1:              # цепочка: каждый шаг с проверкой, останов на первом провале
        return teach.run_chain(parts, lang, source, a["phrase"])
    outs = [core.route(p, lang, source, core.CONFIG) or "" for p in parts]
    return " ".join(o for o in outs if o)


def _intercept(text: str, lang: str, source: str):
    if _busy["on"]:
        return None
    a = find(text)
    if not a or (not a.get("url") and _norm(a["command"]) == _norm(text)):
        return None
    _busy["on"] = True                        # an alias never leads to another alias in a loop
    try:
        core.log.info("Alias %r -> %r", a["phrase"], a.get("url") or a["command"])
        return _run(a, lang, source)
    finally:
        _busy["on"] = False


core.INTERCEPTS.append(_intercept)


@skill("alias.add", title={"ru": "Своё слово для любой команды (алиас)"},
       patterns={"ru": [r"^(?:джарвис )?когда я (?:говорю|скажу) (?P<a>.+?),? (?:делай|выполняй|запускай|это значит|значит) (?P<c>.+)$",
                        r"^(?:джарвис )?(?:сделай алиас|алиас|назови команду) (?P<c2>.+?) (?:словом|как|алиасом) (?P<a2>.+)$"]},
       examples={"ru": ["Когда я говорю погнали делай включи режим игры", "Назови команду включи режим игры словом погнали"]},
       priority=3)
def alias_add(ctx: Ctx) -> str:
    g = ctx.match.groupdict()
    phrase, command = (g.get("a") or g.get("a2") or "").strip(), (g.get("c") or g.get("c2") or "").strip()
    if not phrase or not command:
        return "Скажите так: «когда я говорю погнали, делай включи режим игры»."
    upsert(phrase, command)
    return f"Запомнил: «{phrase}» — это «{command}»."


_NAME = r"[«\"]?(?P<n>.+?)[»\"]?"
_LINK_FORMS = [
    re.compile(r"^(?:джарвис[, ]+)?когда я (?:говорю|скажу|пишу|напишу)\s+" + _NAME + r"\s*[,:\-–—]?\s+(?:открывай|открой|открывать|запускай|запусти|заходи (?:на|в)|переходи (?:на|в)|веди (?:меня )?на|иди (?:на|в)|покажи|это)\s*(?:сайт|ссылку|страницу)?\s*§$", re.I),
    re.compile(r"^(?:джарвис[, ]+)?(?:запомни|сохрани|добавь|создай)\s+(?:мне\s+)?(?:ссылку|сайт|закладку|страницу|команду)\s+" + _NAME + r"\s*(?:[:=\-–—]|это|на)?\s*§$", re.I),
    re.compile(r"^(?:джарвис[, ]+)?(?:по команде|на команду|команда|команду|пусть)\s+" + _NAME + r"\s*[,:\-–—]?\s*(?:открывай|открывать|открывает|открой|запускай)\s*(?:сайт|ссылку|страницу)?\s*§$", re.I),
]


def parse_link(text: str):
    """(name, url) from «когда я говорю универ задачи, открывай https://…», «запомни ссылку почта https://…» and the like; None otherwise."""
    url = URL_RE.search(text or "")
    if not url:
        return None
    marked = (text[:url.start()] + "§" + text[url.end():]).strip()
    marked = re.sub(r"\s+", " ", marked).rstrip(".!?, ")
    for form in _LINK_FORMS:
        m = form.match(marked)
        if m and m.group("n").strip():
            return m.group("n").strip(" ,.:«»\""), extract_url(url.group(0))
    return None


@skill("link.add", title={"ru": "Сохранить ссылку под своим названием (открывать по слову)"},
       patterns={"ru": [r"^(?:джарвис )?когда я (?:говорю|скажу|пишу|напишу) .+ (?:открывай|открой|открывать|запускай|запусти|заходи|переходи|веди|иди|покажи) .+$",
                        r"^(?:джарвис )?(?:запомни|сохрани|добавь|создай) (?:мне )?(?:ссылку|сайт|закладку|страницу) (?=.*\b(?:https|http|www|com|ru|uz|org|net|edu|io)\b).+$",
                        r"^(?:джарвис )?(?:по команде|на команду|команда|команду|пусть) .+ (?:открывай|открывать|открывает|открой|запускай) .+$"]},
       examples={"ru": ["Когда я говорю универ задачи, открывай https://classroom.google.com/h/st", "Запомни ссылку почта https://mail.google.com"]},
       priority=1)
def link_add(ctx: Ctx) -> str:
    got = parse_link(ctx.text)
    if not got:
        m = re.match(r"^(?:джарвис )?когда я (?:говорю|скажу|пишу|напишу) (?P<a>.+?),? (?:открывай|открой|открывать|запускай|запусти|заходи на|заходи в|покажи) (?P<c>.+)$", ctx.norm)
        if m and not extract_url(ctx.text):                      # no address: an ordinary own word for «открой …»
            upsert(m.group("a"), "открой " + m.group("c"))
            return f"Запомнил: «{m.group('a')}» — это «открой {m.group('c')}»."
        return "Скажите так: «когда я говорю универ задачи, открывай https://адрес» (адрес лучше написать в чате)."
    name, url = got
    upsert(name, f"открыть {url}")
    return f"Запомнил: скажете «{name}», и я открою {url}."


@skill("link.list", title={"ru": "Мои ссылки"},
       patterns={"ru": [r"^(?:джарвис )?(?:(?:какие|покажи|список) (?:у меня |мои )?|мои |у меня )(?:ссылки|закладки|сохран[её]нные ссылки)$"]},
       examples={"ru": ["Мои ссылки"]}, priority=1)
def link_list(ctx: Ctx) -> str:
    links = [a for a in load() if a.get("url")]
    if not links:
        return "Ссылок пока нет. Напишите: «когда я говорю универ задачи, открывай https://адрес»."
    return "Ссылки: " + "; ".join(f"«{a['phrase']}» — {a['url']}" for a in links[:10]) + "."


@skill("link.delete", title={"ru": "Удалить ссылку"},
       patterns={"ru": [r"^(?:джарвис )?(?:удали|убери|забудь) (?:ссылку|закладку) (?P<a>.+)$"]},
       examples={"ru": ["Удали ссылку универ задачи"]}, priority=1)
def link_delete(ctx: Ctx) -> str:
    a = find(ctx.match.group("a"))
    if not a or not a.get("url"):
        return f"Нет ссылки «{ctx.match.group('a')}»."
    save([x for x in load() if x["id"] != a["id"]])
    return f"Ссылка «{a['phrase']}» удалена."


@skill("alias.list", title={"ru": "Мои алиасы"},
       patterns={"ru": [r"^(?:джарвис )?(?:какие|покажи|список) (?:у меня |мои )?(?:алиас\w*|свои слова|сокращени\w*)$"]},
       examples={"ru": ["Какие у меня алиасы"]}, priority=3)
def alias_list(ctx: Ctx) -> str:
    items = load()
    if not items:
        return "Алиасов пока нет. Скажите «когда я говорю погнали, делай включи режим игры»."
    return "Алиасы: " + "; ".join(f"«{a['phrase']}» — {a['command']}" for a in items[:10]) + "."


@skill("alias.delete", title={"ru": "Удалить алиас"},
       patterns={"ru": [r"^(?:джарвис )?(?:удали|убери|забудь) (?:алиас|сокращение|слово) (?P<a>.+)$"]},
       examples={"ru": ["Удали алиас погнали"]}, priority=3)
def alias_delete(ctx: Ctx) -> str:
    a = find(ctx.match.group("a"))
    if not a:
        return f"Нет алиаса «{ctx.match.group('a')}»."
    save([x for x in load() if x["id"] != a["id"]])
    return f"Алиас «{a['phrase']}» удалён."


def _macros():
    return sys.modules.get("jarvis_plugin_macros")


@skill("folders.put", title={"ru": "Положить команду в папку"},
       patterns={"ru": [r"^(?:джарвис )?(?:положи|перенеси|добавь|убери) (?:команду|цепочку|алиас) (?P<c>.+?) в папку (?P<f>.+)$"]},
       examples={"ru": ["Положи команду вечер дома в папку дом"]}, priority=3)
def folders_put(ctx: Ctx) -> str:
    name, folder = ctx.match.group("c").strip(), ctx.match.group("f").strip()
    m = _macros()
    for item in (m.load() if m else []):
        if _norm(item["phrase"]) == _norm(name):
            m.upsert({**item, "folder": folder})
            return f"Цепочка «{item['phrase']}» теперь в папке «{folder}»."
    a = find(name)
    if a:
        upsert(a["phrase"], a["command"], folder, a["id"])
        return f"Алиас «{a['phrase']}» теперь в папке «{folder}»."
    return f"Не нашёл команду «{name}». Свои команды создаются в окне: Команды."


@skill("folders.list", title={"ru": "Мои папки команд"},
       patterns={"ru": [r"^(?:джарвис )?(?:какие (?:у меня )?папки команд|мои папки команд|что в папке (?P<f>.+)|какие команды в папке (?P<f2>.+))$"]},
       examples={"ru": ["Какие команды в папке дом", "Мои папки команд"]}, priority=1)
def folders_list(ctx: Ctx) -> str:
    want = (ctx.match.groupdict().get("f") or ctx.match.groupdict().get("f2") or "").strip().lower()
    m = _macros()
    every = [(x.get("folder", ""), x["phrase"]) for x in (m.load() if m else [])] + [(a.get("folder", ""), a["phrase"]) for a in load()]
    if want:
        inside = [p for f, p in every if f.lower() == want]
        return (f"В папке «{want}»: " + ", ".join(f"«{p}»" for p in inside) + ".") if inside else f"Папка «{want}» пустая."
    folders = sorted({f for f, _ in every if f})
    return ("Папки: " + ", ".join(folders) + ".") if folders else "Папок пока нет. Скажите «положи команду … в папку …»."


@core.api_route("GET", "/api/aliases")
async def api_aliases(_r):
    from aiohttp import web
    return web.json_response({"items": load()})


@core.api_route("POST", "/api/aliases")
async def api_alias_save(r):
    from aiohttp import web
    b = await r.json()
    if not str(b.get("phrase", "")).strip() or not str(b.get("command", "")).strip():
        raise web.HTTPBadRequest(text="нужны фраза и команда")
    return web.json_response(upsert(str(b["phrase"]), str(b["command"]), str(b.get("folder", "")), str(b.get("id", ""))))


@core.api_route("DELETE", "/api/aliases/{id}")
async def api_alias_delete(r):
    from aiohttp import web
    save([a for a in load() if a["id"] != r.match_info["id"]])
    return web.json_response({"ok": True})


core._LONG_OK.update({"alias.add", "alias.delete", "folders.put", "folders.list", "link.add", "link.list", "link.delete"})
