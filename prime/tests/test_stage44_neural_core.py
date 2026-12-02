"""Stage 44: the 3D neural sphere is the core of Jarvis's own window (no separate web version)."""
import asyncio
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
JS = (ROOT / "web" / "jv.js").read_text(encoding="utf-8")
CSS = (ROOT / "web" / "jv.css").read_text(encoding="utf-8")


def check(name, ok):
    print(("OK   " if ok else "FAIL ") + name)
    assert ok, name


def test_the_page_has_the_embed_mode_and_the_window_bridge():
    check("embed mode is switched by ?embed=1", "has('embed')" in PAGE and "const EMBED" in PAGE)
    check("embedded: no floor, dome, light ribbons, zoom", all(x in PAGE for x in ("dome.visible = !EMBED", "floor.visible = !EMBED", "accretionGroup.visible = !EMBED", "enableZoom = !EMBED")))
    check("embedded: menus and buttons are hidden", "html.embed header" in PAGE and "html.embed #btn-cinema" in PAGE)
    check("it tells the window it is running", "parent.postMessage({ jv: 'ready' }" in PAGE)
    check("it takes commands, answers and the voice level from the window", "m.jv === 'say'" in PAGE and "m.jv === 'level'" in PAGE)
    check("only its own parent window is trusted", "e.origin !== location.origin || e.source !== parent" in PAGE)
    check("no backend and no demo in the embedded core", "if (!EMBED) {" in PAGE and "connectBackend();" in PAGE)


def test_every_node_the_graph_lights_is_in_the_sphere():
    src = (ROOT / "prime" / "core" / "cognition.py").read_text(encoding="utf-8")
    nodes = set(re.findall(r'^N_\w+ = "(fn_\w+)"', src, re.M)) | {"fn_parse_intent"}
    missing = sorted(n for n in nodes if f"id: '{n}'" not in PAGE)
    check(f"the sphere has the nodes {sorted(nodes)} (missing: {missing})", not missing)


def test_jarvis_turns_it_on_and_serves_the_page():
    s36.setup()
    on = next(s for s in core.SKILLS if s.name == "neural.open")
    off = next(s for s in core.SKILLS if s.name == "neural.globe")
    for phrase in ("Покажи нейроядро", "Открой сферу", "Покажи 3D ядро", "Включи нейро-сферу"):
        n = core.normalize(phrase, "ru")
        check(f"«{phrase}» is caught", any(p.search(n) for p in on.patterns["ru"]))
    check("«включи глобус» goes back", any(p.search(core.normalize("Включи глобус", "ru")) for p in off.patterns["ru"]))
    nc = sys.modules["jarvis_plugin_neural_core"]
    sent = []
    with mock.patch.object(core, "emit", sent.append):
        nc.neural_open(None)
        nc.neural_globe(None)
    check("the window gets core events", sent == [{"type": "core", "v": "neural"}, {"type": "core", "v": "globe"}])
    check("no second server and no browser: nothing is started", not hasattr(nc, "ensure_server") and not hasattr(nc, "open_core"))
    resp = asyncio.run(nc.neural_page(None))
    check("/neural serves the page, not cached", Path(resp._path) == nc.PAGE and resp.headers.get("Cache-Control") == "no-store")


def test_the_window_shows_it_inside_itself():
    check("an iframe of /neural?embed=1 is the core", "neural-frame" in JS and "/neural?embed=1" in JS and "function neuralCore" in JS)
    check("no internet: the globe is shown instead", "wrap.replaceChildren(globeCanvas())" in JS and "Нейро-сфера не загрузилась" in JS)
    check("what Jarvis says and the voice level go to the sphere", 'neuralPost({ jv: "say"' in JS and "neuralLevel(ev.v)" in JS)
    check("the core can be switched in the studio", '["neural", "Нейро-сфера"]' in JS)
    check("no separate web button or endpoint is used", "btnNeural" not in JS and "/api/neural/open" not in JS)
    check("the sphere's frame never shows as a square: pure black page, background drawn over it", "new THREE.Color(EMBED ? 0x000000" in PAGE and ".hz-bg { z-index: 2; mix-blend-mode: screen; }" in CSS)


def test_the_home_is_only_jarvis_with_widgets_around_him():
    check("no hero, no card grid: the home is the stage", "heroHtml" not in JS and "wgrid" not in JS and 'class="hz ' in JS)
    check("seven layouts of widgets around the sphere", all(f'["{k}"' in JS for k in ("solo", "corners", "hud", "ring", "dock", "left", "right")))
    check("the default is only Jarvis", 'PREFS.hud = "solo"' in JS)
    check("every place has its own widget picker", 'data-slot="' in JS and "studioChange" in JS and "PREFS.slots" in JS)
    check("panel looks and backgrounds can be chosen", all(x in JS for x in ("data-panel", "data-bgfx", "data-bar", "data-csize")) and "pn-hud" in CSS and "bg-aurora" in CSS)
    check("the sphere carries Jarvis's real names", all(x in PAGE for x in ("Groq · LLM", "Выбрать навык", "Озвучить", "Поиск по памяти")))


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_") and callable(fn):
            fn()
    print("stage44: all passed")
