"""Автопилот ответов: Джарвис отвечает за вас — вашим стилем, но с тормозами.

Режимы (голосом):
  «выключи автоответы»              off      ничего не делает (по умолчанию)
  «автоответы только черновики»     drafts   готовит ответ и показывает, но не шлёт
  «автоответы доверенным»           trusted  отвечает сам только избранным
  «включи автопилот ответов»        all      отвечает сам во всех личных чатах

Что он никогда не делает, ни в каком режиме:
  не отвечает на темы про деньги, переводы, пароли и коды (защита от мошенников),
  не отвечает в группах, по чёрному списку («не отвечай автоматически …»),
  чаще max_hour раз в час и чаще одного раза в min_gap_s секунд,
  в тихие часы, за вас в Instagram без отдельного разрешения
  («включи автопилот в инстаграме» — там неофициальный API, риск блокировки).

Каждый ответ пишется в журнал (data/autoreply.json) и показывается в окне:
«что ты отвечал за меня» — отчёт. Стиль Джарвис берёт из вашей настоящей
переписки с этим человеком и из памяти фактов.
"""

from __future__ import annotations

import datetime as dt
import importlib.util
import random
import re
import sys
import threading
import time
from pathlib import Path

import core
from core import Ctx, plural_ru, skill

FILE = core.DATA / "autoreply.json"
IG_URL = "http://127.0.0.1:50780"
_LOCK = threading.Lock()
DEFAULTS = {"mode": "drafts", "trusted": [], "never": [], "max_hour": 6, "min_gap_s": 90,
            "quiet": [23, 8], "ig_autopilot": False, "seen": {}, "log": []}

FALLBACKS = ["Хорошо", "Понял, посмотрю", "Сейчас занят, напишу чуть позже", "Ок",
             "Принял, отвечу подробно вечером", "Да, в курсе"]

# мошенники, спам и то, что нельзя доверять машине — никогда не отвечаем сами
DANGER = re.compile(
    r"деньг|перевед|перевод|перешл|парол|код (?:из )?смс|смс код|одноразов|карт[ауые]\b|номер карт|cvv|пин|pin\b|"
    r"займ|в долг|выруч|срочно деньг|otp|подтверд", re.I)


def _stems(name: str) -> set[str]:
    """«Маму», «мама», «маме» дают один ключ «мам» — падежи не мешают.

    4 буквы режем до 3, 5–6 до 4, длинные до 5: «тимур» и «тимура» дают «тиму»,
    «учитель» и «учителю» — «учите»."""
    out = set()
    for w in re.findall(r"[а-яёa-z0-9]{3,}", (name or "").lower()):
        out.add(w[:5] if len(w) > 6 else w[:4] if len(w) > 4 else w[:3] if len(w) > 3 else w)
    return out


def _hit(name: str, names: list[str]) -> bool:
    """Совпадает ли контакт со списком (по основам слов, падежи не важны)."""
    have = _stems(name)
    return any(have & _stems(n) for n in names if n)


def _plug(name: str):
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


def _state() -> dict:
    data = core.load_json(FILE, {})
    for k, v in DEFAULTS.items():
        data.setdefault(k, v if not isinstance(v, (list, dict)) else (v.copy() if isinstance(v, dict) else list(v)))
    return data


def _save(data: dict) -> None:
    with _LOCK:
        data["log"] = data["log"][-200:]
        data["seen"] = dict(list(data["seen"].items())[-500:])
        core.save_json(FILE, data)


# ---------------------------------------------------------------------------
# The decision (pure — the tests check every guard)
# ---------------------------------------------------------------------------

def in_quiet_hours(hour: int, quiet: list) -> bool:
    a, b = (quiet + [23, 8])[:2]
    return hour >= a or hour < b if a > b else a <= hour < b


def decide(mode: str, item: dict, state: dict, now: dt.datetime | None = None,
           ig_autopilot: bool = False) -> dict:
    """One incoming message -> what Jarvis does with it.

    item: {source: wa|tg|ig, name, text, group}
    -> {"action": "skip"|"draft"|"send", "reason": "..."}
    """
    now = now or core.now()
    if mode == "off":
        return {"action": "skip", "reason": "автоответы выключены"}
    if item.get("group"):
        return {"action": "skip", "reason": "группа"}
    if _hit(item.get("name") or "", [n for n in state.get("never", [])]):
        return {"action": "skip", "reason": "чёрный список"}
    if DANGER.search(item.get("text") or ""):
        return {"action": "skip", "reason": "опасная тема (деньги или пароль) — посмотрите сами"}
    if item.get("source") == "ig" and not ig_autopilot:
        return {"action": "draft", "reason": "Instagram без разрешения — только черновик"}
    sent = [dt.datetime.fromisoformat(x["at"]) for x in state.get("log", [])
            if x.get("action") == "send" and now - dt.datetime.fromisoformat(x["at"]) < dt.timedelta(hours=1)]
    if len(sent) >= int(state.get("max_hour", 6)):
        return {"action": "draft", "reason": "лимит ответов в час"}
    if state.get("_last_ts") and (now - dt.datetime.fromisoformat(state["_last_ts"])).total_seconds() \
            < int(state.get("min_gap_s", 90)):
        return {"action": "draft", "reason": "слишком часто, подожду"}
    if in_quiet_hours(now.hour, state.get("quiet", [23, 8])):
        return {"action": "skip", "reason": "тихие часы"}
    if mode == "drafts":
        return {"action": "draft", "reason": "режим черновиков"}
    if mode == "trusted":
        trusted = [t for t in state.get("trusted", [])]
        if not _hit(item.get("name") or "", trusted):
            return {"action": "draft", "reason": "контакт не в доверенных"}
    return {"action": "send", "reason": "автопилот"}


# ---------------------------------------------------------------------------
# Style: the reply is written the way the owner writes to this person
# ---------------------------------------------------------------------------

def style_prompt(item: dict, history: str, facts: list[str], stage: str = "") -> str:
    who = f"{item.get('name', '')} ({item.get('source', '')})"
    base = (f"Ты — ассистент. {item.get('name', '')} написал владельцу в {item.get('source', '')}. "
            f"Напиши ответ ЗА владельца: коротко, живо, как владелец пишет сам. "
            "Правила: одно сообщение, без подписи, без смайликов через слово; "
            "на языке входящего сообщения (русский или узбекский); "
            "если просят деньги, пароли, коды — НЕ отвечай за владельца, верни слово NO_REPLY. "
            "Ничего не выдумывай и не обещай от лица владельца того, чего нет в сообщениях.")
    if stage:
        base += f" Отношения с владельцем: {stage} — подбери тон."
    if facts:
        base += "\nФакты об владельце: " + "; ".join(f[:80] for f in facts[:4]) + "."
    if history:
        base += "\nРеальная переписка владельца с этим человеком (не повторяй её):\n" + history[-700:]
    return base


def generate(item: dict) -> str:
    """LLM answer in the owner's voice; on failure a neutral fallback."""
    facts: list[str] = []
    stage = ""
    history = ""
    try:
        plug = _plug(item["source"] if item["source"] != "wa" else "whatsapp")
        if plug:
            history = plug.read_chat(item["name"], "ru")
    except Exception:  # noqa: BLE001
        core.log.exception("autoreply: style history unavailable")
    try:
        from cognition import memory as cm, personality as cp
        facts = [f["text"] for f in cm.facts()][:4]
        stage = cp.stage()["stage"]
    except Exception:  # noqa: BLE001
        pass
    try:
        import cloud
        text = cloud.ask(style_prompt(item, history, facts, stage),
                         [{"role": "user", "content": f"{item.get('name', '')}: {item.get('text', '')}"}],
                         max_tokens=140)
        text = re.sub(r"\s+", " ", text).strip().strip('"')
        if "NO_REPLY" in text:
            return ""
        return text[:400] or random.choice(FALLBACKS)
    except Exception:  # noqa: BLE001
        core.log.exception("autoreply: cloud failed, fallback")
        return random.choice(FALLBACKS)


# ---------------------------------------------------------------------------
# Sending
# ---------------------------------------------------------------------------

def send_reply(source: str, name: str, text: str) -> str:
    """Returns the resolved contact name; raises on failure."""
    if source == "ig":
        import requests
        r = requests.post(IG_URL + "/send", json={"to": name, "text": text}, timeout=15)
        if r.status_code != 200:
            raise RuntimeError(f"instagram bridge: {r.status_code}")
        return r.json().get("name", name)
    plug = _plug("whatsapp" if source == "wa" else "telegram")
    if not plug:
        raise RuntimeError(f"{source} не подключён")
    return plug.send(name, text)


def _log_add(data: dict, item: dict, reply: str, action: str, reason: str) -> None:
    data["log"].append({"at": core.now().isoformat(timespec="seconds"), "source": item["source"],
                        "name": item.get("name", ""), "incoming": (item.get("text") or "")[:120],
                        "reply": reply[:200], "action": action, "reason": reason})
    if action == "send":
        data["_last_ts"] = core.now().isoformat(timespec="seconds")
    _save(data)


# ---------------------------------------------------------------------------
# The watch loop
# ---------------------------------------------------------------------------

def _incoming() -> list[dict]:
    """New personal messages in all connected sources."""
    out: list[dict] = []
    try:
        wa = _plug("whatsapp")
        if wa and wa.connected():
            for c in wa.unread():
                if not c.get("group"):
                    out.append({"source": "wa", "name": c.get("name", ""), "text": c.get("last", ""),
                                "group": False})
    except Exception:  # noqa: BLE001
        core.log.exception("autoreply: whatsapp failed")
    try:
        tg = _plug("telegram")
        if tg and tg.connected():
            for d in tg.unread_dialogs():
                if d.get("is_user") and not d.get("muted"):
                    out.append({"source": "tg", "name": d.get("name", ""), "text": d.get("last", ""),
                                "group": False})
    except Exception:  # noqa: BLE001
        core.log.exception("autoreply: telegram failed")
    try:
        import requests
        r = requests.get(IG_URL + "/status", timeout=3)
        if r.ok and r.json().get("state") == "ready":
            for c in requests.get(IG_URL + "/unread", timeout=5).json():
                if not c.get("group"):
                    out.append({"source": "ig", "name": c.get("name", ""), "text": c.get("last", ""),
                                "group": False})
    except Exception:  # noqa: BLE001
        pass
    return out


@core.on_start
def watch() -> None:
    while True:
        time.sleep(45)
        try:
            data = _state()
            if data["mode"] == "off":
                continue
            for item in _incoming():
                key = f"{item['source']}:{item['name']}"
                if data["seen"].get(key) == item["text"]:
                    continue
                data["seen"][key] = item["text"]
                if not (item["name"] and item["text"]):
                    _save(data)
                    continue
                verdict = decide(data["mode"], item, data, ig_autopilot=data.get("ig_autopilot", False))
                if verdict["action"] == "skip":
                    _log_add(data, item, "", "skip", verdict["reason"])
                    continue
                reply = generate(item)
                if not reply:
                    _log_add(data, item, "", "skip", "модель отказалась отвечать")
                    continue
                if verdict["action"] == "send":
                    try:
                        resolved = send_reply(item["source"], item["name"], reply)
                        _log_add(data, item, reply, "send", verdict["reason"])
                        core.emit({"type": "message", "role": "jarvis", "lang": "ru", "source": "auto",
                                   "text": f"📨 Я ответил за вас {resolved} ({item['source']}): {reply}"})
                        if core.feature("message_alerts"):
                            core.speak(f"Я ответил {resolved}: {reply}")
                    except Exception:  # noqa: BLE001
                        core.log.exception("autoreply send failed")
                        _log_add(data, item, reply, "draft", "не удалось отправить")
                else:
                    _log_add(data, item, reply, "draft", verdict["reason"])
                    core.emit({"type": "message", "role": "jarvis", "lang": "ru", "source": "auto",
                               "text": f"📝 Черновик для {item['name']} ({item['source']}): {reply}"})
        except Exception:  # noqa: BLE001
            core.log.exception("autoreply watch failed")


# ---------------------------------------------------------------------------
# Skills
# ---------------------------------------------------------------------------

def _set_mode(mode: str, ctx: Ctx) -> str:
    data = _state()
    data["mode"] = mode
    _save(data)
    what = {"off": "выключены", "drafts": "только черновики", "trusted": "только доверенным", "all": "полный автопилот"}
    what_en = {"off": "off", "drafts": "drafts only", "trusted": "trusted contacts only", "all": "full autopilot"}
    what_ja = {"off": "オフ", "drafts": "下書きのみ", "trusted": "信頼済みのみ", "all": "完全オートパイロット"}
    return ctx.t(f"Автоответы: {what[mode]}.", "Avtomatik javob: " + mode,
                 f"Auto-replies: {what_en[mode]}.", f"自動返信：{what_ja[mode]}。")


@skill(
    "autoreply.mode",
    title={"ru": "Режим автоответов", "uz": "Avtomatik javoblar rejimi"},
    patterns={"ru": [r"^включи автопилот(?: ответов)?\??$",
                     r"^автопилот(?: ответов)? (?:вкл|включ\w*)\??$",
                     r"^автопилот\w*(?: ответов)? (?:только )?черновик\w*\??$",
                     r"^автоответ\w* (?:только )?черновик\w*\??$",
                     r"^автоответ\w* доверенн\w+\??$",
                     r"^(?:выключи|отключи|останови) автоответ\w*\??$",
                     r"^(?:выключи|отключи) автопилот\??$",
                     r"^автоответ\w* статус\??$"],
              "uz": [r"avto ?javob\w* (?:yoq|ochir)"],
              "en": [r"^turn on (?:the )?autopilot(?: replies)?\??$",
                     r"^autopilot (?:on|engage)\??$",
                     r"^(?:auto ?replies?|autopilot)(?: replies?)? drafts only\??$",
                     r"^auto ?replies? (?:for )?trusted(?: contacts)? only\??$",
                     r"^turn off (?:the )?(?:autopilot|auto ?replies?)\??$",
                     r"^auto ?replies? status\??$"],
              "ja": [r"^オートパイロットを?(?:つけて|入れて|オンにして)(?:ください)?$",
                     r"^自動返信を?(?:つけて|オンにして)(?:ください)?$",
                     r"^(?:自動返信|オートパイロット)は?(?:下書き|下書きだけ|ドラフトだけ)に(?:して)?(?:ください)?$",
                     r"^自動返信を?(?:切って|止めて|オフにして)(?:ください)?$",
                     r"^自動返信(?:の)?(?:状態|ステータス)(?:は)?(?:教えて)?$"]},
    examples={"ru": ["Включи автопилот ответов", "Автоответы только черновики", "Автопилот черновики"], "uz": ["Avto javoblarni yoq"],
              "en": ["Turn on the autopilot", "Auto replies drafts only"], "ja": ["オートパイロットをつけて", "自動返信は下書きだけにして"]},
    priority=46,
)
def mode_skill(ctx: Ctx) -> str:
    if re.search(r"выключ|отключ|останов|ochir|turn off|切って|止めて|オフに", ctx.norm):
        return _set_mode("off", ctx)
    if re.search(r"черновик|drafts|下書き|ドラフト", ctx.norm):
        return _set_mode("drafts", ctx)
    if re.search(r"доверен|trusted|信頼済", ctx.norm):
        return _set_mode("trusted", ctx)
    return _set_mode("all", ctx)


@skill(
    "autoreply.trust",
    title={"ru": "Доверенные для автоответов", "uz": "Ishonchli kontaktlar"},
    patterns={"ru": [r"(?:добавь|запиши|включи) (.+?) в (?:доверенн\w*|автоответ\w*)",
                     r"доверенный автоответ для (.+?)$",
                     r"(?:удали|убери) (.+?) из (?:доверенн\w*|автоответ\w*)"],
              "uz": [r"(.+?)ni ishonchli (?:qil|qosh)"]},
    examples={"ru": ["Добавь маму в доверенные", "Убери папу из доверенных"], "uz": ["Onamni ishonchli qil"]},
    priority=46,
)
def trust_skill(ctx: Ctx) -> str:
    name = ctx.group(1)
    data = _state()
    if re.search(r"удали|убери", ctx.norm):
        data["trusted"] = [t for t in data["trusted"] if not _hit(t, [name])]
        _save(data)
        return ctx.t(f"Убрал {name} из доверенных.", f"{name}ni olib tashladim.")
    if not any(_hit(name, [t]) for t in data["trusted"]):
        data["trusted"].append(name)
        _save(data)
    return ctx.t(f"Готово: {name} — доверенный контакт, отвечаю сам.",
                 f"{name} ishonchli: o'zim javob beraman.")


@skill(
    "autoreply.never",
    title={"ru": "Не отвечать автоматически контакту", "uz": "Bu kishiga avto javob yo'q"},
    patterns={"ru": [r"не отвеча\w* автомат\w* (\w+(?: \w+)?)",
                     r"автоответ\w* (?:для )?(\w+(?: \w+)?) (?:выключ|не надо|нельзя)"],
              "uz": [r"(\w+) ga avto javob (?:kerak emas|yoq)"]},
    examples={"ru": ["Не отвечай автоматически учителю"], "uz": ["O'qituvchiga avto javob yo'q"]},
    priority=46,
)
def never_skill(ctx: Ctx) -> str:
    name = ctx.group(1)
    data = _state()
    if name not in data["never"]:
        data["never"].append(name)
        _save(data)
    return ctx.t(f"Понял: {name} я сам не отвечаю, только черновик покажу.", f"{name} uchun faqat qoralama.")


@skill(
    "autoreply.ig",
    title={"ru": "Автопилот в Инстаграме (отдельное разрешение)", "uz": "Instagramda avtopilot"},
    patterns={"ru": [r"^(?:включи|разреши) автопилот в инстаграм\w*\??$",
                     r"^инстаграм автоответ\w* (?:вкл|можно)\??$",
                     r"^автопилот в инстаграм\w*(?: вкл\w*)?\??$"],
              "uz": [r"instagramda avtopilot (?:yoq|ruxsat)"]},
    examples={"ru": ["Включи автопилот в инстаграме"]},
    priority=3,          # конкретнее, чем autoreply.mode: проверяемся раньше
)
def ig_skill(ctx: Ctx) -> str:
    data = _state()
    data["ig_autopilot"] = True
    _save(data)
    return ("Разрешил. Помните: Instagram не имеет официальных сообщений для ботов, это неофициальный мост — "
            "есть риск блокировки аккаунта. Проверяйте журнал: «что ты отвечал за меня».")


@skill(
    "autoreply.report",
    title={"ru": "Что Джарвис отвечал за меня", "uz": "Nimalarga javob berdim"},
    patterns={"ru": [r"что ты отвечал за меня", r"отчёт по автоответ\w*", r"что ты отвечал"],
              "uz": [r"nimalarga javob berding"],
              "en": [r"what did you (?:reply|answer) for me", r"(?:autopilot|auto ?replies?) (?:report|log)",
                     r"^show (?:me )?(?:your )?replies$"],
              "ja": [r"^私の代わりに何と(?:答えた|返信した)(?:か)?(?:教えて)?$",
                     r"^(?:オートパイロット|自動返信)の?(?:記録|ログ|レポート)を?(?:教えて|見せて)(?:ください)?$"]},
    examples={"ru": ["Что ты отвечал за меня?"], "uz": ["Nimalarga javob berding?"],
              "en": ["What did you reply for me?"], "ja": ["私の代わりに何と答えた？"]},
    priority=46,
)
def report_skill(ctx: Ctx) -> str:
    data = _state()
    log = [x for x in data["log"][-120:] if x["action"] != "skip"]
    if not log:
        return ctx.t("Пока ничего не отвечал.", "Hozircha javob bermadim.",
                     "I haven't replied to anything yet.", "まだ何も返信していません。")
    mode_word = {"send": "ответил", "draft": "черновик"}
    lines = [f"{x['at'][11:16]} {x['name']}: «{x['reply'][:60]}» ({mode_word.get(x['action'], x['action'])})"
             for x in log[-5:]]
    total = len([x for x in data["log"] if x["action"] == "send"])
    return (ctx.t(f"За всё время отправил {total} ", f"Jami {total} ",
                  f"Sent {total} in total: ", f"これまでに{total}件送信しました。") +
            plural_ru(total, "ответ", "ответа", "ответов") + ". " + ". ".join(lines) + ".")
