"""Stage 44: the 3D neural core can be used: the page exists with its LIVE bridge, Jarvis starts its server and opens it."""
import re
import sys
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "prime" / "tests"))

import core  # noqa: E402
import test_stage36_wayvel_plus as s36  # noqa: E402

PAGE = (ROOT / "web" / "jarvis_neural_core.html").read_text(encoding="utf-8")


def check(name, ok):
    print(("OK   " if ok else "FAIL ") + name)
    assert ok, name


def test_the_page_is_in_the_project_and_has_the_live_bridge():
    check("it is the neural core page", "NEURAL CORE" in PAGE and "<canvas" in PAGE.lower() or "canvas-container" in PAGE)
    check("the bridge reads the graph's events", all(f"addEventListener('{e}'" in PAGE for e in ("cog.step", "cog.reply", "cog.eval")))
    check("commands go to the graph with a counter that drops stale answers", "fetch('/api/command'" in PAGE and "const mine = (d)" in PAGE)
    check("LIVE and ДЕМО are both shown", "LIVE • PRIME OS" in PAGE and "'ДЕМО'" in PAGE and 'id="live-badge"' in PAGE)
    check("without a backend it falls back to the demo", "runDemoCommand" in PAGE and "if (!bridge.live) { runDemoCommand(cmdText); return; }" in PAGE)
    check("the intro demo plays only when there is no backend", "if (!bridge.live) runDemoCommand('Анализ продаж Q4')" in PAGE)
    check("no answer for 25 s is said, not hung on", "Ядро не ответило за 25 секунд" in PAGE)


def test_every_node_the_graph_lights_is_in_the_sphere():
    src = (ROOT / "prime" / "core" / "cognition.py").read_text(encoding="utf-8")
    nodes = set(re.findall(r'^N_\w+ = "(fn_\w+)"', src, re.M)) | {"fn_parse_intent"}
    missing = sorted(n for n in nodes if f"id: '{n}'" not in PAGE)
    check(f"the sphere has the nodes {sorted(nodes)} (missing: {missing})", not missing)


def test_jarvis_opens_it_and_starts_its_server():
    s36.setup()
    sk = next(s for s in core.SKILLS if s.name == "neural.open")
    for phrase in ("Покажи нейроядро", "Открой сферу", "Покажи 3D ядро"):
        n = core.normalize(phrase, "ru")
        check(f"«{phrase}» is caught", any(p.search(n) for p in sk.patterns["ru"]))
    nc = sys.modules["jarvis_plugin_neural_core"]
    opened = []
    with mock.patch.object(nc, "running", return_value=True), mock.patch.object(nc.os, "startfile", opened.append):
        check("the server is up: the page opens at once", "Открываю нейроядро" in nc.open_core() and opened == [nc.URL])
    started = []
    state = {"up": False}

    def popen(cmd, **kw):
        started.append(cmd)
        state["up"] = True
        return mock.Mock()
    with mock.patch.object(nc, "running", side_effect=lambda: state["up"]), mock.patch.object(nc.subprocess, "Popen", popen), \
            mock.patch.object(nc.os, "startfile", opened.append), mock.patch.object(nc.time, "sleep"):
        nc.open_core()
    check("not up: it is started as a module, then the page opens", started and started[0][-2:] == ["-m", "prime.interfaces.events_server"] and opened[-1] == nc.URL)
    with mock.patch.object(nc, "running", return_value=False), mock.patch.object(nc.subprocess, "Popen", mock.Mock()), mock.patch.object(nc.time, "sleep"), \
            mock.patch.object(nc.time, "time", side_effect=[0, 1, 100]):
        check("a server that does not come up is reported, not ignored", "не запустился" in nc.open_core())


def test_the_window_has_the_button():
    js = (ROOT / "web" / "jv.js").read_text(encoding="utf-8")
    check("a button in the window and an entry in Ctrl+K", 'id="btnNeural"' in js and "Нейро-ядро 3D (сфера)" in js and "/api/neural/open" in js)


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_") and callable(fn):
            fn()
    print("stage44: all passed")
