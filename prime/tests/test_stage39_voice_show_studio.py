"""Stage 39: the Microsoft voice never goes silent over a setting, the talk explains itself in three languages,
the home screen can be personalised, chats open in Telegram, WhatsApp and Discord, opened programs come to the front."""
import re
import sys
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "prime" / "tests"))

import core  # noqa: E402
import test_stage36_wayvel_plus as s36  # noqa: E402

APP = (ROOT / "assistant.py").read_text(encoding="utf-8")
JS = "".join((ROOT / "web" / f).read_text(encoding="utf-8") for f in ("jv.js", "jv-tabs.js", "jv-settings.js"))


def check(name, ok):
    print(("OK   " if ok else "FAIL ") + name)
    assert ok, name


def test_a_voice_that_refuses_a_rate_is_retried_plain():
    check("a refused speed/tone is retried at +20 %, then with the voice's own settings", 'for r2, p2 in dict.fromkeys([(r20, "+0Hz"), ("+0%", "+0Hz")]):' in APP)
    check("what works is saved on disk and used from then on, also for the prepared phrases",
          'core.save_setting("voice", "edge_fix", fix)' in APP and "r, p = self._edge_fixed(voice, rate, pitch)" in APP)
    check("a Russian failure no longer silences Japanese and English", "self._edge_off_until: dict[str, float] = {}" in APP
          and 'if lang == "ru":                              # Russian has the offline voice' in APP)
    check("the talk is read at a presenter's pace", '"presenter": True' in (ROOT / "cognition" / "show.py").read_text(encoding="utf-8")
          and "core._speak_opts_fn = speaker.say" in APP)


def test_the_talk_explains_itself_in_three_languages():
    import presentation
    n = dict(skills=284, tools=67, commands=1300, lessons=12, learned=9, tests=39)
    decks = {lang: presentation.deck(lang, n) for lang in ("ru", "en", "ja")}
    kinds = [s["kind"] for s in decks["ru"]]
    check("fourteen slides, the same layouts in every language", all([s["kind"] for s in d] == kinds and len(d) == 14 for d in decks.values()))
    check("a real conversation and a comparison", "dialog" in kinds and "compare" in kinds)
    ja = decks["ja"]
    check("Japanese: every slide speaks, in Japanese only", all(s["say"] and not re.search(r"[а-яА-Я]", s["say"] + s["big"]) for s in ja))
    check("Japanese sentences are short for the voice", max(len(x) for s in ja for x in re.split(r"(?<=[。！？])", s["say"])) <= 90)
    check("the dialog shows both sides", all({w for w, _ in d[2]["dialog"]} == {"you", "jarvis"} for d in decks.values()))
    check("the screen draws the dialog and the comparison", 'case "dialog":' in JS and 'case "compare":' in JS)
    check("the slide icons exist (no stars instead of them)", "task: P.check, msg: P.chat, show: P.monitor" in JS)


def test_the_home_screen_can_be_personalised():
    check("seven layouts around the sphere", all(f'["{k}",' in JS for k in ("solo", "corners", "hud", "ring", "dock", "left", "right")))
    check("the shape around the core apart from the colour", 'PREFS.shape && PREFS.shape !== "auto" ? PREFS.shape : a.shape' in JS)
    check("four core sizes", '.hz.cs-s' in (ROOT / "web" / "jv.css").read_text(encoding="utf-8"))
    check("widgets: any widget in any place around Jarvis, or none", all(x in JS for x in ('data-slot="', "slotsOf", "— пусто —")))
    cards = re.findall(r"^    (\w+): \{ title: ", JS, re.M)
    check(f"at least 12 widgets ({len(cards)})", len(cards) >= 12)
    check("the home shows only Jarvis, no greeting hero", "heroHtml" not in JS)


def test_chats_open_in_any_messenger():
    s36.setup()
    sk = next(s for s in core.SKILLS if s.name == "tg.dictate")
    td = sys.modules["jarvis_plugin_tg_dictate"]

    def who(text):
        n = core.normalize(text, "ru")
        m = next((p.search(n) for p in sk.patterns["ru"] if p.search(n)), None)
        return (td.app_of(m.group("app") or ""), m.group("w")) if m else None
    check("«открой в телеграме чат Оно Жоним» (the phrase that failed)", who("Открой в телеграме чат Оно Жоним") == ("telegram", "оно жоним"))
    check("«открой чат с мамой в ватсапе»", who("Открой чат с мамой в ватсапе") == ("whatsapp", "мамой"))
    check("«зайди в дискорд в чат с другом»", who("Зайди в дискорд в чат с другом") == ("discord", "другом"))
    check("«открой чат Ахмад» goes to Telegram", who("Открой чат Ахмад") == ("telegram", "ахмад"))
    import winops
    from cognition import action_verifier as av
    made = []
    real = winops.chat_ops

    def ops(app, link=""):
        o = real(app, link)
        made.append((app, link))
        o.ensure_app_running = lambda: 5
        o.wait_window_ready = lambda h: True
        o.opened_chat_title = lambda h: "Мама"         # по ссылке whatsapp://send открылся именно этот чат
        return o
    with mock.patch.object(td, "_wa_phone", return_value="998901234567"), mock.patch.object(winops, "chat_ops", ops), \
            mock.patch.object(av, "get_journal", return_value=av.DefectJournal()), mock.patch.object(av.time, "sleep"):
        check("WhatsApp opens the exact chat by the contact's number", td.open_chat_in("whatsapp", "Мама") == ""
              and made == [("whatsapp", "whatsapp://send?phone=998901234567")])
    check("after that, dictation types into WhatsApp", td.DICT["on"] and td.DICT["hwnd"] == 5)
    td.end()
    with mock.patch.object(td, "_wa_phone", return_value=""), mock.patch.object(winops, "chat_ops", ops), \
            mock.patch.object(av, "get_journal", return_value=av.DefectJournal()), mock.patch.object(av.time, "sleep"):
        o = ops("whatsapp")
        o.search_results = lambda h: ["Работа"]
        o.open_search = o.type_query = lambda *a: None
        with mock.patch.object(winops, "chat_ops", return_value=o):
            r = td.open_chat_in("whatsapp", "Мама")
    check("no such chat: an honest reason, dictation stays off", "нет чата «Мама»" in r and not td.DICT["on"])


def test_an_opened_program_comes_to_the_front():
    apps = (ROOT / "plugins" / "apps.py").read_text(encoding="utf-8")
    check("every program launch is followed by bringing it in front", apps.count("_front(") >= 4)
    s36.setup()
    wp = sys.modules["jarvis_plugin_windows_plus"]
    focused = []
    with mock.patch.object(wp, "windows", return_value={1, 2}), mock.patch.object(wp, "_exe", side_effect=lambda h: {1: "chrome.exe", 2: "telegram.exe"}[h]), \
            mock.patch.object(wp, "title", return_value=""), mock.patch.object(wp, "focus", side_effect=lambda h: focused.append(h) or True), mock.patch.object(wp.time, "sleep"):
        wp.bring_to_front(["Telegram Desktop"], wait=1)
    check("«открой телеграм» puts Telegram's window in front", focused == [2])


def test_jarvis_starts_at_the_first_try():
    core_src = (ROOT / "core.py").read_text(encoding="utf-8")
    check("the window is found by its program, not by the title alone", '"TabProxy" in cls.value' in core_src and 'exe_of(hwnd) in ("pythonw.exe", "python.exe", "msedge.exe")' in core_src)
    for f in ("assistant.py", "tray.py", "plugins/look_plus.py"):
        check(f"{f} uses it", 'FindWindowW(None, "Джарвис")' not in (ROOT / f).read_text(encoding="utf-8") and "find_jarvis_window()" in (ROOT / f).read_text(encoding="utf-8"))
    sup = (ROOT / "supervisor.py").read_text(encoding="utf-8")
    check("«Перезапустить» restarts at once, not after 5–40 s", "if code == 3:" in sup and sup.index("if code == 3:") < sup.index("crashes = [t for t"))
    ps = (ROOT / "start-hidden.ps1").read_text(encoding="utf-8")
    check("the shortcut waits for Jarvis during a restart, then opens the window", "for ($i = 0; $i -lt 120; $i++)" in ps and "if (Test-Jarvis) { Open-Window; break }" in ps)


def test_the_voiceprint_gets_used_to_new_microphones():
    import numpy as np
    import voiceprint as vp
    rng = np.random.default_rng(1)
    me = rng.normal(size=256); me /= np.linalg.norm(me)
    other = rng.normal(size=256); other /= np.linalg.norm(other)
    def near(v, k=0.35):
        x = v + rng.normal(size=256) * k / 16; return (x / np.linalg.norm(x)).astype(np.float32)
    store = {"user": np.stack([near(me, 0.3) for _ in range(6)])}
    with mock.patch.object(vp, "_load", lambda: store), mock.patch.object(vp, "_save", lambda d: store.update(d)):
        with mock.patch.object(vp, "embed", return_value=near(me, 0.2)):
            check("a clear owner's phrase is learned", vp.learn(np.zeros(16000)) and len(store["adapted"]) == 1)
        with mock.patch.object(vp, "embed", return_value=near(other, 0.1)):
            check("another voice is never learned", not vp.learn(np.zeros(16000)) and len(store["adapted"]) == 1)
    check("the second try is a little kinder, only right after a refusal", "score >= limit - 0.12" in APP and "< 15" in APP)


def test_the_tv_wakes_through_the_real_network_card():
    import socket
    import types
    from prime.domains import device_hub as hub
    nets = {"Wi-Fi": [types.SimpleNamespace(family=socket.AF_INET, address="192.168.1.4", netmask="255.255.255.0")],
            "Cloudflare WARP": [types.SimpleNamespace(family=socket.AF_INET, address="172.16.0.2", netmask="255.255.255.255")],
            "vEthernet (WSL)": [types.SimpleNamespace(family=socket.AF_INET, address="172.20.0.1", netmask="255.255.240.0")],
            "Loopback": [types.SimpleNamespace(family=socket.AF_INET, address="127.0.0.1", netmask="255.0.0.0")]}
    with mock.patch("psutil.net_if_addrs", return_value=nets):
        check("only the Wi-Fi/cable network counts, not VPN, WARP or virtual adapters", hub.lan_interfaces() == [("192.168.1.4", "192.168.1.255")])
        sent = []

        class Sock:
            def __init__(self, *a): self.own = None
            def __enter__(self): return self
            def __exit__(self, *a): return False
            def setsockopt(self, *a): pass
            def bind(self, addr): self.own = addr[0]
            def sendto(self, data, addr): sent.append((self.own, addr, len(data)))
        with mock.patch.object(hub.socket, "socket", Sock):
            hub.wake_on_lan("c8:a6:ef:fe:20:7c")
    check("the packet leaves that card, for its subnet and for everyone, on ports 9 and 7",
          {(o, a) for o, a, _ in sent} == {("192.168.1.4", (b, p)) for b in ("192.168.1.255", "255.255.255.255") for p in (9, 7)} and all(n == 102 for *_, n in sent))
    src = (ROOT / "prime" / "domains" / "tv_samsung.py").read_text(encoding="utf-8")
    check("«включился» is said only when the control link opens, not when the TV merely answers in standby", "async def _awake(" in src and "_connect(ip), timeout=3" in src)
    check("a slow wake-up is said as it is (up to 40 s), not «через несколько секунд»", "из глубокого сна это занимает до 40 секунд" in src and "будет готов" not in src)


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_") and callable(fn):
            fn()
    print("stage39: all passed")
