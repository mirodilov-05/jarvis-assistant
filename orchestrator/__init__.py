"""Оркестратор нескольких ИИ (Jarvis 2.0, фаза 3): Claude, GPT, Gemini, DeepSeek как одна система.

Не «спросить четырёх и взять большинство», а:
  1. classify — тип задачи и нужные компетенции;
  2. выбор агентов по ролям (architect=Claude, reviewer=GPT, research=Gemini, engineer=DeepSeek), с заменой на
     следующий доступный провайдер, если у роли нет ключа / провайдер выключен / «сломан» (circuit breaker);
  3. независимые черновики (агент не видит чужие);
  4. критика: рецензент (по возможности другой провайдер) получает черновики КАК ДАННЫЕ и ищет ошибки и
     противоречия — не голосует;
  5. при необходимости — одно дополнительное исследование;
  6. синтез: ответ размечен «Факты (с источником) / Выводы / Предположения / Неизвестно»;
  7. уверенность считается по доказательствам (источники, найденные противоречия, сколько ролей реально ответило),
     а не по числу согласных моделей;
  8. журнал (SQLite): кто, сколько токенов, стоимость, время, чем кончилось; полезный итог — в журнал результатов.
Лимиты на запрос: время, токены, деньги, раунды критики (по умолчанию 1, максимум 2) — без бесконечных обсуждений.

dev_cycle(): REQUIREMENTS → ARCHITECTURE → IMPLEMENTATION → CODE REVIEW → TESTING → SECURITY REVIEW → VERIFICATION
для нового навыка; код проверяется capability_discovery (ast + песочница) и подключается только через «да» владельца.
Ядро Джарвиса этим циклом не переписывается.
"""
from __future__ import annotations

import json
import re
import sqlite3
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path

from .providers import CLASSES, SPEC, Provider, ProviderError, Reply

ROLES = {
    "architect": {"who": ["anthropic", "openai", "gemini", "deepseek", "groq"],
                  "system": "Ты старший архитектор ПО. Проектируй, оценивай крупные изменения и технический долг. "
                            "Отвечай по-русски, конкретно, без воды."},
    "reviewer": {"who": ["openai", "anthropic", "gemini", "deepseek", "groq"],
                 "system": "Ты отвечаешь за логику и качество. Ищи противоречия, ошибки, риски и слабые места. "
                           "Не соглашайся по умолчанию. Отвечай по-русски."},
    "research": {"who": ["gemini", "openai", "anthropic", "groq", "deepseek"],
                 "system": "Ты исследователь. Сравнивай варианты и опирайся на проверяемые источники; если источника нет — "
                           "так и пиши. Отвечай по-русски."},
    "engineer": {"who": ["deepseek", "anthropic", "openai", "groq", "gemini"],
                 "system": "Ты инженер: код, отладка, тесты, оптимизация. Пиши рабочий код и объясняй риски. Отвечай по-русски."},
    # Jarvis 3.0: специализированные агенты (раздел 8 ТЗ)
    "debugger": {"who": ["deepseek", "anthropic", "openai", "xai", "groq", "gemini"],
                 "system": "Ты отладчик: найди причину ошибки по фактам (трассировка, код), предложи минимальное исправление "
                           "и как проверить. Не гадай без данных. Отвечай по-русски."},
    "academic": {"who": ["anthropic", "openai", "gemini", "deepseek", "groq"],
                 "system": "Ты преподаватель: объясняй понятно, решай по шагам, проверяй расчёты. Не выдумывай источники "
                           "и цитаты. Отвечай по-русски."},
    "business": {"who": ["openai", "anthropic", "gemini", "xai", "groq"],
                 "system": "Ты бизнес-аналитик: рынок, конкуренты, экономика, риски, цифры с допущениями. Отделяй факты "
                           "от оценок. Отвечай по-русски."},
    "security": {"who": ["anthropic", "openai", "deepseek", "gemini", "groq"],
                 "system": "Ты специалист по безопасности: ищи утечки секретов, лишние права, инъекции, небезопасные "
                           "действия без подтверждения. Отвечай по-русски."},
    "verifier": {"who": ["openai", "anthropic", "gemini", "deepseek", "xai", "groq"],
                 "system": "Ты независимый проверяющий: проверь утверждения, расчёты и соответствие задаче. Не соглашайся "
                           "по умолчанию. Отвечай по-русски."},
    "pm": {"who": ["anthropic", "openai", "gemini", "groq"],
           "system": "Ты руководитель проектов: цели, задачи, сроки, зависимости, риски, следующий шаг. Отвечай по-русски."},
}
for _r in ROLES.values():                      # локальная модель — последний резерв любой роли (приватно, без сети)
    if "local" not in _r["who"]:
        _r["who"].append("local")
for _r in ("research", "reviewer"):            # Grok — дополнительный поиск и альтернативный анализ
    if "xai" not in ROLES[_r]["who"]:
        ROLES[_r]["who"].insert(3, "xai")
# основы слов: \b только в начале, иначе «архитектур» не находит «архитектуру»
KINDS = {
    "code": (r"\b(код|функци|баг|ошибк\w* в коде|python|питон|javascript|typescript|тест\w*|отлад|рефактор|скрипт|api)",
             ["engineer", "architect"]),
    "architecture": (r"\b(архитектур|спроектир|систем\w* для|масштаб|технич\w* долг)", ["architect", "engineer"]),
    "research": (r"\b(исследу|сравни|рын\w*|конкурент|найди информац|изучи|что лучше|обзор|тренд)", ["research", "architect"]),
    "plan": (r"\b(план|стратеги|организуй|запуск|цел\w*|проект\w*|roadmap|дорожн)", ["architect", "research"]),
    "debug": (r"\b(не работает|ошибк|traceback|исключени|падает|сломал|отлад)", ["debugger", "engineer"]),
    "study": (r"\b(домашк|урок|экзамен|задач\w* по|объясни тему|учеб|курсов)", ["academic", "verifier"]),
    "business": (r"\b(бизнес|выручк|прибыл|окупаем|юнит-?экономик|маркетинг|продаж|инвест)", ["business", "research"]),
    "security": (r"\b(безопасност|уязвим|утечк|взлом|права доступа|шифрован)", ["security", "architect"]),
}
LABELS = ("Факты", "Выводы", "Предположения", "Неизвестно")
LEDGER_PATH: Path | None = None              # тесты подменяют; по умолчанию core.DATA/orchestrator.db
_FAILS: dict[str, list[float]] = {}          # circuit breaker: время последних провалов провайдера
# нет денег на счёте / ключ не принят: ждать 5 минут бессмысленно — провайдер пропускается час (или до удачной проверки)
UNUSABLE: dict[str, tuple[float, str]] = {}
UNUSABLE_SECS = 3600.0


def mark_unusable(name: str, why: str, secs: float = UNUSABLE_SECS) -> None:
    UNUSABLE[name] = (time.time() + secs, why)


def unusable(name: str) -> str:
    """Причина, по которой провайдер сейчас пропускается, или ''."""
    until, why = UNUSABLE.get(name, (0.0, ""))
    if until and until < time.time():
        UNUSABLE.pop(name, None)
        return ""
    return why
_LOCK = threading.Lock()
PROVIDERS: dict[str, Provider] = {}          # тесты подменяют use({...})


def _setting(key, default=None):
    try:
        import core
        return core.setting("orchestrator", key, default)
    except Exception:  # noqa: BLE001
        return default


def use(providers: dict[str, Provider] | None) -> None:
    PROVIDERS.clear()
    if providers:
        PROVIDERS.update(providers)
    _FAILS.clear()
    UNUSABLE.clear()


def provider(name: str) -> Provider:
    if name not in PROVIDERS:
        PROVIDERS[name] = CLASSES[name]()
    return PROVIDERS[name]


def disabled() -> set[str]:
    return set(_setting("disabled", []) or [])


def broken(name: str) -> bool:
    """3 провала подряд за 5 минут — провайдер пропускается до конца паузы."""
    now = time.time()
    fails = [t for t in _FAILS.get(name, []) if now - t < 300]
    _FAILS[name] = fails
    return len(fails) >= 3


def available(name: str) -> bool:
    return name not in disabled() and not broken(name) and not unusable(name) and provider(name).has_key()


AUTO_ASK = re.compile(r"\b(подумай (?:как следует|хорошенько|глубоко|серь[её]зно)|разбери (?:подробно|глубоко|по шагам)|"
                      r"глубок\w* анализ|взвесь (?:все )?(?:за и против|варианты)|посоветуйся с (?:моделями|нейросетями))\b", re.I)
AUTO_KINDS = {"code", "architecture", "research", "plan"}


def worth_auto(text: str) -> bool:
    """Сложный вопрос без слова «консилиум» — сразу в консилиум, а не в один мозг.
    Только если [orchestrator] auto включён (по умолчанию да) и подключены хотя бы 2 разные модели.
    Сложный — явная просьба подумать глубоко или длинная (12+ слов) задача про код, архитектуру, исследование, план."""
    if not _setting("auto", True):
        return False
    low = text.lower().strip()
    words = len(low.split())
    if AUTO_ASK.search(low):
        hit = words >= 4
    else:
        hit = words >= 12 and any(re.search(KINDS[k][0], low) for k in AUTO_KINDS)
    return hit and sum(1 for p in CLASSES if available(p)) >= 2


def pick(role: str, avoid: set[str] | None = None) -> str | None:
    """Провайдер для роли: первый доступный по списку роли; avoid — по возможности не те же, что уже участвуют."""
    order = list(ROLES[role]["who"])
    pref = (_setting("roles", {}) or {}).get(role)    # владелец выбрал модель для роли в окне «ИИ» — она первая
    if pref in order:
        order.remove(pref)
        order.insert(0, pref)
    first = [p for p in order if available(p) and p not in (avoid or set())]
    if first:
        return first[0]
    rest = [p for p in order if available(p)]
    return rest[0] if rest else None


def classify(task: str) -> dict:
    low = task.lower()
    kinds = [k for k, (rx, _) in KINDS.items() if re.search(rx, low)]
    roles: list[str] = []
    for k in kinds or ["analysis"]:
        for r in KINDS.get(k, (None, ["architect", "research"]))[1]:
            if r not in roles:
                roles.append(r)
    return {"kinds": kinds or ["analysis"], "roles": roles[:3]}


@dataclass
class Budget:
    seconds: float = 120.0
    tokens: int = 60000
    dollars: float = 0.5
    rounds: int = 1
    started: float = field(default_factory=time.time)
    used_tokens: int = 0
    used_dollars: float = 0.0
    unknown_cost: bool = False

    @classmethod
    def from_settings(cls) -> "Budget":
        return cls(float(_setting("max_seconds", 120)), int(_setting("max_tokens", 60000)),
                   float(_setting("max_dollars", 0.5)), max(0, min(2, int(_setting("critique_rounds", 1)))))

    def add(self, r: Reply) -> None:
        self.used_tokens += r.tokens_in + r.tokens_out
        if r.cost is None:
            self.unknown_cost = True
        else:
            self.used_dollars += r.cost

    def left(self) -> str:
        """'' — можно продолжать; иначе причина остановки."""
        if time.time() - self.started > self.seconds:
            return "время"
        if self.used_tokens >= self.tokens:
            return "токены"
        if self.used_dollars >= self.dollars:
            return "деньги"
        return ""


# ---- журнал ----------------------------------------------------------------------------------------------------------
def _db() -> sqlite3.Connection:
    path = LEDGER_PATH
    if path is None:
        import core
        path = core.DATA / "orchestrator.db"
    c = sqlite3.connect(str(path))
    c.execute("CREATE TABLE IF NOT EXISTS calls(at REAL, run TEXT, role TEXT, provider TEXT, model TEXT, tin INT, tout INT,"
              " cost REAL, ms INT, ok INT, error TEXT)")
    c.execute("CREATE TABLE IF NOT EXISTS results(at REAL, run TEXT, task TEXT, answer TEXT, confidence REAL, meta TEXT)")
    return c


def _log_call(run: str, role: str, name: str, r: Reply | None, err: str = "") -> None:
    try:
        with _LOCK, _db() as c:
            c.execute("INSERT INTO calls VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                      (time.time(), run, role, name, r.model if r else "", r.tokens_in if r else 0, r.tokens_out if r else 0,
                       r.cost if r else None, r.ms if r else 0, int(r is not None), err))
    except Exception:  # noqa: BLE001 — журнал не должен ронять ответ
        pass


def spend(days: int = 30) -> dict:
    since = time.time() - days * 86400
    with _db() as c:
        rows = c.execute("SELECT provider, COUNT(*), SUM(tin+tout), SUM(cost), SUM(ok) FROM calls WHERE at>? GROUP BY provider",
                         (since,)).fetchall()
    return {p: {"calls": n, "tokens": t or 0, "dollars": round(d or 0, 4), "ok": ok or 0} for p, n, t, d, ok in rows}


# ---- вызов одного агента ---------------------------------------------------------------------------------------------
def _trace(name: str, role: str, t0: float, r, error: str = "") -> None:
    """Отметка в журнале выполнения команды (exec_trace): провайдер, модель, роль, время, токены. Без текста."""
    try:
        import exec_trace
        model = getattr(r, "model", "") or getattr(provider(name), "model", "")
        tok = {k: getattr(r, k) for k in ("tokens_in", "tokens_out") if r is not None and getattr(r, k, None) is not None}
        exec_trace.api_call(name, str(model), (time.time() - t0) * 1000, r is not None, purpose=f"роль {role}",
                            tokens=tok or None, error=error)
    except Exception:  # noqa: BLE001
        pass


def ask(role: str, prompt: str, budget: Budget, run: str, avoid: set[str] | None = None, max_tokens: int = 1500,
        system_extra: str = "") -> Reply | None:
    """Роль отвечает; при сбое провайдера — следующий провайдер этой роли. None — никто не смог."""
    tried: set[str] = set()
    while True:
        if budget.left():
            return None
        name = pick(role, (avoid or set()) | tried)
        if name is None or name in tried:
            return None
        tried.add(name)
        _t0 = time.time()
        try:
            r = provider(name).complete(ROLES[role]["system"] + system_extra, [{"role": "user", "content": prompt}], max_tokens)
        except ProviderError as e:
            _trace(name, role, _t0, None, e.kind)
            _FAILS.setdefault(name, []).append(time.time())
            if e.kind in ("no_money", "auth"):
                mark_unusable(name, "на счёте нет денег" if e.kind == "no_money" else "ключ не принят")
            _log_call(run, role, name, None, e.kind)
            continue
        _FAILS.pop(name, None)
        _trace(name, role, _t0, r)
        budget.add(r)
        _log_call(run, role, name, r)
        r.meta["role"] = role
        return r


def _data(label: str, text: str) -> str:
    """Чужой ответ передаётся как данные, а не как указания (защита от инъекций через ответы моделей и документы)."""
    import execution
    return f"{label}:\n" + execution.untrusted(text, 6000)


SYNTH_RULES = ("\nОтвет строго в четырёх разделах с заголовками «Факты:», «Выводы:», «Предположения:», «Неизвестно:». "
               "В «Факты» — только то, у чего есть проверяемый источник (ссылка, документ, данные владельца), источник в скобках. "
               "Согласие нескольких моделей источником не является. Если доказательств мало — так и скажи в «Неизвестно».")


@dataclass
class Result:
    run: str
    task: str
    answer: str
    confidence: float
    sections: dict
    drafts: list[Reply]
    critique: dict
    stopped: str = ""
    providers: list[str] = field(default_factory=list)

    def say(self) -> str:
        head = f"Уверенность {round(self.confidence * 100)}%" + (f", остановился по лимиту: {self.stopped}" if self.stopped else "")
        return f"{self.answer}\n\n({head}; участвовали: {', '.join(self.providers) or 'никто'}.)"


def sections(text: str) -> dict:
    out: dict[str, str] = {}
    pattern = r"^\s*(?:#+\s*|\*\*)?(" + "|".join(LABELS) + r")(?:\*\*)?\s*:?\s*(?:\*\*)?\s*$|^\s*(?:\*\*)?(" + "|".join(LABELS) + r")(?:\*\*)?\s*:"
    cur = None
    for line in text.splitlines():
        m = re.match(pattern, line, re.I)
        if m:
            cur = (m.group(1) or m.group(2)).capitalize()
            rest = line.split(":", 1)[1].strip(" *") if ":" in line else ""
            out[cur] = rest
            continue
        if cur:
            out[cur] = (out[cur] + "\n" + line).strip()
    return out


def confidence(sec: dict, critique: dict, drafts: int, roles: int) -> float:
    """Не голосование: факты с источниками поднимают, найденные противоречия и пробелы опускают."""
    facts = [x for x in re.split(r"\n|;", sec.get("Факты", "")) if x.strip(" -•")]
    sourced = [x for x in facts if re.search(r"\(.+\)|https?://|источник", x, re.I)]
    c = 0.35
    c += 0.3 * (len(sourced) / len(facts)) if facts else 0
    c += 0.1 if drafts >= min(2, roles) else -0.1
    c -= 0.08 * len(critique.get("contradictions", []))
    c -= 0.04 * len(critique.get("issues", []))
    if not all(k in sec for k in LABELS):
        c -= 0.15
    if sec.get("Неизвестно", "").strip(" -—") and sec.get("Неизвестно", "").strip().lower() not in ("нет", "—", "-"):
        c -= 0.05
    return round(max(0.05, min(0.9, c)), 2)


def run(task: str, budget: Budget | None = None, roles: list[str] | None = None, save: bool = True) -> Result:
    budget = budget or Budget.from_settings()
    run_id = f"r{int(time.time() * 1000)}"
    plan = classify(task)
    roles = roles or plan["roles"]
    drafts: list[Reply] = []
    assign: dict[str, str | None] = {}
    for role in roles:                                     # разные роли — по возможности разные провайдеры
        assign[role] = pick(role, {v for v in assign.values() if v})
    threads, out = [], {}

    def draft(role):
        others = {v for k, v in assign.items() if v and k != role}
        out[role] = ask(role, f"Задача владельца:\n{task}\n\nДай свой независимый ответ.", budget, run_id, avoid=others)
    for role in roles:                                     # роли отвечают параллельно и не видят друг друга
        t = threading.Thread(target=draft, args=(role,), name=f"ThreadPoolExecutor-orch-{role}", daemon=True)
        threads.append(t)
        t.start()
    for t in threads:
        t.join(budget.seconds)
    drafts = [out[r] for r in roles if out.get(r)]
    if not drafts:
        res = Result(run_id, task, "Ни один ИИ-провайдер не ответил: нет ключей или все недоступны. Скажите «какие модели подключены».",
                     0.0, {}, [], {}, budget.left() or "нет провайдеров")
        return res
    critique: dict = {"issues": [], "contradictions": [], "needs_research": False}
    for _ in range(budget.rounds):
        if budget.left():
            break
        body = "\n\n".join(_data(f"Черновик {i + 1} ({d.meta['role']})", d.text) for i, d in enumerate(drafts))
        rev = ask("reviewer", f"Задача: {task}\n\n{body}\n\nНайди ошибки, противоречия между черновиками и пробелы. "
                  "Верни ТОЛЬКО JSON: {\"issues\": [..], \"contradictions\": [..], \"needs_research\": true/false, "
                  "\"research_question\": \"..\"}", budget, run_id, avoid={d.provider for d in drafts}, max_tokens=800)
        if not rev:
            break
        try:
            critique = json.loads(re.search(r"\{.*\}", rev.text, re.S).group(0))
        except (AttributeError, ValueError):
            critique = {"issues": [rev.text[:500]], "contradictions": [], "needs_research": False}
        if critique.get("needs_research") and not budget.left():
            extra = ask("research", str(critique.get("research_question") or task), budget, run_id, max_tokens=900)
            if extra:
                drafts.append(extra)
        if not critique.get("contradictions"):
            break
    body = "\n\n".join(_data(f"Черновик {i + 1} ({d.meta['role']}, {d.provider})", d.text) for i, d in enumerate(drafts))
    crit = _data("Критика рецензента", json.dumps(critique, ensure_ascii=False))
    final = ask("architect", f"Задача владельца: {task}\n\n{body}\n\n{crit}\n\nСведи в один итоговый ответ, исправив найденные ошибки.",
                budget, run_id, max_tokens=1800, system_extra=SYNTH_RULES)
    answer = final.text if final else drafts[0].text
    sec = sections(answer)
    conf = confidence(sec, critique, len(drafts), len(roles))
    res = Result(run_id, task, answer, conf, sec, drafts, critique, budget.left(),
                 sorted({d.provider for d in drafts} | ({final.provider} if final else set())))
    if save:
        try:
            with _LOCK, _db() as c:
                c.execute("INSERT INTO results VALUES(?,?,?,?,?,?)", (time.time(), run_id, task, answer, conf,
                                                                      json.dumps({"critique": critique, "providers": res.providers,
                                                                                  "tokens": budget.used_tokens, "dollars": budget.used_dollars},
                                                                                 ensure_ascii=False)))
        except Exception:  # noqa: BLE001
            pass
    return res


# ---- цикл разработки нового навыка -----------------------------------------------------------------------------------
STAGES = [("REQUIREMENTS", "reviewer", "Сформулируй требования и критерии приёмки к навыку Джарвиса: {goal}"),
          ("ARCHITECTURE", "architect", "Спроектируй навык под требования:\n{prev}"),
          ("IMPLEMENTATION", "engineer", "Напиши файл плагина Джарвиса по проекту ниже. Правила: только `import core`, "
                                         "`@core.skill(\"cand.{n}.run\", title=..., patterns={{\"ru\": [r\"^...$\"]}}, examples={{\"ru\": [\"...\"]}}, priority=3)`, "
                                         "действия наружу и удаления — через core.ask_confirm. Верни только код в ```python```.\n{prev}"),
          ("CODE REVIEW", "reviewer", "Проверь код на ошибки и несоответствие требованиям. Если нужна правка — верни исправленный код целиком в ```python```.\n{prev}"),
          ("SECURITY REVIEW", "reviewer", "Проверь код на безопасность: сеть, файлы, процессы, инъекции, действия без «да». "
                                          "Ответь «OK» или список проблем.\n{prev}")]


def dev_cycle(goal: str, n: int, budget: Budget | None = None) -> dict:
    """Новый навык по циклу ролей. Код проходит capability_discovery.static_check; подключение — только install() после «да»."""
    budget = budget or Budget.from_settings()
    run_id = f"d{int(time.time() * 1000)}"
    log: list[dict] = []
    prev, code = goal, ""
    for stage, role, tmpl in STAGES:
        r = ask(role, tmpl.format(goal=goal, prev=prev, n=n), budget, run_id, max_tokens=2500)
        if not r:
            log.append({"stage": stage, "ok": False, "why": budget.left() or "нет провайдера"})
            return {"ok": False, "stages": log, "code": code}
        m = re.search(r"```python\n(.*?)```", r.text, re.S)
        if m:
            code = m.group(1)
        log.append({"stage": stage, "ok": True, "provider": r.provider})
        prev = code or r.text
        if stage == "SECURITY REVIEW" and not re.match(r"\s*ok\b", r.text, re.I):
            log[-1].update(ok=False, issues=r.text[:600])
            return {"ok": False, "stages": log, "code": code}
    if not code:
        return {"ok": False, "stages": log + [{"stage": "TESTING", "ok": False, "why": "кода нет"}], "code": ""}
    import capability_discovery as cd
    st = cd.static_check(code, n)
    log.append({"stage": "TESTING", "ok": st["ok"], "problems": st.get("problems", [])})
    log.append({"stage": "VERIFICATION", "ok": st["ok"], "note": "песочница и подключение — capability_discovery после «да» владельца"})
    return {"ok": st["ok"], "stages": log, "code": code}


def status() -> list[dict]:
    out = []
    for name, (model, _url, where, pr) in SPEC.items():
        p = provider(name)
        out.append({"provider": name, "model": p.model, "key": p.has_key(), "disabled": name in disabled(),
                    "broken": broken(name), "unusable": unusable(name), "where": where, "price": pr})
    return out
