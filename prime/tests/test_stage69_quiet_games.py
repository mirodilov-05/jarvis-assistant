"""Stage 69: тихий фон в играх — процессы Джарвиса на самый низкий приоритет, мост WhatsApp без подключения на паузе,
окно засыпает; после игры всё возвращается. Окно Джарвиса на весь экран — не игра.

Песочница skill_sweep: процессы поддельные, сеть не используется, мост WhatsApp не запускается.
"""
import re
import subprocess
import sys
import threading
import types
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "prime" / "tests"))

import skill_sweep  # noqa: E402,F401 — песочница ставится при импорте, до загрузки плагинов

import core  # noqa: E402

FAILS: list[str] = []


def check(name, ok, detail=""):
    print(("OK   " if ok else "FAIL ") + name + (f" — {detail}" if detail and not ok else ""), flush=True)
    if not ok:
        FAILS.append(name)


class FakeProc:
    def __init__(self, pid, prio):
        self.pid, self.prio = pid, prio

    def nice(self, value=None):
        if value is None:
            return self.prio
        self.prio = value


def plug(name):
    if f"jarvis_plugin_{name}" not in sys.modules:
        core.load_plugins()
    return sys.modules[f"jarvis_plugin_{name}"]


def main():
    q = plug("quiet_games")
    wa_real = plug("whatsapp")

    # --- окно Джарвиса на весь экран больше не игра ---
    main_mod = sys.modules["__main__"]
    main_mod._NOT_GAMES = {"explorer.exe"}
    q._teach_game_detector()
    check("pythonw.exe и движок окна — не игры", {"pythonw.exe", "msedgewebview2.exe", "explorer.exe"} <= main_mod._NOT_GAMES)

    # --- игра: приоритеты и WhatsApp ---
    kids = [FakeProc(101, 0x20), FakeProc(102, 0x4000), FakeProc(103, 0x20)]
    q._children = lambda: kids
    import psutil
    real_process = psutil.Process
    psutil.Process = lambda pid: next(k for k in kids if k.pid == pid)
    calls = []
    fake_wa = types.SimpleNamespace(pause_bridge=lambda: calls.append("pause") or True, enabled=lambda: True,
                                    start_bridge=lambda: calls.append("start"))
    sys.modules["jarvis_plugin_whatsapp"] = fake_wa
    try:
        q.STATE.update(on=False, prio={}, wa_paused=False)
        q.game_on()
        check("все процессы Джарвиса на самом низком приоритете", all(k.prio == q.IDLE for k in kids), str([k.prio for k in kids]))
        check("мост WhatsApp без подключения поставлен на паузу", calls == ["pause"], str(calls))
        q.game_on()
        check("второй сигнал игры ничего не ломает", calls == ["pause"] and q.STATE["prio"][101] == 0x20)
        q.game_off()
        check("после игры приоритеты прежние", [k.prio for k in kids] == [0x20, 0x4000, 0x20], str([k.prio for k in kids]))
        check("после игры мост WhatsApp снова запущен", calls == ["pause", "start"], str(calls))
        q.game_off()
        check("повторное «игра закончилась» без последствий", calls == ["pause", "start"])

        # событие game из game_watcher включает и выключает тихий фон (в песочнице потоки не стартуют: выполняем сразу)
        calls.clear()
        check("тихий фон подписан на события", q._on_event in core._listeners)
        real_threading = q.threading
        q.threading = types.SimpleNamespace(Thread=lambda target, **_k: types.SimpleNamespace(start=target))
        try:
            q._on_event({"type": "game", "on": True, "name": "cs2.exe"})
            check("событие game: тихий фон включился", q.STATE["on"] and kids[0].prio == q.IDLE)
            q._on_event({"type": "status", "state": "listening"})
            check("другие события не трогают тихий фон", q.STATE["on"])
            q._on_event({"type": "game", "on": False, "name": ""})
            check("событие game: тихий фон выключился", not q.STATE["on"] and kids[0].prio == 0x20)
        finally:
            q.threading = real_threading
        # подключённый WhatsApp в игре не трогаем
        calls.clear()
        fake_wa.pause_bridge = lambda: False
        q.game_on()
        q.game_off()
        check("подключённый WhatsApp не перезапускается", calls == [], str(calls))
    finally:
        psutil.Process = real_process
        sys.modules["jarvis_plugin_whatsapp"] = wa_real

    # --- мост WhatsApp: пауза и пробуждение без реального node ---
    asked, stopped = [], []
    real_status, real_stop, real_enabled = wa_real.status, wa_real.stop_bridge, wa_real.enabled
    try:
        wa_real.enabled = lambda: True
        wa_real.stop_bridge = lambda: stopped.append(1)
        wa_real.status = lambda wake=False: asked.append(wake) or {"state": "connected"}
        check("подключённый мост в игре не выключается", wa_real.pause_bridge() is False and not stopped)
        wa_real.status = lambda wake=False: asked.append(wake) or {"state": "qr"}
        check("мост, ждущий QR, в игре выключается", wa_real.pause_bridge() is True and stopped == [1] and wa_real._proc.get("paused"))
        asked.clear()
        wa_real.status = lambda wake=False: asked.append(wake) or {"state": "idle"}
        wa_real.start_bridge()
        check("уснувший мост будится за новым QR-кодом", asked == [False, True] and not wa_real._proc.get("paused"), str(asked))
        wa_real.enabled = lambda: False
        check("выключенный WhatsApp не ставится на паузу", wa_real.pause_bridge() is False)
    finally:
        wa_real.status, wa_real.stop_bridge, wa_real.enabled = real_status, real_stop, real_enabled
        wa_real._proc.pop("paused", None)

    # --- окна: засыпают в игре и в фоне ---
    jv = (ROOT / "web" / "jv.js").read_text(encoding="utf-8")
    v2 = (ROOT / "web" / "v2" / "v2.js").read_text(encoding="utf-8")
    check("старое окно не опрашивает видеокарту в игре и в фоне", re.search(r"async function pollHud\(\) \{\s*if \(document\.hidden \|\| QUIET\.on \|\| QUIET\.away\) return;", jv))
    check("старое окно усыпляет сферу по событию game", '"game": S.game = !!ev.on; topbar(); quiet();' in jv.replace("case ", '"').replace('"game":', '"game":'))
    check("новое окно усыпляет сферу по событию game", "case \"game\":" in v2 and "setStatus(S.status); paintWidgets();" in v2 and "JVSphere.pause(on)" in v2)
    check("окна просыпаются, когда с Джарвисом заговорили", 'S.status === "listening"' in jv and 'S.status === "listening"' in v2)
    bridge = (ROOT / "whatsapp-bridge" / "bridge.js").read_text(encoding="utf-8")
    check("мост перестаёт просить QR, если его не сканируют", "DisconnectReason.timedOut && !auth.creds.registered" in bridge and 'searchParams.get("wake")' in bridge)
    for f in ("web/jv.js", "web/v2/v2.js", "whatsapp-bridge/bridge.js"):
        r = subprocess.run(["node", "--check", str(ROOT / f)], capture_output=True, text=True)
        check(f"{f}: синтаксис без ошибок", r.returncode == 0, r.stderr[:200])
    pc = (ROOT / "plugins" / "pc_plus.py").read_text(encoding="utf-8")
    check("буфер обмена в игре не читается", 'core.CONFIG.get("_game_mode")' in pc.split("def _watch_clipboard")[1][:400])

    print(f"\nstage 69: {'OK' if not FAILS else 'FAIL ' + str(len(FAILS))}")
    sys.exit(1 if FAILS else 0)


if __name__ == "__main__":
    threading.excepthook = lambda a: FAILS.append(f"поток: {a.exc_value}")
    main()
