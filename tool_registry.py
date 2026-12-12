"""Реестр инструментов (Jarvis 2.0, этап 2): паспорт каждого навыка поверх core.SKILLS, без переписывания плагинов.

Паспорт (Manifest) — то, что нужно планировщику и агенту, чтобы выбирать и выполнять безопасно:
  name, title, module, examples, params (именованные группы шаблонов), priority;
  risk        — R0 чтение · R1 обратимое действие · R2 локальное изменение / удаление / питание ПК ·
                R3 внешнее действие (сообщение, отправка, git push, автоответы) · R4 запрещено;
  verify      — как узнать результат: "nova" (ядро Nova проверяет мир), "answer" (ответ и есть результат),
                "post" (verifiers.py: состояние до/после — окна, звук, ответ ТВ), "none" (проверить нечем: unknown);
  confirms    — навык сам спрашивает «да» перед действием (ask_confirm в коде навыка).

Уровни заданы явными списками по реальным навыкам (выгрузка 08.12.2026, 396 шт.). Навык, которого нет в списках,
получает R1 — «обычное обратимое действие»; так новый плагин не станет ни «чтением», ни «внешним» по ошибке.

search(text, k) — короткий список подходящих навыков для модели вместо всех сотен (по словам названия и примеров).
match(text) — какой навык поймает фразу (без выполнения), чтобы проверить риск до действия.
"""
from __future__ import annotations

import inspect
import re
import threading
from dataclasses import dataclass, field

R0, R1, R2, R3, R4 = "R0", "R1", "R2", "R3", "R4"
RISKS = (R0, R1, R2, R3, R4)

# --- R0: только читает / отвечает. Ответ навыка и есть результат. -------------------------------------------------
READ = {
    "activity.summary", "alias.list", "app.list", "apps.list", "archive.errors", "autoreply.report",
    "basics.calc", "basics.date", "basics.help", "basics.time",
    "batch2.activity", "batch2.disk", "batch2.messages", "batch2.plan", "batch2.remember_recall", "batch2.system",
    "batch3.convert", "batch3.internet", "batch3.public_ip", "batch3.weekend",
    "brain.which", "briefing.report", "browser.which", "calendar.day", "classroom.today", "classroom.week",
    "claude.answer", "claude.show", "clip.history", "cloud.status", "corrections.list", "creator.script", "creator.trends",
    "dayplan.list", "desktop.convert", "desktop.translate_phrase", "docs.search", "docs.summary", "email.unread",
    "everyday.here", "everyday.network", "everyday.thanks", "folders.list", "game.key_list", "games.genre", "games.list",
    "games.top", "goals.limit_list", "goals.list", "goals.repeat_list", "greeting.hello", "health.check",
    "inbox.important", "jarvis.stats", "langs.list", "langs.status", "learning.aliases", "learning.metrics", "link.list",
    "llm.advice", "llm.chat", "memory.facts", "memory.recall", "modes.action_list", "modes.features", "modes.list",
    "modes.whoami", "more.choose", "more.clipboard", "more.coin", "more.days_to_new_year", "more.euro", "more.holiday",
    "more.ip", "more.memory", "more.news", "more.notes_list", "more.rain", "more.random_number", "more.until_day_end",
    "more.wifi_bt", "notes.read", "notes.recall", "notes.search", "office.docx_read", "office.xlsx_read",
    "office.xlsx_sum", "packs.list", "pc.about", "pc.analyze", "pc.disk_usage", "personality.stage",
    "pro.clip_fix", "pro.clip_summary", "pro.clip_translate", "pro.doctor", "pro.japanese", "pro.web_answer",
    "rec.list", "recorder.list", "reminders.list", "setup.check", "shield.locate", "shield.ports", "shield.vpn_status",
    "study.ask", "study.capture_status", "study.compare", "study.deep", "study.explain", "study.list", "study.now",
    "study.progress", "study.recall", "study.stats", "study.summary", "system.battery", "tasks.day", "tasks.find",
    "tasks.list", "tasks.overdue", "tasks.week", "telegram.chat", "telegram.unread", "v3.persona_status", "v3.rates",
    "video.explain", "video.list", "vision.look", "voice_id.status", "weather.now", "wellbeing.status",
    "whatsapp.chat", "whatsapp.unread", "youtube.comments", "youtube.stats",
    "memory.overview", "memory.where", "memory.conflicts", "tasks.burning", "tasks.priority", "tasks.all_due",
    "tasks.source", "workspace.overview", "capability.list", "capability.show", "orchestrator.status", "orchestrator.spend", "executive.projects", "executive.report", "comms.suggestions", "comms.status", "privacy.show", "privacy.history", "browser.automation_status", "autonomy.status", "connect.status", "connect.live_check", "connect.howto", "finance.payback", "finance.roi", "finance.compound", "finance.loan", "autonomy.report", "approvals.list", "approvals.show", "jarvis3.mail_triage", "jarvis3.attention", "jarvis3.weekly", "jarvis3.audit",
}

# --- R2: меняет или удаляет данные на ноутбуке, питание и системные настройки -------------------------------------
LOCAL_CHANGE = {
    "activity.forget", "alias.delete", "batch3.make_folder", "classroom.done", "clip.clear", "corrections.forget",
    "goals.delete", "learning.forget_alias", "link.delete", "more.recycle", "more.shutdown_later", "more.sleep",
    "multi.clipclear", "multi.shutdown_timer", "notes.clear", "notes.delete", "office.docx_heading", "office.docx_new",
    "office.docx_write", "office.xlsx_new", "office.xlsx_row", "office.xlsx_row_check", "packs.install", "pc.optimize", "pc.optimize_undo",
    "pro.kill", "rec.delete", "setup.fix", "shield.block", "shield.unblock", "shield.vpn_switch", "study.delete",
    "study.rename", "system.shutdown", "system.sleep", "tasks.clear", "tasks.delete", "voice_id.forget",
    "memory.fix", "memory.forget_fact", "memory.forget_about", "memory.dedup", "memory.retention", "executive.project_add", "executive.task_add", "executive.task_done", "executive.task_block", "comms.sync", "comms.accept", "comms.dismiss", "privacy.deny_app", "privacy.allow_app", "privacy.deny_word", "privacy.cloud", "privacy.mode", "privacy.clear", "autonomy.create", "autonomy.plan", "autonomy.run", "autonomy.done_step", "autonomy.skip_step", "autonomy.stop", "autonomy.pause", "autonomy.pause_all", "jarvis3.goal", "jarvis3.attach", "capability.install", "capability.rollback",
}

# --- R3: действие наружу — уходит другим людям или в чужой сервис от имени владельца --------------------------------
EXTERNAL = {
    "messaging.send", "creator.send_tg", "pro.git", "app.submit", "app.dictate", "tg.dictate",
    "autoreply.mode", "autoreply.ig", "autoreply.trust", "cloud.connect", "cloud.sync",
    "study.solve",          # открытый вопрос владельцу: оценочный тест = R4; пока — только с «да» владельца
    "workspace.send_draft", # письмо уходит только после «да» (ask_confirm внутри workspaces.send_draft)
    "approvals.approve",    # выполняет одобренное внешнее действие; сам Джарвис (процесс, агент) вызвать не может
}

# Навыки, которые спрашивают «да» не в своём теле, а в вызываемой функции другого модуля.
CONFIRMS = {"workspace.send_draft", "capability.install", "memory.forget_fact", "memory.forget_about", "memory.dedup", "memory.retention", "comms.accept", "privacy.clear"}

FORBIDDEN: set[str] = set()   # R4 ловится по смыслу фразы (intent_engine.FORBIDDEN), а не по имени навыка

NOVA = {"apps.open", "apps.open_turn_on", "apps.close", "system.volume_up", "system.volume_down", "system.mute",
        "desktop.volume_level", "music.artist", "reminders.timer", "reminders.in", "more.timer", "more.louder_max"}


@dataclass
class Manifest:
    name: str
    title: str
    module: str
    examples: list[str]
    params: list[str]
    priority: int
    risk: str
    verify: str
    confirms: bool
    reversible: bool = True
    words: set[str] = field(default_factory=set, repr=False)

    def to_dict(self) -> dict:
        return {k: v for k, v in self.__dict__.items() if k != "words"}


def risk_of(name: str) -> str:
    if name in FORBIDDEN:
        return R4
    if name in EXTERNAL:
        return R3
    if name in LOCAL_CHANGE:
        return R2
    if name in READ:
        return R0
    return R1


def verify_of(name: str) -> str:
    if name in NOVA:
        return "nova"
    if name in READ:
        return "answer"
    import verifiers
    if name in verifiers.VERIFIERS:
        return "post"
    return "none"


_WORD = re.compile(r"[a-zа-яё0-9]+", re.I)
_STOP = {"или", "и", "в", "на", "по", "до", "из", "за", "что", "как", "мой", "мои", "моя", "это", "для", "с", "со", "от",
         "не", "а", "же", "ли", "то", "тот", "про", "при", "без", "у", "о", "об", "к", "ко", "сказать", "джарвис"}


def stems(text: str) -> set[str]:
    """Грубые основы слов: первые 5 букв («телевизор», «телевизоре» → «телев»)."""
    return {w.lower()[:5] for w in _WORD.findall(text or "") if len(w) > 1 and w.lower() not in _STOP}


_lock = threading.Lock()
_CACHE: dict = {"n": -1, "ids": (), "items": {}}


def _confirms(handler, name: str = "") -> bool:
    if name in CONFIRMS:
        return True
    try:
        return "ask_confirm" in inspect.getsource(handler)
    except (OSError, TypeError):
        return False


def manifests() -> dict[str, Manifest]:
    """Паспорта всех загруженных навыков (пересчитываются, если плагины перезагрузили)."""
    import core
    ids = tuple(id(s) for s in core.SKILLS)
    with _lock:
        if _CACHE["ids"] == ids:
            return _CACHE["items"]
        items: dict[str, Manifest] = {}
        for s in core.SKILLS:
            if s.name in items:
                continue
            params = sorted({g for pats in s.patterns.values() for p in pats for g in getattr(p, "groupindex", {})})
            title = s.title.get("ru") or s.title.get("uz") or s.name
            ex = list(s.examples.get("ru", []))
            risk = risk_of(s.name)
            items[s.name] = Manifest(s.name, title, s.module, ex, params, s.priority, risk, verify_of(s.name),
                                     _confirms(s.handler, s.name), reversible=risk in (R0, R1),
                                     words=stems(title + " " + " ".join(ex)))
        _CACHE.update(ids=ids, items=items)
        return items


def get(name: str) -> Manifest | None:
    return manifests().get(name or "")


def candidates(text: str, lang: str = "ru") -> list[Manifest]:
    """Навыки, которые core.route попробует на этой фразе, по порядку (без выполнения): условные навыки
    (core.PASS_ON_SKILLS — «отправь» в поле, ответ на вопрос музыки) и первый обычный, который её точно возьмёт."""
    import core
    norm = core.normalize(text or "", lang)
    out = []
    for s in core.SKILLS:
        if any(p.search(norm) for p in s.patterns.get(lang, [])):
            m = get(s.name)
            if m and m not in out:
                out.append(m)
            if s.name not in core.PASS_ON_SKILLS:
                break
    return out


def match(text: str, lang: str = "ru") -> Manifest | None:
    """Навык, который возьмёт фразу (первый обычный из candidates)."""
    import core
    c = [m for m in candidates(text, lang) if m.name not in core.PASS_ON_SKILLS]
    return c[0] if c else None


def risk_for(text: str, lang: str = "ru") -> tuple[str, Manifest | None]:
    """Самый высокий риск среди навыков, которые могут взять фразу, и сам этот навык. Условный навык считается так,
    будто сработает: «отправь» после диктовки — это отправка, даже если обычно фразу берёт другой навык."""
    worst, who = R0, None
    for m in candidates(text, lang):
        if RISKS.index(m.risk) >= RISKS.index(worst):
            worst, who = m.risk, m
    return worst, who


def search(text: str, k: int = 40) -> list[Manifest]:
    """Навыки, подходящие к просьбе: больше общих слов — выше; при равенстве — по приоритету навыка."""
    want = stems(text)
    scored = []
    for m in manifests().values():
        if m.name.startswith(("llm.", "dev.", "test")) or not m.examples:
            continue
        score = len(want & m.words)
        if score:
            scored.append((-score, m.priority, m.name, m))
    scored.sort(key=lambda x: x[:3])
    return [x[3] for x in scored[:k]]


def stats() -> dict:
    ms = manifests().values()
    out = {r: 0 for r in RISKS}
    for m in ms:
        out[m.risk] += 1
    out["confirms"] = sum(1 for m in ms if m.confirms)
    out["verified_by_nova"] = sum(1 for m in ms if m.verify == "nova")
    out["verified_by_post"] = sum(1 for m in ms if m.verify == "post")
    out["total"] = len(manifests())
    return out
