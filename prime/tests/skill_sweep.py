"""Прогон КАЖДОГО навыка в песочнице: все примеры команд, все языки, без единого реального действия.

Запускается как отдельный процесс (его запускает test_stage54_skill_sweep.py) и печатает JSON-отчёт.
До загрузки плагинов подменяется всё, что может задеть реальный мир: клавиатура и мышь, WinAPI (ctypes.windll),
COM/pycaw, процессы, сеть (даже localhost — чтобы не трогать запущенного Джарвиса), удаление/запись файлов вне
временной папки, браузер, потоки (запуск фоновых дел), паузы.

Отчёт: какие навыки упали с исключением, зависли, вернули не текст или показали пользователю «сырую» ошибку.
"""
import builtins
import io
import json
import os
import shutil
import sys
import tempfile
import threading
import time
import traceback
from pathlib import Path
from unittest.mock import MagicMock

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "prime" / "tests"))
os.chdir(ROOT)

SANDBOX = Path(tempfile.mkdtemp(prefix="jv-sweep-")).resolve()
BLOCKED: list[str] = []          # что песочница не дала сделать (для отчёта: «навык пытался X»)
REAL_THREAD_START = threading.Thread.start
REAL_OPEN = builtins.open
REAL_SLEEP = time.sleep


def blocked(what: str) -> None:
    BLOCKED.append(what)


def inside(path) -> bool:
    try:
        return Path(os.fspath(path)).resolve().is_relative_to(SANDBOX) or Path(os.fspath(path)).resolve().is_relative_to(Path(tempfile.gettempdir()).resolve())
    except (OSError, ValueError, TypeError):
        return False


# --- 1. модули, которых нельзя касаться (до любых импортов проекта) ---------------------------------------------
for name in ("keyboard", "pyautogui", "pynput", "pynput.mouse", "pynput.keyboard", "win32gui", "win32api", "win32con",
             "win32process", "win32com", "win32com.client", "win32clipboard", "pycaw", "pycaw.pycaw", "comtypes",
             "comtypes.client", "screen_brightness_control", "wmi", "pywhatkit", "pyperclip", "pystray"):
    sys.modules[name] = MagicMock(name=name)

sys.modules["pynput.mouse"].Controller.return_value.position = (500, 400)
import ctypes  # noqa: E402

class _Fn:
    """Функция WinAPI в песочнице: ничего не делает и возвращает 0 («нет окна / пустой буфер / ошибка»)."""
    argtypes = restype = errcheck = None

    def __call__(self, *a, **k):
        return 0


class _FakeDll:
    def __getattr__(self, name):
        fn = _Fn()
        setattr(self, name, fn)
        return fn


class _FakeWin:
    def __getattr__(self, name):
        dll = _FakeDll()
        setattr(self, name, dll)
        return dll


ctypes.windll = _FakeWin()
ctypes.WinDLL = lambda *a, **k: _FakeDll()
ctypes.oledll = _FakeWin()

# --- 2. процессы, оболочка, браузер -----------------------------------------------------------------------------
import subprocess  # noqa: E402
import webbrowser  # noqa: E402


class FakePopen:
    def __init__(self, args=None, *a, **k):
        blocked(f"subprocess: {args if isinstance(args, str) else ' '.join(map(str, args or []))[:80]}")
        text = bool(k.get("text") or k.get("universal_newlines") or k.get("encoding"))
        self._empty = "" if text else b""
        self.returncode, self.pid = 0, 1
        self.stdout, self.stderr, self.stdin = (io.StringIO("") if text else io.BytesIO(b"")), (io.StringIO("") if text else io.BytesIO(b"")), io.BytesIO()

    def communicate(self, *a, **k):
        return self._empty, self._empty

    def wait(self, *a, **k):
        return 0

    def poll(self):
        return 0

    def kill(self):
        pass

    terminate = kill

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


def fake_run(args, *a, **k):
    blocked(f"subprocess.run: {args if isinstance(args, str) else ' '.join(map(str, args))[:80]}")
    text = bool(k.get("text") or k.get("universal_newlines") or k.get("encoding"))
    return subprocess.CompletedProcess(args, 0, "" if text else b"", "" if text else b"")


subprocess.Popen = FakePopen
subprocess.run = fake_run
subprocess.call = lambda *a, **k: (blocked("subprocess.call"), 0)[1]
subprocess.check_call = subprocess.call
subprocess.check_output = lambda *a, **k: (blocked("subprocess.check_output"), "" if (k.get("text") or k.get("universal_newlines") or k.get("encoding")) else b"")[1]
os.system = lambda cmd: (blocked(f"os.system: {cmd}"), 0)[1]
os.startfile = lambda path, *a, **k: blocked(f"os.startfile: {path}")
os.popen = lambda cmd, *a, **k: (blocked(f"os.popen: {cmd}"), io.StringIO(""))[1]
os.kill = lambda pid, sig: blocked(f"os.kill {pid}")
REAL_EXIT = os._exit
os._exit = lambda code=0: blocked("os._exit")
webbrowser.open = webbrowser.open_new = webbrowser.open_new_tab = lambda url, *a, **k: (blocked(f"webbrowser: {url}"), True)[1]
sys.exit = lambda *a: blocked("sys.exit")                                    # type: ignore[assignment]

# --- 3. файлы: удалять и писать можно только во временной папке ---------------------------------------------------
_real = {n: getattr(os, n) for n in ("remove", "unlink", "rmdir", "rename", "replace")}


def guard1(real, label):
    def f(path, *a, **k):
        if inside(path):
            return real(path, *a, **k)
        blocked(f"{label}: {path}")
    return f


for _n in ("remove", "unlink", "rmdir"):
    setattr(os, _n, guard1(_real[_n], f"os.{_n}"))
for _n in ("rename", "replace"):
    _r = _real[_n]
    setattr(os, _n, lambda src, dst, *a, _r=_r, _n=_n, **k: _r(src, dst, *a, **k) if inside(src) and inside(dst) else blocked(f"os.{_n}: {src}"))
_rmtree, _move = shutil.rmtree, shutil.move
shutil.rmtree = lambda p, *a, **k: _rmtree(p, *a, **k) if inside(p) else blocked(f"rmtree: {p}")
shutil.move = lambda s, d, *a, **k: _move(s, d, *a, **k) if inside(s) and inside(d) else blocked(f"move: {s}")
_copyfile, _copy, _copy2 = shutil.copyfile, shutil.copy, shutil.copy2
shutil.copyfile = lambda s, d, *a, **k: _copyfile(s, d, *a, **k) if inside(d) else blocked(f"copy to {d}")
shutil.copy = lambda s, d, *a, **k: _copy(s, d, *a, **k) if inside(d) else blocked(f"copy to {d}")
shutil.copy2 = lambda s, d, *a, **k: _copy2(s, d, *a, **k) if inside(d) else blocked(f"copy to {d}")


def guarded_open(file, mode="r", *a, **k):
    writing = any(c in mode for c in "wax+")
    if writing and isinstance(file, (str, bytes, os.PathLike)) and not inside(file):
        blocked(f"open(write): {file}")
        return io.StringIO() if "b" not in mode else io.BytesIO()
    return REAL_OPEN(file, mode, *a, **k)


builtins.open = guarded_open
io.open = guarded_open

# --- 4. сеть: ничего наружу, и ничего на localhost (там живой Джарвис) -----------------------------------------------
import socket  # noqa: E402


def no_net(*a, **k):
    blocked("network")
    raise OSError("песочница: сети нет")


LIVE_NET = os.environ.get("SWEEP_NET") == "1"       # настоящий интернет: только публичные адреса, ни localhost, ни домашняя сеть (ТВ, роутер)
if LIVE_NET:
    import ipaddress

    _real_connect, _real_connect_ex = socket.socket.connect, socket.socket.connect_ex

    def _public(addr) -> bool:
        try:
            ip = ipaddress.ip_address(addr[0])
        except (ValueError, TypeError, IndexError):
            return False
        return not (ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_multicast or ip.is_reserved or ip.is_unspecified)

    def _guard_connect(self, addr):
        if isinstance(addr, tuple) and not _public(addr):
            blocked(f"network (private): {addr[0]}")
            raise OSError("песочница: локальная сеть закрыта")
        return _real_connect(self, addr)

    def _guard_connect_ex(self, addr):
        if isinstance(addr, tuple) and not _public(addr):
            blocked(f"network (private): {addr[0]}")
            return 111
        return _real_connect_ex(self, addr)

    socket.socket.connect = _guard_connect              # type: ignore[assignment]
    socket.socket.connect_ex = _guard_connect_ex        # type: ignore[assignment]
else:
    socket.socket.connect = no_net                      # type: ignore[assignment]
    socket.socket.connect_ex = lambda *a, **k: (blocked("network"), 111)[1]   # type: ignore[assignment]
    socket.create_connection = no_net
    socket.getaddrinfo = no_net

# --- 5. потоки не запускаем (фоновые дела записываем), паузы укорачиваем -----------------------------------------------
STARTED_THREADS: list[str] = []


def fake_start(self):
    if self.name.startswith(("ThreadPoolExecutor", "asyncio_")):      # рабочие пулов нужны самим навыкам (параллельный сбор данных)
        return REAL_THREAD_START(self)
    STARTED_THREADS.append(self.name)


threading.Thread.start = fake_start                   # type: ignore[assignment]
_real_join = threading.Thread.join
threading.Thread.join = lambda self, timeout=None: _real_join(self, timeout) if self.is_alive() or self._started.is_set() else None   # type: ignore[assignment]
time.sleep = lambda s: REAL_SLEEP(min(float(s), 0.01))

# --- 6. проект ----------------------------------------------------------------------------------------------------------
import core  # noqa: E402

import test_stage36_wayvel_plus as s36  # noqa: E402

TMP = s36.setup()
core.CONFIG["engine"] = {"enabled": False}
# Прежние наборы проверяют вопрос «да» перед каждым действием — режим [autonomy] ask_only_external = false.
# Новое правило по умолчанию (спрашивать только перед отправкой) проверяет тест 109 явно.
core.CONFIG.setdefault("autonomy", {})["ask_only_external"] = False
SAID: list[str] = []
core.speak = lambda text, lang="ru", urgent=False: SAID.append(str(text))
core.emit = lambda event: None
import study  # noqa: E402

study.ROOT, study.TRASH = SANDBOX / "lessons", SANDBOX / "lessons" / "_trash"
try:
    import memory  # noqa: E402
    memory.DB = SANDBOX / "memory.db"
except Exception:  # noqa: BLE001
    pass

# навыки, которые по замыслу передают фразу дальше (возвращают None), и навыки-ловушки
ROUTE_ONLY = {"game.key", "llm.chat"}
HEAVY = {"pro.doctor", "batch2.system", "pc.optimize", "tg.dictate"}      # честно долгие: сканируют систему / ждут окно
KNOWN_SHADOWED = {("music.play", "Включи Imagine Dragons")}                   # раньше берёт apps.music (то же действие)
RAW_ERROR_MARKERS = ("Traceback", "Exception", "KeyError", "AttributeError", "TypeError", "NoneType", "object has no attribute",
                     "MagicMock", "<function", "<bound method", "<coroutine")


# app.submit / app.ask действуют, только когда спереди поле или чат ИИ; без окна фраза честно уходит в облачный мозг
# (в песочнице без сети он отвечает по-разному долго). Их маршрут проверяет стадия 63 на поддельных окнах.
ROUTE_SKIP = {"game.key", "app.submit", "app.ask"}


def _equivalent(want: str, got: str) -> bool:
    """Навык может честно передать работу своему «двойнику» (одно и то же действие под другим именем)."""
    return want.split(".")[0] == got.split(".")[0] and got != ""


def run_one(sk, lang: str, example: str) -> dict:
    n = core.normalize(example, lang)
    m = None
    for p in sk.patterns.get(lang, []):
        m = p.search(n)
        if m:
            break
    rec = {"skill": sk.name, "lang": lang, "example": example, "status": "ok"}
    if m is None and (sk.name, example) in KNOWN_SHADOWED:
        return rec
    if m is None:
        rec["status"] = "no_match"            # пример не подходит под шаблон своего же навыка
        return rec
    ctx = core.Ctx(text=example, lang=lang, source="текст", config=core.CONFIG, match=m, norm=n)
    box: dict = {}

    def target():
        try:
            box["reply"] = sk.handler(ctx)
        except BaseException as e:  # noqa: BLE001
            box["tb"] = traceback.format_exc(limit=6)
            reply = core.skill_failed(sk, ctx, e)          # то же, что скажет пользователю core.route
            if reply.startswith("Ошибка в навыке"):
                box["exc"] = e
            else:
                box["reply"] = reply                       # «нет интернета» — нормальный ответ, а не сбой

    th = threading.Thread(target=target, daemon=True, name="sweep")
    t0 = time.monotonic()
    REAL_THREAD_START(th)
    th.join(60 if sk.name in HEAVY else 10)
    rec["secs"] = round(time.monotonic() - t0, 2)
    if th.is_alive():
        rec["status"] = "hung"
        frame = sys._current_frames().get(th.ident)
        rec["trace"] = "".join(traceback.format_stack(frame)[-5:])[-900:] if frame else ""
    elif "exc" in box:
        rec["status"], rec["error"], rec["trace"] = "exception", f"{type(box['exc']).__name__}: {box['exc']}"[:300], box["tb"][-900:]
    else:
        reply = box.get("reply")
        if reply is not None and not isinstance(reply, str):
            rec["status"], rec["error"] = "bad_return", f"вернул {type(reply).__name__}"
        elif isinstance(reply, str) and any(x in reply for x in RAW_ERROR_MARKERS):
            rec["status"], rec["error"] = "raw_error_in_reply", reply[:200]
        else:
            rec["reply"] = (reply or "")[:200]
    core.PENDING.clear()
    return rec


def main() -> None:
    rows: list[dict] = []
    for sk in core.SKILLS:
        for lang, examples in (sk.examples or {}).items():
            for ex in examples:
                if sk.name in ROUTE_ONLY:
                    continue
                rows.append(run_one(sk, lang, ex))
    bad = [r for r in rows if r["status"] != "ok"]
    if os.environ.get("SWEEP_DUMP"):
        with REAL_OPEN(os.environ["SWEEP_DUMP"], "w", encoding="utf-8") as f:      # отчёт для человека: мимо песочницы
            json.dump(rows, f, ensure_ascii=False, indent=1)
    # фаза 2: настоящий core.route — тот же путь, что у голоса и текста (перехватчики, цепочки, приоритеты, передача фразы дальше)
    wrong_route: list[dict] = []
    if os.environ.get("SWEEP_ROUTE", "1") == "1":
        for sk in core.SKILLS:
            if sk.name in ROUTE_ONLY or sk.name in ROUTE_SKIP:
                continue
            for lang, examples in (sk.examples or {}).items():
                for ex in examples:
                    core.PENDING.clear()
                    core.LAST_ACTION.clear()
                    try:
                        core._FRAGMENT.clear()
                    except Exception:  # noqa: BLE001
                        pass
                    box: dict = {}

                    def go():
                        try:
                            box["reply"] = core.route(ex, lang, "текст", core.CONFIG)
                        except BaseException as e:  # noqa: BLE001
                            box["exc"] = f"{type(e).__name__}: {e}"[:200]

                    th = threading.Thread(target=go, daemon=True, name="sweep-route")
                    REAL_THREAD_START(th)
                    th.join(60 if sk.name in HEAVY else 12)
                    got = core.LAST_ACTION.get("skill", "")
                    if th.is_alive():
                        wrong_route.append({"skill": sk.name, "lang": lang, "example": ex, "got": "hung"})
                    elif "exc" in box:
                        wrong_route.append({"skill": sk.name, "lang": lang, "example": ex, "got": box["exc"]})
                    elif got != sk.name and (sk.name, ex) not in KNOWN_SHADOWED and not _equivalent(sk.name, got):
                        wrong_route.append({"skill": sk.name, "lang": lang, "example": ex, "got": got or "(мозг/ничего)"})
        core.PENDING.clear()
    out = {"wrong_route": wrong_route, "skills": len(core.SKILLS), "runs": len(rows), "bad": bad, "blocked": sorted(set(BLOCKED))[:200],
           "blocked_count": len(BLOCKED), "threads_not_started": len(STARTED_THREADS),
           "slowest": sorted(({"skill": r["skill"], "secs": r["secs"]} for r in rows if "secs" in r), key=lambda x: -x["secs"])[:5]}
    sys.stdout.write("\n@@REPORT@@" + json.dumps(out, ensure_ascii=False) + "\n")
    sys.stdout.flush()
    REAL_EXIT(0)


if __name__ == "__main__":
    main()
