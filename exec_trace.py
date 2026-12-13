"""Журнал выполнения команды и карта компонентов — для нейросферы и «инспектора команд» (web/v4).

Ничего не выдумывается:
  • этапы команды берутся из того, что реально произошло в core.handle: понимание (interpreter.LAST, если ИИ звали
    в этой команде), навык (core.LAST_ACTION), действия Nova, инструменты мозга, вызовы ИИ (cloud.chat и провайдеры
    оркестратора отмечают себя здесь сами), вердикт проверки, ответ;
  • библиотеки навыка — то, что функция навыка действительно использует по коду: импорты внутри функции и импорты
    модуля, на которые она ссылается (разбор исходника, ast). Версия — из установленного пакета (importlib.metadata).
    Это статический анализ, а не перехват вызовов: так и подписано (`how: "код навыка"`);
  • вызов ИИ: провайдер, модель, время, удалось ли, токены (если API их вернул). Тексты запросов и ключи не пишутся.
Нет данных — поле пустое и помечено «нет данных», а не придумано.

Хранится data/exec_traces.jsonl (последние MAX_TRACES), каждое событие уходит в окно (core.emit type=trace…).
"""
from __future__ import annotations

import ast
import functools
import inspect
import json
import sys
import threading
import time
import uuid
from pathlib import Path
from typing import Optional

import core

MAX_TRACES = 300
PATH: Optional[Path] = None
_LOCAL = threading.local()
_LOCK = threading.Lock()
BASE = Path(__file__).resolve().parent


def _p() -> Path:
    return PATH or core.DATA / "exec_traces.jsonl"


def current() -> Optional[dict]:
    return getattr(_LOCAL, "trace", None)


def _emit(kind: str, **data) -> None:
    try:
        core.emit({"type": kind, **data})
    except Exception:  # noqa: BLE001 — окно не открыто: журнал всё равно пишется
        pass


def begin(text: str, source: str, lang: str) -> dict:
    t = {"id": uuid.uuid4().hex[:12], "ts": time.time(), "text": (text or "")[:300], "source": source, "lang": lang,
         "stages": [], "apis": [], "status": "running"}
    _LOCAL.trace = t
    stage("input", "Команда получена", "ok", detail={"канал": source, "язык": lang})
    _emit("trace.begin", id=t["id"], text=t["text"], source=source)
    return t


def stage(kind: str, title: str, status: str = "ok", ms: Optional[float] = None, component: str = "",
          detail: Optional[dict] = None) -> None:
    t = current()
    if t is None:
        return
    st = {"kind": kind, "title": title, "status": status, "at": round(time.time() - t["ts"], 3),
          "ms": None if ms is None else round(ms, 1), "component": component, "detail": detail or {}}
    t["stages"].append(st)
    _emit("trace.step", id=t["id"], step=st)


def api_call(provider: str, model: str, ms: float, ok: bool, purpose: str = "", tokens: Optional[dict] = None,
             error: str = "") -> None:
    """Вызов ИИ-провайдера. Без текста запроса и ключей: только кто, какая модель, сколько длилось и чем кончилось."""
    t = current()
    if t is None:
        return
    rec = {"provider": provider, "model": model, "ms": round(ms, 1), "ok": ok, "purpose": purpose,
           "tokens": tokens or {}, "error": (error or "")[:160]}
    t["apis"].append(rec)
    stage("api", f"ИИ: {provider}", "ok" if ok else "error", ms, component=f"api:{provider}",
          detail={"модель": model, "зачем": purpose or "нет данных", **({"ошибка": rec["error"]} if error else {}),
                  **({"токены": tokens} if tokens else {})})


# ---------- навык → его код → библиотеки ----------

@functools.lru_cache(maxsize=1)
def _dists() -> dict[str, list[str]]:
    from importlib import metadata
    try:
        return metadata.packages_distributions()
    except Exception:  # noqa: BLE001
        return {}


@functools.lru_cache(maxsize=512)
def library_info(top: str) -> dict:
    """{"name", "kind": package|stdlib|jarvis, "dist", "version"} по имени модуля верхнего уровня."""
    from importlib import metadata
    if top in sys.stdlib_module_names:
        return {"name": top, "kind": "stdlib", "dist": "", "version": f"Python {sys.version.split()[0]}"}
    if (BASE / f"{top}.py").exists() or (BASE / top / "__init__.py").exists():
        return {"name": top, "kind": "jarvis", "dist": "", "version": ""}
    dists = _dists().get(top, [])
    ver = ""
    for d in dists:
        try:
            ver = metadata.version(d)
            break
        except metadata.PackageNotFoundError:
            continue
    return {"name": top, "kind": "package" if dists else "unknown", "dist": dists[0] if dists else "", "version": ver}


def _imports(tree: ast.AST) -> dict[str, str]:
    """{имя в коде: модуль верхнего уровня} для import / from … import."""
    out = {}
    for n in ast.walk(tree):
        if isinstance(n, ast.Import):
            for a in n.names:
                out[(a.asname or a.name).split(".")[0]] = a.name.split(".")[0]
        elif isinstance(n, ast.ImportFrom) and n.module and not n.level:
            for a in n.names:
                out[a.asname or a.name] = n.module.split(".")[0]
    return out


@functools.lru_cache(maxsize=1024)
def _skill_libs_cached(mod_name: str, func_name: str) -> tuple:
    mod = sys.modules.get(mod_name)
    fn = getattr(mod, func_name, None) if mod else None
    if fn is None:
        return ()
    try:
        mtree = ast.parse(Path(inspect.getsourcefile(mod)).read_text(encoding="utf-8"))
    except (OSError, TypeError, SyntaxError):
        return ()
    funcs = {n.name: n for n in mtree.body if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))}
    # функция навыка и функции этого же модуля, которые она вызывает (до двух уровней): там обычно и есть работа
    seen, todo, trees = set(), [func_name], []
    for _ in range(3):
        nxt = []
        for name in todo:
            if name in seen or name not in funcs:
                continue
            seen.add(name)
            trees.append(funcs[name])
            nxt += [c.func.id for c in ast.walk(funcs[name]) if isinstance(c, ast.Call) and isinstance(c.func, ast.Name)]
        todo = nxt
    if not trees:
        return ()
    used, local = set(), {}
    for ftree in trees:
        used |= {n.id for n in ast.walk(ftree) if isinstance(n, ast.Name)} | \
                {n.value.id for n in ast.walk(ftree) if isinstance(n, ast.Attribute) and isinstance(n.value, ast.Name)}
        local.update(_imports(ftree))
    module_level = {k: v for k, v in _imports(mtree).items() if k in used}
    tops = sorted(set(local.values()) | set(module_level.values()))
    return tuple(tops)


def skill_libraries(skill_name: str) -> list[dict]:
    sk = next((s for s in core.SKILLS if s.name == skill_name), None)
    fn = getattr(sk, "handler", None) or getattr(sk, "fn", None) if sk else None
    if fn is None:
        return []
    return [library_info(t) for t in _skill_libs_cached(fn.__module__, fn.__name__)]


def skill_module(skill_name: str) -> str:
    sk = next((s for s in core.SKILLS if s.name == skill_name), None)
    fn = getattr(sk, "handler", None) or getattr(sk, "fn", None) if sk else None
    return getattr(fn, "__module__", "") or ""


# ---------- конец команды ----------

def finish(reply: str, last_action: dict, started: float, interp: Optional[dict] = None) -> Optional[dict]:
    t = current()
    if t is None:
        return None
    try:
        _finish(t, reply, last_action, started, interp)
    finally:
        _LOCAL.trace = None
    save(t)
    _emit("trace.end", trace=t)
    return t


def _finish(t: dict, reply: str, last_action: dict, started: float, interp: Optional[dict]) -> None:
    if interp and float(interp.get("at") or 0) >= started:
        t["stages"].insert(1, {"kind": "interpret", "title": "Понимание фразы (ИИ)", "status": "ok",
                               "at": round(float(interp["at"]) - t["ts"], 3), "ms": interp.get("ms"),
                               "component": f"api:{str(interp.get('model') or '').split('/')[0] or 'interpreter'}",
                               "detail": {"понял как": interp.get("kind", ""), "команда": str(interp.get("command", ""))[:200],
                                          "модель": interp.get("model", "") or "нет данных"}})
    sk = last_action.get("skill", "") or ""
    if sk:
        names = [s for s in sk.split(",") if s]
        for name in names[:6]:
            libs = skill_libraries(name)
            stage("skill", f"Навык {name}", "error" if last_action.get("failed") else "ok", component=f"skill:{name}",
                  detail={"модуль": skill_module(name) or "нет данных"})
            if libs:
                stage("libraries", f"Библиотеки навыка {name}", "ok", component=f"skill:{name}",
                      detail={"how": "код навыка (статический разбор)",
                              "список": [f"{x['name']} {x['version']}".strip() + ("" if x["kind"] != "jarvis" else " (модуль Джарвиса)")
                                         for x in libs]})
    tools = last_action.get("tools") or ""
    if tools:
        stage("tools", "Инструменты мозга", "ok", component="brain", detail={"вызваны": str(tools)[:300]})
    v = last_action.get("verdict")
    vs = getattr(v, "status", None) or (v.get("status") if isinstance(v, dict) else v) or ""
    if vs:
        stage("validate", "Проверка результата", "ok" if vs in ("verified", "success") else
              "error" if vs in ("failed", "needs_user") else "warn", component="verify", detail={"вердикт": str(vs)})
    else:
        stage("validate", "Проверка результата", "none", component="verify", detail={"вердикт": "нет данных (навык не проверяет мир)"})
    stage("reply", "Ответ", "error" if last_action.get("failed") else "ok", component="reply", detail={"текст": (reply or "")[:300]})
    t.update(status="failed" if last_action.get("failed") else "done", secs=last_action.get("secs"), skill=sk,
             reply=(reply or "")[:300], by="nova" if last_action.get("turn") else "brain" if tools else "skill" if sk else "rules")


def save(t: dict) -> None:
    with _LOCK:
        p = _p()
        lines = p.read_text(encoding="utf-8").splitlines() if p.exists() else []
        lines.append(json.dumps(t, ensure_ascii=False))
        lines = lines[-MAX_TRACES:]
        tmp = p.with_suffix(".tmp")
        tmp.write_text("\n".join(lines) + "\n", encoding="utf-8")
        tmp.replace(p)


def traces(limit: int = 50, q: str = "") -> list[dict]:
    p = _p()
    if not p.exists():
        return []
    out = []
    for ln in reversed(p.read_text(encoding="utf-8").splitlines()):
        try:
            t = json.loads(ln)
        except ValueError:
            continue
        if q and q.lower() not in (t.get("text", "") + " " + t.get("skill", "") + " " + t.get("reply", "")).lower():
            continue
        out.append(t)
        if len(out) >= limit:
            break
    return out


def get(trace_id: str) -> Optional[dict]:
    return next((t for t in traces(MAX_TRACES) if t.get("id") == trace_id), None)


# ---------- карта компонентов (настоящий реестр) ----------

def graph() -> dict:
    """Узлы и связи из того, что реально загружено: ядро, плагины, навыки (числом), ИИ-провайдеры (с ключом или без),
    библиотеки, которые сейчас загружены в процессе Джарвиса (с версиями), и связи плагин → библиотека по его импортам."""
    nodes, edges = [], []

    def node(i, label, cat, **kw):
        nodes.append({"id": i, "label": label, "cat": cat, **kw})

    node("core", "Ядро Джарвиса", "core", desc="core.route: понимание → навык / Nova / мозг → проверка → ответ")
    for i, label, desc in (("interpreter", "Понимание (ИИ слушает первым)", "interpreter.py"),
                           ("nova", "Nova: действия с проверкой", "nova/"), ("brain", "Мозг: инструменты ИИ", "agent.py"),
                           ("verify", "Проверка результата", "verifiers.py, nova"), ("memory", "Память", "memory_layer.py"),
                           ("approvals", "Одобрения", "approvals.py"), ("autonomy", "Задачи и процессы", "autonomy.py")):
        node(i, label, "system", desc=desc)
        edges.append(["core", i])
    try:
        from orchestrator import providers as pv
        for name in pv.CLASSES:
            try:
                has = bool(pv.CLASSES[name]().has_key())
            except Exception:  # noqa: BLE001
                has = False
            node(f"api:{name}", name, "model", status="настроен" if has else "нет ключа")
            edges.append(["brain", f"api:{name}"])
    except Exception:  # noqa: BLE001
        pass
    plugins: dict[str, int] = {}
    for s in core.SKILLS:
        fn = getattr(s, "handler", None) or getattr(s, "fn", None)
        mod = getattr(fn, "__module__", "") or "?"
        plugins[mod] = plugins.get(mod, 0) + 1
    loaded_tops = {m.split(".")[0] for m in list(sys.modules)}
    libs_seen: set[str] = set()
    for mod, n in sorted(plugins.items()):
        label = mod.replace("jarvis_plugin_", "")
        node(f"plugin:{mod}", label, "plugin", skills=n)
        edges.append(["core", f"plugin:{mod}"])
        m = sys.modules.get(mod)
        try:
            tree = ast.parse(Path(inspect.getsourcefile(m)).read_text(encoding="utf-8")) if m else None
        except (OSError, TypeError, SyntaxError):
            tree = None
        for top in sorted(set(_imports(tree).values())) if tree else []:
            info = library_info(top)
            if info["kind"] not in ("package",) or top not in loaded_tops:
                continue
            if top not in libs_seen:
                libs_seen.add(top)
                node(f"lib:{top}", top, "library", version=info["version"], dist=info["dist"], status="загружена")
            edges.append([f"plugin:{mod}", f"lib:{top}"])
    return {"nodes": nodes, "edges": edges, "counts": {"plugins": len(plugins), "skills": len(core.SKILLS),
                                                       "libraries": len(libs_seen)}}
