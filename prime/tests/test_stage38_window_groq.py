"""Stage 38: the new window (tabs, nothing of the old design, every address it calls exists) and Groq to the full."""
import asyncio
import re
import sys
import types
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "prime" / "tests"))

import core  # noqa: E402
import test_stage36_wayvel_plus as s36  # noqa: E402

WEB = ROOT / "web"
JS = "".join((WEB / f).read_text(encoding="utf-8") for f in ("jv.js", "jv-tabs.js", "jv-settings.js"))


def check(name, ok):
    print(("OK   " if ok else "FAIL ") + name)
    assert ok, name


def test_the_window_is_new_and_keeps_only_the_core():
    for old in ("app.js", "pages.js", "help.js", "robot.js", "skins.css", "app.css"):
        check(f"the old {old} is gone", not (WEB / old).exists())
    html = (WEB / "index.html").read_text(encoding="utf-8")
    check("the page loads the core and the new files only", all(f in html for f in ("land.js", "core.js", "jv.js", "jv-tabs.js", "jv-settings.js", "jv.css")) and "app.js" not in html)
    check("no fonts from the internet: the window works offline", "fonts.googleapis" not in html)
    tabs = re.findall(r'tab\(\{ id: "(\w+)"', JS)
    check(f"eleven tabs ({tabs})", tabs == ["home", "chat", "groq", "tasks", "pc", "media", "games", "links", "commands", "memory", "settings"])


def test_every_address_the_window_calls_exists():
    s36.setup()
    app = (ROOT / "assistant.py").read_text(encoding="utf-8")
    server = set(re.findall(r'web\.(?:get|post|delete|patch|put)\("(/api/[^"]*)"', app)) | {p for _, p, _ in core.API_ROUTES}
    pats = [re.compile("^" + re.sub(r"\{[^}]+\}", "[^/]+", p) + "$") for p in server]
    called = set()
    for m in re.finditer(r'api\(\s*"(/api/[^"?]*)', JS):
        called.add(m.group(1).rstrip("/"))
    for m in re.finditer(r'api\(`(/api/[^`]*)`', JS):
        called.add(re.sub(r"\$\{[^}]+\}", "x", m.group(1)).split("?")[0])
    called |= {"/api/shots/x", "/api/notes/img/x", "/api/hud/icon/x", "/api/recording/x", "/api/show/audio/x"}     # src= and href= addresses
    optional = {"/api/personalize"}      # only the public version studies the PC; the window asks for it carefully
    missing = sorted(c for c in called - optional if not any(p.match(c) for p in pats))
    check("the optional address is asked inside try/catch", "try { await api(\"/api/personalize\"); ONB.hasStudy = true; } catch" in JS)
    check(f"all {len(called)} addresses are on the server (missing: {missing})", not missing)


def test_plugin_buttons_need_the_window_header():
    s36.setup()
    from aiohttp import web
    from aiohttp.test_utils import TestClient, TestServer
    src = (ROOT / "assistant.py").read_text(encoding="utf-8")
    ns = {"web": web}
    import textwrap
    exec(textwrap.dedent(src[src.index("    def _guarded(handler):"):src.index("    app.add_routes([web.route(m, p, h if m == \"GET\"")]), ns)
    guarded = ns["_guarded"]

    async def go():
        app = web.Application()
        app.add_routes([web.route(m, p, h if m == "GET" else guarded(h)) for m, p, h in core.API_ROUTES])
        async with TestClient(TestServer(app)) as c:
            other = await c.post("/api/aliases", json={"phrase": "x", "command": "выключи компьютер"})
            mine = await c.post("/api/aliases", json={"phrase": ""}, headers={"X-Jarvis": "1"})
            return other.status, mine.status
    other, mine = asyncio.run(go())
    check("another web page cannot press a plugin's button (403)", other == 403)
    check("the window can (it gets past the guard)", mine == 400)


def test_groq_chat_search_and_limits():
    s36.setup()
    lab = sys.modules["jarvis_plugin_groq_lab"]
    sent = {}

    def post(url, headers=None, json=None, timeout=None):
        sent.update(url=url, body=json)
        msg = {"content": "Канберра【2†L1-L2】.", "executed_tools": [{"type": "browser.search", "arguments": "{}"}]}
        return types.SimpleNamespace(status_code=200, text="", json=lambda: {"choices": [{"message": msg}]},
                                     headers={"x-ratelimit-remaining-requests": "998", "x-ratelimit-limit-requests": "1000"})
    with mock.patch.object(lab, "key", return_value="k"), mock.patch.object(lab.requests, "post", post), \
            mock.patch.object(core, "setting", side_effect=lambda s, k, d=None: d):
        r = lab.chat([{"role": "user", "content": "столица Австралии"}], model="qwen/qwen3.8-27b", search=True)
    check("search goes to a model that can search (GPT-OSS), with the tool", sent["body"]["model"] == "openai/gpt-oss-120b" and sent["body"]["tools"] == [{"type": "browser_search"}])
    check("the citation marks are removed for the voice", r["text"] == "Канберра.")
    check("the tools used are reported", r["tools"][0]["type"] == "browser.search")
    check("the per-minute limits are remembered", lab.cloud.STATS["limits"]["remaining-requests"] == "998")


def test_groq_sees_the_screen_light_and_fast():
    src = (ROOT / "plugins" / "groq_lab.py").read_text(encoding="utf-8")
    check("the screenshot is small and 16 shades per colour (6 s, not 36)", "vision.shrink(img, 768)" in src and "small >> 4 << 4" in src)
    cloud = (ROOT / "cloud.py").read_text(encoding="utf-8")
    check("«что на экране» works with only a Groq key", 'lab.look(f"{system}\\n\\n{question}", png_b64)' in cloud)
    pro = (ROOT / "plugins" / "pro.py").read_text(encoding="utf-8")
    check("«узнай в интернете» asks Groq's web search first", pro.index("lab.web_answer(q)") < pro.index("gemini_search(q)"))
    check("the Groq tab: chat, vision, models, voice", all(x in JS for x in ('["chat", "Чат с моделью"]', '["look", "Зрение"]', '"/api/groq/use"', '"/api/groq/speak"')))


def test_the_window_always_opens():
    app = (ROOT / "assistant.py").read_text(encoding="utf-8")
    check("the window runs on the project's own Python (the system one has no pywebview)", 'venv = BASE / ".venv" / "Scripts" / "pythonw.exe"' in app)
    check("a window that dies at start is replaced by an Edge window", "if child.poll() is not None:" in app and "using Edge" in app)
    check("the desktop shortcut waits for that check", "open_app_window()\n            time.sleep(5)" in app)


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_") and callable(fn):
            fn()
    print("stage38: all passed")
