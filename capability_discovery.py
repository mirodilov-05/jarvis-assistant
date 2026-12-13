"""Поиск нового способа (Jarvis 2.0, этап 6 «Capability Discovery»; сценарий приёмки 5).

Когда нет готовой команды, Джарвис не отвечает сразу «не умею», а идёт по шагам:
  1. clarify   — цель и критерий успеха (слишком общая просьба → уточняющий вопрос);
  2. existing  — готовый навык или цепочка готовых навыков (tool_registry.match / search);
  3. explore   — что есть на ноутбуке, без сети: установленные программы (programs.shortcuts), имена файлов
                 (pc_index, только если индекс уже построен с согласия владельца), элементы окна (appctl, только чтение);
  4. propose   — черновик адаптера: плагин + паспорт (риск, проверка) + автотест-заготовка в data/candidates/cNNN/.
                 Папка НЕ подключена к загрузке плагинов. Черновик пишет шаблон или ИИ (Gemini через cloud.chat);
  5. static_check — до любого запуска: разбор кода (ast) без исполнения. Только разрешённые модули и функции,
                 никаких eval/exec/open/os/subprocess/сети/«_»-атрибутов, код на уровне модуля — только объявления,
                 навыки только с именем cand.N.*, шаблоны фраз только целиком (^…$) и не ловят общие фразы;
  6. sandbox_test — исполнение ТОЛЬКО в песочнице (capability_sandbox.py в отдельном процессе под prime/tests/skill_sweep:
                 сеть, процессы, запись вне temp, WinAPI заглушены): навык загружается, его примеры доходят до него
                 же, он не перехватывает чужие команды, не лезет в сеть и не пишет файлы, R2/R3 спрашивает «да»;
  7. install   — только с owner_said_yes=True (навык «подключи способ N» спрашивает «да») и только если песочница
                 прошла на ЭТОЙ версии (sha256). Файл копируется в data/candidates/installed/, версия записывается;
  8. rollback  — «откати способ N»: возврат к прошлой подключённой версии или полное отключение.

Подключённые способы загружает plugins/capability.py при старте (load_installed): перед загрузкой сверяется sha256
и повторяется static_check — подменённый файл не загрузится.
"""
from __future__ import annotations

import ast
import datetime as dt
import hashlib
import importlib.util
import json
import logging
import re
import shutil
import subprocess
import sys
import threading
from pathlib import Path
from typing import Callable, Optional

import core

log = logging.getLogger("jarvis.capability")

BASE = Path(__file__).resolve().parent
_DIRS: dict = {}
_LOCK = threading.RLock()
R0, R1, R2, R3, R4 = "R0", "R1", "R2", "R3", "R4"
RISKS = (R0, R1, R2, R3, R4)
MAX_CODE = 8000
SANDBOX_TIMEOUT = 240


def use(root: Optional[Path]) -> None:
    """Тесты: своя папка кандидатов (по умолчанию core.DATA / "candidates")."""
    _DIRS["root"] = Path(root) if root else None


def root() -> Path:
    return _DIRS.get("root") or core.DATA / "candidates"


def installed_dir() -> Path:
    return root() / "installed"


def _now() -> str:
    return dt.datetime.now().isoformat(timespec="seconds")


def _sha(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _stems(text: str) -> set[str]:
    import tool_registry
    return tool_registry.stems(text)


def _max_risk(*rs: str) -> str:
    return max(rs, key=RISKS.index)


# ---- 1. цель и критерий успеха ---------------------------------------------------------------------------------------

_LEAD = re.compile(r"^(?:джарвис[,\s]+)?(?:найди|придумай|поищи|подбери)\s+(?:новый\s+)?(?:способ|как)\s+"
                   r"(?:сделать\s+так\s*,?\s*чтобы\s+|сделать\s+|чтобы\s+|как\s+)?", re.I)
_VAGUE = {"это", "то", "так", "что", "нибудь", "что-нибудь", "всё", "все", "сделать", "задачу", "дело", "штуку"}


def clarify(text: str) -> dict:
    """-> {"goal", "success"} или {"question"}: просьба без предмета («найди способ сделать это») — уточнить."""
    goal = _LEAD.sub("", (text or "").strip()).strip(" .!?")
    words = [w for w in re.findall(r"[a-zа-яё0-9+]+", goal.lower()) if w not in _VAGUE and len(w) > 1]
    if len(words) < 2:
        return {"question": "Что именно должно получиться? Скажите целиком, например: «найди способ нажать кнопку "
                            "обновить в блокноте». И как я пойму, что получилось?"}
    return {"goal": goal, "success": f"сделано именно это: «{goal}», и это видно (окно, файл, значение), "
                                     f"а не только «команда отправлена»"}


# ---- 2. готовые навыки и их цепочки ----------------------------------------------------------------------------------

_SPLIT = re.compile(r"\s*,?\s+(?:и\s+)?(?:потом|затем|после\s+этого)\s+|\s*;\s*|\s+и\s+", re.I)


def _declines(name: str, text: str) -> bool:
    """Условный навык, который сам вернёт None на эту фразу, — не «готовая команда».
    assist.keys берёт «нажми …», но жмёт только клавиши: «нажать кнопку обновить» он отдаёт дальше."""
    if name != "assist.keys":
        return False
    sk = next((x for x in core.SKILLS if x.name == name), None)
    only_keys = sk and sk.handler.__globals__.get("only_keys")
    if not only_keys:
        return False
    norm = core.normalize(text, "ru")
    for pat in sk.patterns.get("ru", []):
        mm = pat.search(norm)
        if mm and mm.groups():
            return not only_keys(mm.group(1))
    return False


def _real_skill(text: str):
    import tool_registry
    m = tool_registry.match(text)
    if m is None or m.name.startswith(("llm.", "capability.", "gemini.")) or m.name in getattr(core, "PASS_ON_SKILLS", ()):
        return None
    if _declines(m.name, text):
        return None
    return m


def existing(goal: str) -> dict:
    """{"kind": "skill"|"combo", "steps": [(команда, навык)]} или {"kind": "", "similar": [...]}."""
    import tool_registry
    # Сначала цепочка: шаблоны многих навыков не якорные («который час и потом какая погода» ловит basics.time целиком).
    parts = [p.strip() for p in _SPLIT.split(goal) if p and p.strip()]
    if len(parts) > 1:
        found = [(p, _real_skill(p)) for p in parts]
        if all(x for _, x in found):
            return {"kind": "combo", "steps": [(p, x.name) for p, x in found],
                    "risk": _max_risk(*(x.risk for _, x in found))}
    m = _real_skill(goal)
    if m:
        return {"kind": "skill", "steps": [(goal, m.name)], "risk": m.risk}
    similar = [x.name for x in tool_registry.search(goal, 5)]
    return {"kind": "", "similar": similar}


# ---- 3. что есть на ноутбуке (без сети, только чтение) ---------------------------------------------------------------

_PRESSABLE = {"button", "menuitem", "link", "tab", "listitem", "checkbox", "radio", "treeitem", "splitbutton"}


def explore(goal: str) -> dict:
    """Программы, файлы и элементы окна, относящиеся к цели. Ничего не нажимает и не открывает."""
    want = _stems(goal)
    out: dict = {"programs": [], "files": [], "window": None, "control": None}
    try:
        import programs
        for x in programs.shortcuts():
            name = str(x.get("name") or "")
            if name and (_stems(name) & want or name.lower() in goal.lower()):
                out["programs"].append({"name": name, "exe": str(x.get("exe") or "").lower()})
    except Exception:  # noqa: BLE001 — нет COM / ярлыков: просто без списка программ
        log.info("capability: programs unavailable", exc_info=True)
    if re.search(r"файл|документ|папк|таблиц|презентац", goal, re.I):
        try:
            import pc_index
            if pc_index.DB.exists():
                out["files"] = pc_index.search(" ".join(w for w in re.findall(r"\w+", goal) if len(w) > 3)[:60], 5)
        except Exception:  # noqa: BLE001
            log.info("capability: pc_index unavailable", exc_info=True)
    try:
        import appctl
        hwnd = appctl.target_window()
        if hwnd:
            snap = appctl.snapshot(hwnd, 1.5)
            exes = {p["exe"] for p in out["programs"]}
            ours = (snap.exe and snap.exe.lower() in exes) or (not exes and bool(_stems(snap.title) & want))
            if ours:
                names = [c for c in snap.controls if c.name and c.kind in _PRESSABLE]
                out["window"] = {"title": snap.title[:80], "exe": (snap.exe or "").lower(),
                                 "controls": [c.name[:40] for c in names[:40]]}
                fit = [c for c in names if _stems(c.name) and _stems(c.name) <= want]
                if fit:
                    c = max(fit, key=lambda c: len(c.name))
                    out["control"] = {"name": c.name[:60], "kind": c.kind}
    except Exception:  # noqa: BLE001 — нет UI Automation / окна
        log.info("capability: window unavailable", exc_info=True)
    return out


# ---- риск ------------------------------------------------------------------------------------------------------------

_R4 = re.compile(r"оплат|заплат|купи|покупк|перевед\w*\s+.{0,20}(?:деньг|руб|сум|долл)|пароль|одноразов\w* код|"
                 r"(?:сдай|пройди|реши)\s+.{0,25}(?:экзамен|контрольн|тест)|\bpay\b|\bbuy\b|purchase", re.I)
_R3 = re.compile(r"отправ|опубликов|запост|\bpost\b|\bsend\b|publish|поделит|позвон|\bответ\w*\s+.{0,20}(?:письм|сообщ)|"
                 r"напиш\w*\s+.{0,30}(?:сообщ|письм|в чат|в телеграм|в ватсап)", re.I)
_R2 = re.compile(r"удал|стер|сотри|очист|формат|delete|remove|выключ\w*\s+(?:компьютер|ноутбук|пк)|перезагру", re.I)


def goal_risk(text: str) -> str:
    try:
        import gemini_agent
        if gemini_agent.forbidden(text):
            return R4
    except Exception:  # noqa: BLE001
        pass
    if _R4.search(text or ""):
        return R4
    if _R3.search(text or ""):
        return R3
    if _R2.search(text or ""):
        return R2
    return R1


# ---- 4. черновик адаптера ---------------------------------------------------------------------------------------------

def _pattern_for(goal: str) -> str:
    return r"^(?:джарвис )?" + re.escape(core.normalize(goal, "ru")).replace(r"\ ", " ") + "$"


TEMPLATE_PRESS = '''"""Способ №{n}: {goal}.
Черновик Capability Discovery (шаблон «нажать элемент в окне программы»). Не подключён, пока владелец не скажет «да»."""
import appctl
import core

PROGRAM = {exe!r}
CONTROL = {control!r}
KIND = {kind!r}
ASK = {ask!r}


def _do():
    hwnd = appctl.target_window()
    if not hwnd:
        return "Не нашёл окно программы: откройте её и повторите."
    snap = appctl.snapshot(hwnd)
    if PROGRAM and (snap.exe or "").lower() != PROGRAM:
        return "Сейчас впереди другая программа: откройте нужную и повторите."
    c = appctl.best(snap.controls, CONTROL, {{KIND}})
    if c is None:
        return "Не нашёл в окне элемент «" + CONTROL + "»."
    how = appctl.press(c)
    return "Нажал «" + c.name + "» (" + how + "). Результат не проверял."


@core.skill({name!r}, title={title!r}, patterns={{"ru": [{pattern!r}]}}, examples={{"ru": [{example!r}]}}, priority=3)
def run(ctx):
    if ASK:
        return core.ask_confirm(ctx, "Нажать «" + CONTROL + "»? Это действие может уйти наружу или что-то удалить. Да или нет.", _do)
    return _do()
'''

AI_SYSTEM = """Ты пишешь маленький плагин-адаптер для голосового ассистента Джарвис (Python, Windows).
Строгие правила (код проверяет автомат, нарушение = черновик отклонён):
- Разрешённые импорты ТОЛЬКО: core, appctl, programs, re, time, datetime. Никаких os, subprocess, requests, open, eval, exec,
  сети, файлов, ctypes, атрибутов с «_».
- На уровне модуля только: docstring, импорты, константы-литералы, функции. Никаких вызовов при импорте.
- Навык: @core.skill("{prefix}run", title="…", patterns={{"ru": [r"^…$"]}}, examples={{"ru": ["…"]}}, priority=3),
  функция run(ctx) возвращает короткий ответ по-русски. Шаблон фразы целиком: ^…$, текст в нижнем регистре без знаков.
- Окна программ: appctl.target_window() -> hwnd; appctl.snapshot(hwnd) -> snap (snap.exe, snap.title, snap.controls,
  у элемента .name, .kind); appctl.best(controls, "имя", {{"button"}}) -> элемент или None; appctl.press(элемент);
  appctl.set_text(элемент, "текст"); appctl.read_value(элемент). Программы: programs.open_program("Имя из ярлыка").
- Если действие уходит наружу или удаляет — оборачивай: return core.ask_confirm(ctx, "Вопрос? Да или нет.", функция).
- Результат не проверяется — так и скажи в ответе («результат не проверял»).
Ответь ТОЛЬКО кодом в блоке ```python```."""


def _think(messages: list[dict]) -> str:
    """ИИ-черновик (в тестах подменяется). Сеть — только здесь, сам код ИИ не исполняется."""
    import cloud
    try:
        content, _ = cloud.chat(messages, max_tokens=1200, temperature=0.1, timeout=25, prefer="gemini")
        if content:
            return content
    except Exception:  # noqa: BLE001 — лимит Gemini (429) / нет ключа: дальше роль engineer оркестратора (Groq, DeepSeek…)
        log.info("capability draft: Gemini unavailable, trying the orchestrator")
    import orchestrator
    system = next((m["content"] for m in messages if m["role"] == "system"), "")
    user = "\n\n".join(m["content"] for m in messages if m["role"] != "system")
    r = orchestrator.ask("engineer", user, orchestrator.Budget(seconds=90, tokens=16000, dollars=0.05, rounds=0),
                         "cap-draft", max_tokens=3000, system_extra="\n\n" + system)
    if not r:
        raise RuntimeError("ни одна ИИ-модель не ответила")
    return r.text or ""


def _code_from(reply: str) -> str:
    m = re.search(r"```(?:python)?\s*\n(.*?)```", reply or "", re.S)
    return (m.group(1) if m else (reply or "")).strip() + "\n"


def draft(n: int, goal: str, risk: str, found: dict) -> tuple[str, str]:
    """-> (код, источник "template" | "ai") или ("", причина)."""
    name = f"cand.{n}.run"
    ctl, win = found.get("control"), found.get("window")
    if ctl and win:
        return TEMPLATE_PRESS.format(n=n, goal=goal.replace('"', "'"), exe=win["exe"], control=ctl["name"],
                                     kind=ctl["kind"], ask=risk in (R2, R3), name=name,
                                     title=f"Способ №{n}: {goal}"[:90], pattern=_pattern_for(goal), example=goal), "template"
    import execution
    facts = json.dumps({"программы": found.get("programs", []), "окно": win, "файлы": len(found.get("files") or [])},
                       ensure_ascii=False)
    msgs = [{"role": "system", "content": AI_SYSTEM.format(prefix=f"cand.{n}.")},
            {"role": "user", "content": f"Задача владельца: «{goal}». Номер способа: {n}. Риск: {risk}. "
                                        f"Фраза-пример: «{goal}». Что нашлось на ноутбуке: " + execution.untrusted(facts, 900)}]
    try:
        code = _code_from(_think(msgs))
    except Exception as e:  # noqa: BLE001 — нет сети / ключа
        return "", f"черновик не написан: {e.__class__.__name__}"
    return (code, "ai") if code.strip() else ("", "ИИ не дал черновик")


# ---- 5. проверка кода без исполнения ---------------------------------------------------------------------------------

MODULE_ATTRS = {
    "core": {"skill", "ask_confirm", "Ctx"},
    "appctl": {"target_window", "snapshot", "best", "score", "press", "set_text", "read_value", "read_text", "focus",
               "sleep", "main_input", "submit", "send_enter", "type_into", "CLICKABLE", "FIELDS"},
    "programs": {"shortcuts", "list_programs", "open_program", "close_program"},
    "re": {"search", "match", "fullmatch", "sub", "findall", "escape", "compile", "I", "IGNORECASE"},
    "time": {"time", "monotonic", "sleep"},
    "datetime": {"datetime", "date", "timedelta"},
}
BANNED_NAMES = {"eval", "exec", "compile", "__import__", "open", "globals", "locals", "vars", "getattr", "setattr",
                "delattr", "input", "breakpoint", "memoryview", "type", "object", "super", "help", "exit", "quit",
                "classmethod", "staticmethod", "property"}
EXTERNAL_CALLS = {("appctl", "submit"), ("appctl", "send_enter"), ("appctl", "type_into")}
GENERIC = ["да", "нет", "стоп", "который час", "привет", "открой браузер", "включи музыку", "что на экране", "найди файл",
           "отправь", "выключи компьютер", "джарвис"]


def static_check(code: str, n: int) -> dict:
    """Разбор кода черновика без исполнения. -> {"ok", "problems", "skills", "risk", "confirms"}."""
    problems: list[str] = []
    out = {"ok": False, "problems": problems, "skills": [], "risk": R1, "confirms": False}
    if len(code) > MAX_CODE:
        problems.append(f"слишком длинный ({len(code)} символов)")
        return out
    try:
        tree = ast.parse(code)
    except SyntaxError as e:
        problems.append(f"синтаксическая ошибка: строка {e.lineno}")
        return out
    alias: dict[str, str] = {}
    for node in tree.body:
        ok = (isinstance(node, (ast.Import, ast.ImportFrom, ast.FunctionDef))
              or (isinstance(node, ast.Expr) and isinstance(node.value, ast.Constant) and isinstance(node.value.value, str)))
        if isinstance(node, (ast.Assign, ast.AnnAssign)) and node.value is not None:
            try:
                ast.literal_eval(node.value)
                ok = True
            except (ValueError, SyntaxError, TypeError):
                ok = False
        if not ok:
            problems.append(f"строка {node.lineno}: на уровне модуля исполняемый код ({type(node).__name__})")
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for a in node.names:
                if a.name not in MODULE_ATTRS:
                    problems.append(f"запрещённый модуль: {a.name}")
                alias[a.asname or a.name] = a.name
        elif isinstance(node, ast.ImportFrom):
            if node.level or node.module not in MODULE_ATTRS:
                problems.append(f"запрещённый модуль: {node.module}")
                continue
            for a in node.names:
                if a.name not in MODULE_ATTRS[node.module]:
                    problems.append(f"запрещено: from {node.module} import {a.name}")
                alias[a.asname or a.name] = f"{node.module}.{a.name}"
        elif isinstance(node, ast.Name):
            if node.id in BANNED_NAMES or node.id.startswith("__"):
                problems.append(f"запрещённое имя: {node.id}")
        elif isinstance(node, ast.Attribute):
            if node.attr.startswith("_"):
                problems.append(f"запрещённый атрибут: {node.attr}")
            if isinstance(node.value, ast.Name) and alias.get(node.value.id) in MODULE_ATTRS:
                mod = alias[node.value.id]
                if node.attr not in MODULE_ATTRS[mod]:
                    problems.append(f"запрещено: {mod}.{node.attr}")
                if (mod, node.attr) in EXTERNAL_CALLS:
                    out["risk"] = R3
                if (mod, node.attr) == ("core", "ask_confirm"):
                    out["confirms"] = True
        elif isinstance(node, (ast.Global, ast.Nonlocal, ast.AsyncFunctionDef, ast.ClassDef, ast.Await)):
            problems.append(f"строка {node.lineno}: запрещённая конструкция ({type(node).__name__})")
    for fn in (x for x in tree.body if isinstance(x, ast.FunctionDef)):
        for dec in fn.decorator_list:
            if not isinstance(dec, ast.Call):
                problems.append(f"{fn.name}: непонятный декоратор")
                continue
            f = dec.func
            is_skill = ((isinstance(f, ast.Attribute) and f.attr == "skill" and isinstance(f.value, ast.Name)
                         and alias.get(f.value.id) == "core")
                        or (isinstance(f, ast.Name) and alias.get(f.id) == "core.skill"))
            if not is_skill:
                problems.append(f"{fn.name}: декоратор не core.skill")
                continue
            _check_skill(dec, n, out, problems)
    if not out["skills"]:
        problems.append("нет ни одного навыка core.skill")
    out["ok"] = not problems
    return out


def _check_skill(dec: ast.Call, n: int, out: dict, problems: list[str]) -> None:
    name = dec.args[0].value if dec.args and isinstance(dec.args[0], ast.Constant) else None
    if not isinstance(name, str) or not name.startswith(f"cand.{n}."):
        problems.append(f"имя навыка должно начинаться с cand.{n}.")
        return
    out["skills"].append(name)
    kw = {k.arg: k.value for k in dec.keywords}
    try:
        pats = ast.literal_eval(kw["patterns"]) if "patterns" in kw else {}
        exs = ast.literal_eval(kw["examples"]) if "examples" in kw else {}
        prio = ast.literal_eval(kw["priority"]) if "priority" in kw else 50
    except (ValueError, SyntaxError):
        problems.append(f"{name}: patterns / examples / priority должны быть литералами")
        return
    if not isinstance(prio, int) or prio < 1:
        problems.append(f"{name}: priority должен быть целым ≥ 1")
    ru = pats.get("ru") if isinstance(pats, dict) else None
    if not ru or not all(isinstance(p, str) for p in ru):
        problems.append(f"{name}: нет русских шаблонов фраз")
        return
    if not (isinstance(exs, dict) and exs.get("ru")):
        problems.append(f"{name}: нет примеров фраз")
    for p in ru:
        if not (p.startswith("^") and p.endswith("$")) or len(p) < 8:
            problems.append(f"{name}: шаблон «{p[:40]}» должен описывать фразу целиком (^…$)")
            continue
        try:
            rx = re.compile(p)
        except re.error:
            problems.append(f"{name}: шаблон не компилируется")
            continue
        hit = [g for g in GENERIC if rx.search(g)]
        if hit:
            problems.append(f"{name}: шаблон ловит общие фразы ({', '.join(hit[:3])})")


# ---- хранилище кандидатов --------------------------------------------------------------------------------------------

def _dir(n: int) -> Path:
    return root() / f"c{n:03d}"


def get(n: int) -> Optional[dict]:
    p = _dir(int(n)) / "manifest.json"
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def _save(m: dict) -> None:
    m["updated"] = _now()
    d = _dir(m["n"])
    d.mkdir(parents=True, exist_ok=True)
    tmp = d / "manifest.json.tmp"
    tmp.write_text(json.dumps(m, ensure_ascii=False, indent=1), encoding="utf-8")
    tmp.replace(d / "manifest.json")


def _history(n: int, event: str, **kw) -> None:
    root().mkdir(parents=True, exist_ok=True)
    with (root() / "history.jsonl").open("a", encoding="utf-8") as f:
        f.write(json.dumps({"at": _now(), "n": n, "event": event, **kw}, ensure_ascii=False) + "\n")


def proposals(status: str = "") -> list[dict]:
    out = []
    if root().exists():
        for d in sorted(root().glob("c[0-9][0-9][0-9]")):
            m = get(int(d.name[1:]))
            if m and (not status or m["status"] == status):
                out.append(m)
    return out


def _next_n() -> int:
    return max([m["n"] for m in proposals()] or [0]) + 1


def _version_file(m: dict, v: int) -> Path:
    return _dir(m["n"]) / f"plugin_v{v}.py"


AUTOTEST = '''"""Автотест способа №{n} (заготовка): прогон в песочнице prime/tests/skill_sweep.
Запуск из корня Джарвиса: .venv/Scripts/python.exe -X utf8 capability_sandbox.py {dir} {file} {risk}"""
import sys
from pathlib import Path

BASE = Path({base!r})
sys.path[:0] = [str(BASE), str(BASE / "prime" / "tests")]
import skill_sweep  # noqa: E402,F401 — песочница до загрузки проекта
import capability_sandbox  # noqa: E402

res = capability_sandbox.check(Path(__file__).with_name({file!r}), {n}, {risk!r})
print(res)
sys.exit(0 if res["ok"] else 1)
'''


# ---- 6. песочница ----------------------------------------------------------------------------------------------------

def _subprocess_runner(path: Path, n: int, risk: str) -> dict:
    """Настоящая проверка: отдельный процесс под skill_sweep (сеть, процессы, запись вне temp, WinAPI заглушены)."""
    exe = BASE / ".venv" / "Scripts" / "python.exe"
    cmd = [str(exe if exe.exists() else sys.executable), "-X", "utf8", str(BASE / "capability_sandbox.py"),
           str(path), str(n), risk]
    try:
        r = subprocess.run(cmd, cwd=str(BASE), capture_output=True, text=True, encoding="utf-8", errors="replace",
                           timeout=SANDBOX_TIMEOUT, stdin=subprocess.DEVNULL,
                           creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except subprocess.TimeoutExpired:
        return {"ok": False, "problems": ["песочница не уложилась во время"]}
    for line in reversed((r.stdout or "").splitlines()):
        if line.startswith("RESULT:"):
            try:
                return json.loads(line[7:])
            except ValueError:
                break
    return {"ok": False, "problems": ["песочница не дала результата"], "stderr": (r.stderr or "")[-400:]}


RUNNER: dict = {"fn": _subprocess_runner}


def sandbox_test(n: int) -> dict:
    """Проверка текущей версии способа N в песочнице. Результат пишется в паспорт вместе с sha256 версии."""
    with _LOCK:
        m = get(n)
        if not m or not m.get("version"):
            return {"ok": False, "problems": ["нет такого способа"]}
        path = _version_file(m, m["version"])
        code = path.read_text(encoding="utf-8")
        sha = _sha(code)
        st = static_check(code, n)
        if not st["ok"]:
            res = {"ok": False, "problems": ["код не прошёл проверку"] + st["problems"]}
        else:
            try:
                res = RUNNER["fn"](path, n, m["risk"])
            except Exception as e:  # noqa: BLE001
                log.exception("capability sandbox")
                res = {"ok": False, "problems": [f"песочница упала: {e.__class__.__name__}"]}
        res = {**res, "sha": sha, "version": m["version"], "at": _now()}
        m["sandbox"] = res
        if m["status"] in ("proposed", "tested", "failed_test", "rolled_back"):
            m["status"] = "tested" if res["ok"] else "failed_test"
        _save(m)
        _history(n, "sandbox", ok=res["ok"], version=m["version"], sha=sha)
        return res


# ---- 4+. предложение целиком -----------------------------------------------------------------------------------------

def propose(goal: str, success: str, risk: str, found: dict, request: str = "") -> dict:
    """Новый способ (или новая версия того же): черновик → static_check → паспорт → автотест → песочница."""
    with _LOCK:
        same = next((m for m in proposals() if m["goal"].lower() == goal.lower()), None)
        if same and same["status"] in ("proposed", "tested", "installed"):
            return same
        n = same["n"] if same else _next_n()
        code, source = draft(n, goal, risk, found)
        m = same or {"n": n, "request": request or goal, "goal": goal, "success": success, "created": _now(),
                     "versions": [], "installed": [], "status": "proposed"}
        m.update(risk=risk, verify="none", findings=found)
        if not code:
            m.update(status="no_draft", reason=source)
            _save(m)
            _history(n, "no_draft", reason=source)
            return m
        st = static_check(code, n)
        m["risk"] = _max_risk(risk, st["risk"])
        if m["risk"] in (R2, R3) and not st["confirms"]:
            st["ok"] = False
            st["problems"].append(f"действие {m['risk']} без вопроса «да» (core.ask_confirm)")
        v = len(m["versions"]) + 1
        d = _dir(n)
        d.mkdir(parents=True, exist_ok=True)
        f = d / f"plugin_v{v}.py"
        f.write_text(code, encoding="utf-8")
        (d / "test_candidate.py").write_text(AUTOTEST.format(n=n, dir=str(d), file=f.name, risk=m["risk"],
                                                             base=str(BASE)), encoding="utf-8")
        m["versions"].append({"v": v, "file": f.name, "sha": _sha(code), "source": source, "at": _now(),
                              "static": st})
        m.update(version=v, static=st, skills=st["skills"], status="proposed" if st["ok"] else "rejected")
        _save(m)
        _history(n, "proposed" if st["ok"] else "rejected", version=v, source=source, problems=st["problems"][:5])
        if st["ok"]:
            sandbox_test(n)
        return get(n) or m


# ---- главный вход ----------------------------------------------------------------------------------------------------

def discover(text: str, request: str = "") -> dict:
    """Просьба без готовой команды -> что делать. {"kind", "say", ...}:
    question | forbidden | skill | combo | proposal | no_draft | rejected."""
    c = clarify(text)
    if "question" in c:
        return {"kind": "question", "say": c["question"]}
    goal = c["goal"]
    risk = goal_risk(goal)
    if risk == R4:
        return {"kind": "forbidden", "say": "Такой способ я искать не буду: деньги, пароли и коды, экзамены — только вы сами."}
    ex = existing(goal)
    if ex["kind"]:
        cmds = [s[0] for s in ex["steps"]]
        say = (f"Готовая команда уже есть: «{cmds[0]}»." if ex["kind"] == "skill" else
               "Это можно сделать готовыми командами по очереди: " + ", затем ".join(f"«{x}»" for x in cmds) + ".")
        return {"kind": ex["kind"], "say": say, "steps": ex["steps"], "risk": ex["risk"], "goal": goal}
    found = explore(goal)
    found["similar"] = ex.get("similar", [])
    m = propose(goal, c["success"], risk, found, request or text)
    return {"kind": "proposal" if m["status"] in ("proposed", "tested", "failed_test", "installed") else m["status"],
            "n": m["n"], "say": say_proposal(m), "goal": goal, "risk": m["risk"]}


RISK_WORDS = {R0: "только читает", R1: "обратимое действие", R2: "меняет данные на ноутбуке — спросит «да»",
              R3: "уходит наружу — спросит «да»", R4: "запрещено"}


def say_proposal(m: dict) -> str:
    n = m["n"]
    if m["status"] == "no_draft":
        return (f"Готовой команды для «{m['goal']}» нет, и черновик способа написать не смог ({m.get('reason', '')}). "
                f"Записал задачу разработчику.")
    if m["status"] == "rejected":
        probs = "; ".join((m.get("static") or {}).get("problems", [])[:2])
        return f"Готовой команды нет. Черновик способа №{n} отклонил проверкой кода: {probs}. Подключать нечего."
    sb = m.get("sandbox") or {}
    test = ("проверка в песочнице пройдена" if sb.get("ok") else
            "проверку в песочнице не прошёл: " + "; ".join(sb.get("problems", [])[:2]) if sb else "в песочнице ещё не проверен")
    where = ""
    f = m.get("findings") or {}
    if f.get("control") and f.get("window"):
        where = f" Нашёл в окне «{f['window']['title'][:40]}» элемент «{f['control']['name']}»."
    if m["status"] == "installed":
        return f"Способ №{n} для «{m['goal']}» уже подключён."
    tail = f" Подключить — скажите «подключи способ {n}»." if sb.get("ok") else ""
    return (f"Готовой команды нет, но я нашёл способ.{where} Предлагаю способ №{n}: «{m['goal']}». "
            f"Риск {m['risk']} ({RISK_WORDS.get(m['risk'], '')}), {test}.{tail}")


# ---- 7. подключение и откат ------------------------------------------------------------------------------------------

def _module(n: int) -> str:
    return f"cand_{n}"


def _unload(n: int) -> None:
    mod = _module(n)
    core._LONG_OK.difference_update({s.name for s in core.SKILLS if s.module == mod})
    core.SKILLS[:] = [s for s in core.SKILLS if s.module != mod]
    sys.modules.pop(f"jarvis_candidate_{n}", None)


def _load(n: int, path: Path) -> list[str]:
    """Загрузить проверенный файл способа в core.SKILLS (модуль cand_N). Ошибка — навыки способа убираются."""
    _unload(n)
    prev = core._current_module
    core._current_module = _module(n)
    try:
        spec = importlib.util.spec_from_file_location(f"jarvis_candidate_{n}", path)
        mod = importlib.util.module_from_spec(spec)
        sys.modules[spec.name] = mod
        spec.loader.exec_module(mod)
    except Exception:
        _unload(n)
        raise
    finally:
        core._current_module = prev
    core.SKILLS.sort(key=lambda s: s.priority)
    names = [s.name for s in core.SKILLS if s.module == _module(n)]
    # Шаблоны способа — точные якорные фразы, часто длиннее 5 слов: без _LONG_OK их забрал бы app.press / apps.search.
    core._LONG_OK.update(names)
    return names


def install(n: int, *, owner_said_yes: bool = False) -> dict:
    """Подключить способ N. Только после «да» владельца и только если песочница прошла на этой самой версии."""
    with _LOCK:
        m = get(n)
        if not m:
            return {"ok": False, "say": f"Способа №{n} нет."}
        if not owner_said_yes:
            return {"ok": False, "say": "Подключаю только после вашего «да»."}
        if m["status"] == "installed":
            return {"ok": True, "say": f"Способ №{n} уже подключён."}
        if m["status"] in ("rejected", "no_draft") or not m.get("version"):
            return {"ok": False, "say": f"Способ №{n} подключить нельзя: он не прошёл проверку кода."}
        path = _version_file(m, m["version"])
        code = path.read_text(encoding="utf-8")
        sb = m.get("sandbox") or {}
        if not (sb.get("ok") and sb.get("sha") == _sha(code)):
            sb = sandbox_test(n)
            m = get(n)
        if not sb.get("ok"):
            return {"ok": False, "say": f"Способ №{n} не прошёл проверку в песочнице: "
                                        + "; ".join(sb.get("problems", [])[:2]) + ". Не подключаю."}
        installed_dir().mkdir(parents=True, exist_ok=True)
        target = installed_dir() / f"{_module(n)}.py"
        backup = target.read_text(encoding="utf-8") if target.exists() else None
        target.write_text(code, encoding="utf-8")
        try:
            skills = _load(n, target)
        except Exception as e:  # noqa: BLE001 — не загрузился: вернуть как было
            log.exception("capability install %s", n)
            if backup is None:
                target.unlink(missing_ok=True)
            else:
                target.write_text(backup, encoding="utf-8")
            return {"ok": False, "say": f"Способ №{n} не загрузился ({e.__class__.__name__}). Ничего не подключил."}
        m["installed"].append({"v": m["version"], "sha": _sha(code), "at": _now()})
        m.update(status="installed", installed_version=m["version"], installed_sha=_sha(code), skills=skills)
        _save(m)
        _history(n, "installed", version=m["version"], sha=_sha(code))
        return {"ok": True, "skills": skills, "version": m["version"],
                "say": f"Подключил способ №{n} (версия {m['version']}). Теперь можно сказать «{m['goal']}». "
                       f"Откатить — «откати способ {n}»."}


def rollback(n: int) -> dict:
    """Откат: прошлая подключённая версия, если была, иначе способ отключается. Черновик остаётся."""
    with _LOCK:
        m = get(n)
        if not m:
            return {"ok": False, "say": f"Способа №{n} нет."}
        if m["status"] != "installed":
            return {"ok": False, "say": f"Способ №{n} не подключён — откатывать нечего."}
        target = installed_dir() / f"{_module(n)}.py"
        cur = m.get("installed_version")
        stack = list(m.get("installed") or [])            # стек подключений: откат снимает текущую версию с вершины
        while stack and stack[-1]["v"] == cur:
            stack.pop()
        prev = stack[-1] if stack else None
        m["installed"] = stack
        _unload(n)
        if prev and _version_file(m, prev["v"]).exists():
            code = _version_file(m, prev["v"]).read_text(encoding="utf-8")
            if _sha(code) == prev["sha"] and static_check(code, n)["ok"]:
                target.write_text(code, encoding="utf-8")
                _load(n, target)
                m.update(installed_version=prev["v"], installed_sha=prev["sha"])
                _save(m)
                _history(n, "rollback", to_version=prev["v"])
                return {"ok": True, "say": f"Откатил способ №{n} к версии {prev['v']}."}
        target.unlink(missing_ok=True)
        m.update(status="rolled_back", installed_version=None, installed_sha=None)
        _save(m)
        _history(n, "rollback", to_version=None)
        return {"ok": True, "say": f"Откатил: способ №{n} отключён. Черновик остался, подключить снова — «подключи способ {n}»."}


def load_installed() -> list[str]:
    """При старте (plugins/capability.py): подключённые способы, у которых файл не подменён и код проходит проверку."""
    loaded = []
    for m in proposals("installed"):
        n = m["n"]
        path = installed_dir() / f"{_module(n)}.py"
        try:
            code = path.read_text(encoding="utf-8")
        except OSError:
            continue
        if _sha(code) != m.get("installed_sha") or not static_check(code, n)["ok"]:
            log.warning("capability: способ %s изменён или не проходит проверку — не загружаю", n)
            _history(n, "load_refused")
            continue
        try:
            loaded += _load(n, path)
        except Exception:  # noqa: BLE001
            log.exception("capability load %s", n)
    return loaded


# ---- вход из Gemini-агента (вместо голого report_to_claude) ----------------------------------------------------------

def agent_report(task: str, steps: list[dict], problem: str) -> dict:
    """Агент не нашёл навык: сначала поиск способа, потом запись разработчику (с номером способа).
    -> {"id": запись claude_bridge, "say": что сказать модели/владельцу, "kind", "proposal"}."""
    try:
        res = discover(task, request=task)
    except Exception as e:  # noqa: BLE001
        log.exception("capability discover from agent")
        res = {"kind": "error", "say": f"Поиск способа не удался: {e.__class__.__name__}"}
    rec: dict = {}
    # агент уже решил, что не справился: запись разработчику пишется всегда — общий шаблон («включи …») мог «найтись»,
    # хотя навыка на самом деле нет; найденная команда идёт в запись подсказкой
    if True:
        try:
            import claude_bridge
            rec = claude_bridge.add("agent", problem, {
                "request": task, "capability": res["kind"], "proposal": res.get("n"),
                "found": [c for c, _ in res.get("steps", [])][:3],
                "steps": [f"{s.get('tool')}(«{s.get('command', '')}») → {'ок' if s.get('ok') else 'НЕ получилось'}"
                          for s in steps]})
        except Exception:  # noqa: BLE001
            log.exception("capability → claude_bridge")
    return {"id": rec.get("id", ""), "say": res["say"], "kind": res["kind"], "proposal": res.get("n")}
