"""Единый инбокс: все чаты, почта и дедлайны — в один поток по важности.

Джарвис собирает WhatsApp, Telegram, Instagram (если мост включён), почту и
домашку из Classroom, сортирует по важности и отвечает на «что важного я пропустил?».

Важность он учится у вас: «важно мама» — контакт поднимается навсегда,
«неважно промокоды» — опускается. Ключевые слова («срочно», «деньги», «экзамен»)
и близкие дедлайны добавляют вес. Настройки: data/inbox.json.
"""

from __future__ import annotations

import importlib.util
import sys
import threading
from pathlib import Path

import core
from core import Ctx, skill

FILE = core.DATA / "inbox.json"
IG_URL = "http://127.0.0.1:50780"
DEFAULTS = {"contacts": {},                    # «мама» -> 10, «промо» -> -10
            "poll_min": 10, "urgent_score": 14, "spoken": []}
_LOCK = threading.Lock()

KEYWORDS = {"срочно": 3, "urgent": 3, "важно": 2, "деньги": 2, "денег": 2, "оплат": 2, "экзамен": 2,
            "дедлайн": 2, "звонок": 1, "звони": 1, "потерял": 2, "где ты": 2, "qayerda": 2, "shoshilinch": 3}

_BASE = {"wa": 5, "tg": 5, "ig": 5, "mail": 4, "classroom": 6, "group": 1}


# ---------------------------------------------------------------------------
# Config
# ---------------------------------------------------------------------------

def _cfg() -> dict:
    data = core.load_json(FILE, {})
    for k, v in DEFAULTS.items():
        data.setdefault(k, v if not isinstance(v, list) else list(v))
    return data


def _save(data: dict) -> None:
    with _LOCK:
        core.save_json(FILE, data)


def teach(name: str, important: bool) -> None:
    data = _cfg()
    data["contacts"][name.strip().lower()] = max(8, _BASE["wa"] + 4) if important else -10
    _save(data)


def contact_weight(name: str, contacts: dict) -> int:
    n = (name or "").lower()
    for key, w in contacts.items():
        if key and (key in n or n in key):
            return int(w)
    return 0


# ---------------------------------------------------------------------------
# Scoring (pure)
# ---------------------------------------------------------------------------

def score(item: dict, contacts: dict | None = None) -> int:
    """item: {source: wa|tg|ig|mail|classroom, name, text, group?, due?} -> importance 0..30."""
    contacts = contacts if contacts is not None else _cfg()["contacts"]
    s = _BASE.get("group" if item.get("group") else item.get("source", ""), 2)
    s += contact_weight(item.get("name", ""), contacts)
    t = (item.get("text") or "").lower()
    for k, w in KEYWORDS.items():
        if k in t:
            s += w
    if item.get("source") == "classroom":
        s += 3 if item.get("due") else 0
    return max(0, min(30, s))


# ---------------------------------------------------------------------------
# Collectors (each source is optional — no source, no problem)
# ---------------------------------------------------------------------------

def _plug(name: str):
    """Another plugin's module: already loaded by the router or loaded now."""
    mod = sys.modules.get(f"jarvis_plugin_{name}")
    if mod is not None:
        return mod
    p = Path(core.PLUGINS_DIR) / f"{name}.py"
    if not p.exists():
        return None
    spec = importlib.util.spec_from_file_location(f"jarvis_plugin_{name}", p)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[f"jarvis_plugin_{name}"] = mod
    spec.loader.exec_module(mod)
    return mod


def collect() -> list[dict]:
    out: list[dict] = []

    def add(source, name, text, group=False, unread=1):
        if name and text:
            out.append({"source": source, "name": name, "text": text[:160], "group": group, "unread": unread})

    for plugin_id, source in (("whatsapp", "wa"), ("telegram", "tg")):
        try:
            plug = _plug(plugin_id)
            if plug and plug.connected():
                for c in plug.unread() if plugin_id == "whatsapp" else plug.unread_dialogs():
                    add(source, c.get("name", ""), c.get("last", ""), bool(c.get("group", c.get("is_user") is False)),
                        int(c.get("unread", 1)))
        except Exception:  # noqa: BLE001
            core.log.exception("inbox: %s failed", plugin_id)

    try:                                                        # Instagram bridge (optional)
        import requests
        r = requests.get(IG_URL + "/status", timeout=3)
        if r.ok and r.json().get("state") == "ready":
            for c in requests.get(IG_URL + "/unread", timeout=5).json():
                add("ig", c.get("name", ""), c.get("last", ""), bool(c.get("group")))
    except Exception:  # noqa: BLE001
        pass

    try:                                                        # mail
        mail = _plug("email_imap")
        if mail:
            for b in mail.check_all():
                for i in b.get("items", []):
                    add("mail", i.get("from", ""), i.get("subject", ""))
    except Exception:  # noqa: BLE001
        core.log.exception("inbox: mail failed")

    try:                                                        # classroom deadlines
        cr = _plug("classroom")
        if cr:
            for it in cr.for_day(core.now().date()):
                add("classroom", it["course"], f"{it['title']}" + (f" — {it['due']}" if it.get("due") else ""))
    except Exception:  # noqa: BLE001
        core.log.exception("inbox: classroom failed")
    return out


_SRC_NAMES = {"wa": "WhatsApp", "tg": "Telegram", "ig": "Instagram", "mail": "почта", "classroom": "учёба"}


def digest(items: list[dict] | None = None, lang: str = "ru", top: int = 6,
           contacts: dict | None = None) -> str:
    items = items if items is not None else collect()
    if not items:
        return core.pick(lang, ru="Ничего важного не накопилось.", uz="Muhim narsa yo'q.",
                         en="Nothing important has piled up.", ja="重要なものはありません。")
    contacts_cfg = contacts if contacts is not None else _cfg()["contacts"]
    ranked = sorted((i for i in items if score(i, contacts_cfg) > 0),        # «неважно» не показываем вовсе
                    key=lambda i: score(i, contacts_cfg), reverse=True)[:top]
    if not ranked:
        return core.pick(lang, ru="Ничего важного, только мелочи.", uz="Muhim narsa yo'q.",
                         en="Nothing important, only small things.", ja="重要なものはなく、些細なものだけです。")
    lines = []
    for i in ranked:
        where = _SRC_NAMES.get(i["source"], i["source"])
        if i["source"] == "classroom":
            head = core.pick(lang, ru=f"Дедлайн: {i['name']}", uz=f"Deadline: {i['name']}",
                              en=f"Deadline: {i['name']}", ja=f"締切：{i['name']}")
        else:
            head = f"{i['name']} ({where})"
        tail = f": «{i['text']}»" if i["text"] and i["source"] != "classroom" else f" — {i['text']}"
        lines.append(head + tail)
    intro = core.pick(lang, ru="Вот что накопилось по важности:", uz="Muhimlari:",
                      en="Here is what has piled up by importance:", ja="重要度順にたまっているもの：")
    return intro + " " + ". ".join(lines) + "."


# ---------------------------------------------------------------------------
# Proactive watch: a loud message interrupts, a quiet one waits for «что важного»
# ---------------------------------------------------------------------------

@core.on_start
def watch() -> None:
    import time as _t
    while True:
        _t.sleep(60 * int(_cfg()["poll_min"]))
        if core.active_profile_id() == "game":               # a game is not the moment
            continue
        try:
            items = collect()
        except Exception:  # noqa: BLE001
            continue
        cfg = _cfg()
        urgent = []
        for i in items:
            if score(i, cfg["contacts"]) >= int(cfg["urgent_score"]):
                key = f"{i['source']}:{i['name']}:{i['text'][:40]}"
                if key not in cfg["spoken"][-200:]:
                    urgent.append(i)
                    cfg["spoken"] = (cfg["spoken"] + [key])[-200:]
        if not urgent:
            continue
        _save(cfg)
        alert = "Срочное. " + ". ".join(
            f"{u['name']} ({_SRC_NAMES.get(u['source'], '')}): {u['text'][:80]}" for u in urgent[:3])
        if core.feature("message_alerts"):
            core.speak(alert, urgent=True)
        else:
            core.emit({"type": "message", "role": "jarvis", "text": "🔔 " + alert, "lang": "ru", "source": "auto"})


# ---------------------------------------------------------------------------
# Skills
# ---------------------------------------------------------------------------

@skill(
    "inbox.important",
    title={"ru": "Что важного я пропустил (все чаты и почта)", "uz": "Nima muhim xabarlar bor",
           "en": "What important things I missed (all chats and mail)", "ja": "見逃した大事なもの（全チャットとメール）"},
    patterns={"ru": [r"что (?:важного|важное)(?: я пропустил| накопилось| есть)?",
                     r"(?:проверь|прочитай) все (?:чаты|сообщения)",
                     r"единый инбокс", r"что пропустил по важности"],
              "uz": [r"qanday muhim xabar\w* (?:bor|keldi)"],
              "en": [r"what(?: s| is)? .*(?:important|missed)",
                     r"^what did i miss", r"^what(?: s| is) (?:important|up)",
                     r"(?:check|read) (?:all|my) (?:chats|messages)",
                     r"^(?:my )?unified inbox$"],
              "ja": [r"^(?:大事|重要)な?(?:こと|もの)(?:は|が)?(?:何|なに|ある|あります)?(?:ですか|かな)?\??$",
                     r"^(?:見逃|みのが)したこと(?:は|が)?(?:ある|あります)?(?:か)?\??$",
                     r"^すべてのチャットを?(?:確認|チェック)して(?:ください)?$",
                     r"^何か(?:大事|重要)な(?:こと|もの)(?:は|が)?(?:ある|あります)?(?:か)?$"]},
    examples={"ru": ["Что важного я пропустил?", "Проверь все чаты"], "uz": ["Qanday muhim xabarlar bor?"],
              "en": ["What important things did I miss?", "Check all chats"],
              "ja": ["大事なことはある？", "見逃したことは？", "すべてのチャットを確認して"]},
    priority=46,
)
def important(ctx: Ctx) -> str:
    return digest(lang=ctx.lang)


@skill(
    "inbox.teach_important",
    title={"ru": "Кто для вас важен (приоритет в инбоксе)", "uz": "Kim muhim",
           "en": "Who is important to you (inbox priority)", "ja": "誰が大事か（受信箱の優先度）"},
    patterns={"ru": [r"^(?:это )?важно[,:]? (.+)$", r"^(.+?) это важно$",
                     r"^(.+?) (?<!не )(?:важ\w*|приоритетн\w*|главн\w*)(?: для меня| мне)?$",   # «мама важна», «папа важен» — но не «не важна»
                     r"^(.+?) — (?:важн\w*|приоритет)$"],
              "uz": [r"^(.+?) muhim$"],
              "en": [r"^important[,:]? (.+)$", r"^(.+?) is (?:important|a priority|top priority)$",
                     r"^mark (.+?) as important$"],
              "ja": [r"^(?:大事|重要)(?:[：:]|\s)\s*(.+)$", r"^(.+?)(?:は|が)?(?:大事|重要)です$"]},
    examples={"ru": ["Важно мама", "Это важно: лучший друг", "Мама важна", "Папа важен"], "uz": ["Onam muhim"],
              "en": ["Important: mom", "Mom is a priority"], "ja": ["大事：ママ", "ママは大事です"]},
    priority=46,
)
def teach_important(ctx: Ctx) -> str:
    name = ctx.group(1)
    teach(name, True)
    return ctx.t(f"Понял: {name} всегда наверху сводки.", f"Tushundim: {name} har doim tepada.",
                f"Got it: {name} is always at the top of the digest.", f"分かりました：{name}は常に上部に表示されます。")


@skill(
    "inbox.teach_unimportant",
    title={"ru": "Что вас не отвлекает (низкий приоритет)", "uz": "Nima muhim emas",
           "en": "What doesn't distract you (low priority)", "ja": "邪魔しないもの（低優先度）"},
    patterns={"ru": [r"^(?:это )?неважно[,:]? (.+)$", r"^(.+?) это неважно$",
                     r"^не беспокоить[,:]? (.+)$",
                     r"^(.+?) (?:не|совсем не) (?:важн\w*|приоритетн\w*)$"],
              "uz": [r"^(.+?) muhim emas$"],
              "en": [r"^not important[,:]? (.+)$", r"^(.+?) (?:is )?not important$",
                     r"^don t(?: bother me with| distract me with)?[,:]? (.+)$", r"^ignore (.+)$"],
              "ja": [r"^(?:どうでもいい|重要じゃない|大事じゃない)(?:[：:]|\s)\s*(.+)$",
                     r"^(.+?)(?:は|が)?(?:どうでもいい|重要じゃない|大事じゃない)です$",
                     r"^(.+)は?(?:無視|むし)して(?:ください)?$"]},
    examples={"ru": ["Неважно промокоды", "Промокоды не важны"], "uz": ["Reklamalar muhim emas"],
              "en": ["Not important: promo codes", "Promo codes are not important"],
              "ja": ["重要じゃない：プロモコード", "プロモコードは大事じゃないです"]},
    priority=46,
)
def teach_unimportant(ctx: Ctx) -> str:
    name = ctx.group(1)
    teach(name, False)
    return ctx.t(f"Хорошо, {name} больше не будет вас дёргать.", f"Yaxshi, {name} bezovta qilmaydi.",
                f"Alright, {name} won't distract you anymore.", f"わかりました。{name}でもう邪魔しません。")
