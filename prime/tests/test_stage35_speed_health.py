"""Stage 35: speed and errors. Each check guards one cause of lag or noise that was found and fixed."""
import datetime as dt
import sys
import tempfile
import types
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

import core  # noqa: E402


def check(name, ok):
    print(("OK   " if ok else "FAIL ") + name)
    assert ok, name


def load_plugin(name):
    import importlib.util
    spec = importlib.util.spec_from_file_location(f"jarvis_plugin_{name}", ROOT / "plugins" / f"{name}.py")
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
    return mod


def test_the_core_draws_cheap_frames():
    js = (ROOT / "web" / "core.js").read_text(encoding="utf-8")
    check("ticks and words around the core are drawn once and turned", "layer(`ring|" in js and "g.drawImage(ring" in js)
    check("the waveform is four strokes, not 160", "const buckets = [new Path2D()" in js and "g.stroke(b)" in js)
    check("the load captions are redrawn only when the numbers change", "layer(`caps|" in js)
    check("the earth's gradients are made once per size and colour", "EARTH.gk !== gk" in js)
    check("about 30 frames when talking, ~16 when waiting", "busy ? 33 : 60" in js)
    check("the frame cost can be measured", "perf() {" in js)
    css = (ROOT / "web" / "jv.css").read_text(encoding="utf-8")
    check("no blur under the cards: only the top bar and dialogs blur", css.count("backdrop-filter") <= 2 and ".card {" in css and "backdrop-filter" not in css[css.index(".card {"):css.index("}", css.index(".card {"))])
    check("the core is its own layer: its frames do not repaint the cards", ".core-wrap canvas { width: 100%; height: 100%; display: block; will-change: transform; }" in css)
    check("no big shadow filters anywhere", "drop-shadow" not in css)
    app = (ROOT / "web" / "jv.js").read_text(encoding="utf-8")
    check("one core canvas, mounted once, moved between visits", "if (!CORE)" in app and "CORE.dataset.mounted" in app)


def test_a_broken_calendar_is_not_downloaded_again_and_again():
    cal = load_plugin("calendar_ics")
    cal._CACHE.clear()
    cal._BROKEN.clear()
    page = types.SimpleNamespace(content=b"<!DOCTYPE html><html><body>Google</body></html>")
    with mock.patch.object(cal, "ics_urls", return_value=["https://example.invalid/cal"]), \
            mock.patch.object(cal.requests, "get", return_value=page) as get, mock.patch.object(core.log, "warning") as warn:
        for _ in range(5):
            cal.events(dt.date.today())
    check("a page instead of a calendar is fetched once, not on every request", get.call_count == 1)
    check("and said once", warn.call_count == 1 and "веб-страницу" in str(warn.call_args))


def test_the_window_polls_a_light_state():
    app = (ROOT / "assistant.py").read_text(encoding="utf-8")
    check("the light state has no skill list and no escaped Russian", 'if r.query.get("lite"):' in app and "ensure_ascii=False" in app)
    js = (ROOT / "web" / "jv.js").read_text(encoding="utf-8")
    check("the window asks for the light state", 'api("/api/state?lite=1")' in js)


def test_short_phrases_sound_at_once():
    app = (ROOT / "assistant.py").read_text(encoding="utf-8")
    check("short Microsoft phrases are cached on disk", "TTS_CACHE = core.DATA / \"tts_cache\"" in app and "def _cache_path(" in app)
    check("the replies to the name are prepared at start", "speaker.warm_cache(phrases" in app)
    check("the old Microsoft pitch setting is still applied", 'cfg("voice", "edge_pitch", "+0Hz")' in app and "tone * 1.6 + extra_hz" in app)


def test_the_error_check_groups_and_advises():
    h = load_plugin("health")
    now = dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    old = (dt.datetime.now() - dt.timedelta(days=3)).strftime("%Y-%m-%d %H:%M:%S")
    log = Path(tempfile.mkdtemp()) / "a.log"
    log.write_text("\n".join([
        f"{now},1 WARNING edge-tts attempt 1 failed (TimeoutError)",
        f"{now},2 WARNING edge-tts attempt 1 failed (TimeoutError)",
        f"{now},3 WARNING Telegram bot stopped: токен не принят Telegram. Paste a new token",
        f"{now},4 INFO all fine",
        f"{old},5 ERROR something three days ago",
    ]), encoding="utf-8")
    rows = h.scan(24, log)
    check("repeats are counted once, old lines and INFO are left out", len(rows) == 2 and rows[0]["count"] == 2)
    text = h.report(rows)
    check("each known problem gets plain advice", "@BotFather" in text and "Microsoft" in text)
    check("a clean day says so", h.report([]).startswith("За сутки ошибок нет"))
    sk = next(s for s in core.SKILLS if s.name == "health.check")
    for phrase in ("Проверь ошибки", "Тест на ошибки", "Почему ты лагаешь"):
        n = core.normalize(phrase, "ru")
        check(f"«{phrase}» runs the check", any(p.search(n) for p in sk.patterns["ru"]))


def test_turning_the_tv_on_answers_in_seconds_not_fifteen():
    main = (ROOT / "prime" / "main.py").read_text(encoding="utf-8")
    tv = (ROOT / "prime" / "domains" / "tv_samsung.py").read_text(encoding="utf-8")
    check("«включи телевизор» waits at most 2.5 s for the TV (was 8 s)", "tv.wake(tv_cfg(), wait=2.5)" in main)
    check("a sleeping remote link gives up after 3 s (was 6 s)", '_send(cfg, ["KEY_POWER"]), timeout=3)' in tv)


def test_a_bad_request_gets_an_answer_not_a_server_error():
    app = (ROOT / "assistant.py").read_text(encoding="utf-8")
    check("the command API answers 400 on a body that is not UTF-8 JSON", "except (ValueError, UnicodeDecodeError):" in app)


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_") and callable(fn):
            fn()
    print("stage35: all passed")
