"""Stage 57: «Командный центр» в окне Джарвиса — 3D-ядро, состояния, виджеты, косяки, карточка подтверждения.

Рендер проверяется в Node без браузера (поддельный canvas): три режима рисуют, 8 узлов подписаны, 5 состояний,
события task/trace/approval/defect/level доходят. Плюс: окно подключает вкладку и шлёт ей события, все адреса,
которые она зовёт, есть в API движка, карточка не закрывает центр сферы.
Запуск: pytest prime/tests/test_stage57_cockpit_ui.py или python prime/tests/test_stage57_cockpit_ui.py
"""
import json
import re
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
WEB = ROOT / "web"
JS = (WEB / "jv-cockpit.js").read_text(encoding="utf-8")
CSS = (WEB / "cockpit.css").read_text(encoding="utf-8")


def harness() -> dict:
    node = shutil.which("node")
    if not node:
        import pytest
        pytest.skip("нет Node.js для прогона рендера")
    r = subprocess.run([node, str(ROOT / "prime" / "tests" / "cockpit_harness.js"), str(WEB / "jv-cockpit.js")],
                       capture_output=True, text=True, encoding="utf-8", timeout=60)
    m = re.search(r"@@OK@@(\{.*\})", r.stdout)
    assert m, r.stdout + r.stderr
    return json.loads(m.group(1))


def test_three_core_modes_draw_and_the_brain_has_eight_named_nodes():
    out = harness()
    assert out["tab"] == ["cockpit"]
    b, mi, cr = out["modes"]["brain"], out["modes"]["minimal"], out["modes"]["creative"]
    assert sorted(b["labels"]) == sorted(["Голос", "LLM / Groq", "Память", "Учёба", "Windows 11", "Cloud 24/7", "Зрение", "Связь"])
    assert b["fillRect"] > 2000 and b["strokes"] >= 8 * 5, "сфера точек + рёбра и шестиугольники узлов"
    assert mi["labels"] == [] and mi["arc"] > 0, "акустическая сфера без узлов, с кольцами уровня"
    assert cr["arc"] > 500 and cr["strokes"] > 500, "коннектом: нейроны и связи"
    assert out["zeroSizeDraws"] == 0, "свёрнутое окно ничего не рисует"


def test_five_states():
    assert harness()["states"] == {"idle": "Ожидание", "listen": "Слушаю", "think": "Думаю", "auto": "Автопилот", "sleep": "Сон"}


def test_live_events_reach_the_widgets_and_light_up_nodes():
    out = harness()
    a = out["afterEvents"]
    assert a == {"tasks": 1, "trace": 1, "approvals": 1, "defects": 1, "pulses": ["windows", "comms", "llm", "windows"],
                 "level": 1, "state": "Думаю"}, a
    assert out["afterDecision"] == 0, "решённая карточка исчезает"
    assert out["unknownNodeIgnored"]


def test_the_window_loads_the_tab_and_forwards_every_event():
    html = (WEB / "index.html").read_text(encoding="utf-8")
    assert "/static/jv-cockpit.js" in html and "/static/cockpit.css" in html
    assert html.index("jv.js") < html.index("jv-cockpit.js"), "вкладка грузится после ядра окна"
    jv = (WEB / "jv.js").read_text(encoding="utf-8")
    assert 'new CustomEvent("jv:event"' in jv


def test_every_endpoint_the_tab_calls_exists():
    from cognition.api import build_routes
    routes = {(m, p) for m, p, _h in build_routes(lambda: None)}
    used = set(re.findall(r'api\("(/api/engine/[a-z]+)[^"]*"(?:, "(POST)")?', JS))
    assert used, "вкладка обращается к движку"
    for path, method in used:
        assert ((method or "GET"), path) in routes, (method or "GET", path)


def test_layouts_styles_stop_and_approval_card_placement():
    for key in ('["core", "Только ядро"]', '["balance", "Баланс"]', '["command", "Командный центр"]',
                '["brain", "Brain"]', '["minimal", "Minimal"]', '["creative", "Creative"]', "data-stop=", "Исправлено", "Сухой прогон"):
        assert key in JS, key
    for cls in (".ck-core .ck-side { display: none; }", ".ck-style-solid", ".ck-style-line"):
        assert cls in CSS, cls
    slot = re.search(r"\.ck-card-slot \{([^}]*)\}", CSS).group(1)
    assert "bottom:" in slot and "top:" not in slot, "карточка — внизу сцены, центр сферы виден"
    assert "#06080c" in CSS
    assert "esc(" in JS and "innerHTML = `${esc(" not in JS.replace(" ", ""), "текст из событий экранируется"
    assert "prefers-reduced-motion" in JS and "document.hidden" in JS and "cv.isConnected" in JS


if __name__ == "__main__":
    n = 0
    for name, fn in list(globals().items()):
        if name.startswith("test_") and callable(fn):
            fn()
            print("OK  ", name)
            n += 1
    print(f"stage57: all {n} passed")
