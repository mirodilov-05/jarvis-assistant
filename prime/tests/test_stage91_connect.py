"""Stage 91: подготовка к ключам владельца, без сети и без настоящего Диспетчера учётных данных.

Что проверяется:
- ИИ-ключ сохраняется и сразу проверяется, ошибки объясняются по-русски;
- Claude работает через `ant auth login` без ключа;
- Gmail: OAuth с PKCE и локальным приёмом ответа, только чтение;
- Outlook: вход по коду устройства;
- статус всех подключений, секреты в ответах не появляются;
- автоконсилиум для сложных вопросов, только при 2+ моделях;
- голосовые навыки.
"""
import json
import os
import sys
import tempfile
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "prime" / "tests"))

import skill_sweep  # noqa: E402,F401
import connections  # noqa: E402
import core  # noqa: E402
import connect_setup as cs  # noqa: E402
import orchestrator as orch  # noqa: E402
from orchestrator import providers as pv  # noqa: E402

FAILS: list[str] = []
TMP = Path(tempfile.mkdtemp(prefix="jarvis91_"))
VAULT: dict[str, str] = {}
REAL_PROFILE = cs.anthropic_profile


def check(name, ok, detail=""):
    print(("OK   " if ok else "FAIL ") + name + (f" — {detail}" if detail and not ok else ""), flush=True)
    if not ok:
        FAILS.append(name)


def fake_set(name, value):
    if value:
        VAULT[name] = value
    else:
        VAULT.pop(name, None)


class Resp:
    def __init__(self, code, data):
        self.status_code, self._d = code, data
        self.text = json.dumps(data)
        self.content = self.text.encode()

    def json(self):
        return self._d


class Fake(pv.Provider):
    def __init__(self, name, key=True, fail=None):
        self.name, self.model, self.key, self.fail = name, f"{name}-m", key, fail

    def has_key(self):
        return self.key

    def complete(self, system, messages, max_tokens=2000):
        if self.fail:
            raise pv.ProviderError(self.name, self.fail)
        return pv.Reply(self.name, self.model, "ок", ms=42)


def main():
    orch.LEDGER_PATH = TMP / "orch.db"
    core.CONFIG.setdefault("orchestrator", {})
    with mock.patch.object(connections, "get_secret", lambda n: VAULT.get(n, "")), \
            mock.patch.object(connections, "set_secret", fake_set), \
            mock.patch.object(cs, "anthropic_profile", lambda: False):
        run()
    print("stage 91:", "OK" if not FAILS else f"FAIL ({len(FAILS)}): {FAILS}")
    return 1 if FAILS else 0


def run():
    # --- ИИ-ключи ---------------------------------------------------------------------------------------------
    cs.save_ai_key("deepseek", "  sk-test-123  ")
    check("ключ сохраняется в хранилище без пробелов", VAULT.get("deepseek:api_key") == "sk-test-123")
    try:
        cs.save_ai_key("evil", "x")
        check("чужое имя ключа отклоняется", False)
    except ValueError:
        check("чужое имя ключа отклоняется", True)
    with mock.patch.dict(pv.CLASSES, {"deepseek": lambda: Fake("deepseek")}):
        ok, why = cs.check_ai("deepseek")
        check("рабочий ключ → «работает» с моделью и временем", ok and "deepseek-m" in why and "42" in why, why)
    with mock.patch.dict(pv.CLASSES, {"openai": lambda: Fake("openai", fail="auth")}):
        ok, why = cs.check_ai("openai")
        check("неверный ключ → «ключ не принят»", not ok and "не принят" in why, why)
    with mock.patch.dict(pv.CLASSES, {"openai": lambda: Fake("openai", fail="rate_limit")}):
        ok, why = cs.check_ai("openai")
        check("нет денег/лимит → понятная причина", not ok and "средств" in why, why)
    with mock.patch.dict(pv.CLASSES, {"openai": lambda: Fake("openai", key=False)}):
        ok, why = cs.check_ai("openai")
        check("нет ключа → где взять", not ok and "platform.openai.com" in why, why)

    # --- Claude через `ant auth login` ------------------------------------------------------------------------
    VAULT.pop("anthropic:api_key", None)
    with mock.patch.object(cs, "anthropic_profile", lambda: True):
        check("Claude без ключа, но с входом ant → доступен", pv.AnthropicProvider().has_key())
        import anthropic
        seen = {}

        class Msgs:
            def create(self, **kw):
                return SimpleNamespace(stop_reason="end_turn", stop_details=None, model="claude-opus-5-5",
                                       content=[SimpleNamespace(type="text", text="ок")],
                                       usage=SimpleNamespace(input_tokens=3, output_tokens=1))

        def ctor(**kw):
            seen.update(kw)
            return SimpleNamespace(beta=SimpleNamespace(messages=Msgs()))
        with mock.patch.object(anthropic, "Anthropic", ctor):
            r = pv.AnthropicProvider().complete("s", [{"role": "user", "content": "x"}])
        check("без ключа SDK создаётся без api_key (берёт профиль сам)", "api_key" not in seen and r.text == "ок", str(seen))
    check("без ключа и без входа → Claude недоступен", not pv.AnthropicProvider().has_key())
    cfg = TMP / "anth"
    (cfg / "profiles").mkdir(parents=True)
    with mock.patch.dict(os.environ, {"ANTHROPIC_CONFIG_DIR": str(cfg)}, clear=False):
        os.environ.pop("ANTHROPIC_API_KEY", None)
        os.environ.pop("ANTHROPIC_AUTH_TOKEN", None)
        check("пустая папка профиля ≠ вход", not REAL_PROFILE())
        (cfg / "profiles" / "default.json").write_text("{}", encoding="utf-8")
        check("профиль ant найден", REAL_PROFILE())

    # --- Gmail ------------------------------------------------------------------------------------------------
    f = TMP / "client.json"
    f.write_text(json.dumps({"installed": {"client_id": "cid.apps.googleusercontent.com", "client_secret": "cs"}}), "utf-8")
    c = cs.read_google_client(f)
    check("JSON клиента для ПК читается", c["client_id"].startswith("cid"))
    bad = TMP / "bad.json"
    bad.write_text("{}", "utf-8")
    try:
        cs.read_google_client(bad)
        check("JSON без client_id → понятная ошибка", False)
    except ValueError as e:
        check("JSON без client_id → понятная ошибка", "Приложение для ПК" in str(e))
    import base64
    import hashlib
    v, ch = cs.pkce()
    check("PKCE S256 считается верно", ch == base64.urlsafe_b64encode(hashlib.sha256(v.encode()).digest()).rstrip(b"=").decode()
          and 43 <= len(v) <= 128)
    url = cs.gmail_auth_url("cid", "http://127.0.0.1:5/", "st", ch)
    check("в запросе доступа только gmail.readonly и S256", "gmail.readonly" in url and "S256" in url
          and "gmail.send" not in url and "mail.google.com" not in url)

    posted = {}

    def g_post(u, data=None, timeout=0):
        posted.update(data)
        return Resp(200, {"access_token": "a", "refresh_token": "r-1"})

    import urllib.parse as up
    opened = {}

    def browser(u):                                   # «владелец открыл ссылку»
        opened.update(dict(up.parse_qsl(up.urlsplit(u).query)))

    def listen(reply):                                # что браузер вернёт на 127.0.0.1
        return lambda: ("http://127.0.0.1:9/", lambda wait: reply(opened))
    with mock.patch.object(cs, "_http", lambda: SimpleNamespace(post=g_post)):
        data = cs.gmail_login(f, open_browser=browser, listen=listen(lambda q: {"state": q["state"], "code": "CODE"}))
    saved = json.loads(VAULT.get("gmail:oauth", "{}"))
    check("вход в Gmail: код обменян с code_verifier, refresh_token сохранён",
          posted.get("code") == "CODE" and posted.get("code_verifier") and saved.get("refresh_token") == "r-1"
          and data["client_id"] == saved["client_id"] and posted.get("redirect_uri") == opened.get("redirect_uri"), str(posted)[:200])
    for name, reply in [("чужой state не принимается", lambda q: {"state": "EVIL", "code": "X"}),
                        ("владелец отказал → ошибка", lambda q: {"state": q["state"], "error": "access_denied"}),
                        ("браузер не вернулся → ошибка", lambda q: {})]:
        try:
            cs.gmail_login(f, open_browser=browser, listen=listen(reply))
            check(name, False)
        except RuntimeError:
            check(name, True)
    redirect, receive = cs.listen_loopback()
    check("приёмник слушает только 127.0.0.1 и ждёт с таймаутом", redirect.startswith("http://127.0.0.1:")
          and receive(0.6) == {})
    with mock.patch.object(cs, "_http", lambda: SimpleNamespace(post=lambda *a, **k: Resp(200, {"access_token": "a"}))):
        try:
            cs.gmail_exchange(c, "c", "r", "v")
            check("без refresh_token → объяснение, что сделать", False)
        except RuntimeError as e:
            check("без refresh_token → объяснение, что сделать", "удалите доступ" in str(e))

    # --- Outlook ----------------------------------------------------------------------------------------------
    seq = [Resp(400, {"error": "authorization_pending"}), Resp(400, {"error": "slow_down"}),
           Resp(200, {"access_token": "a", "refresh_token": "ms-r"})]
    sleeps = []

    def ms_post(u, data=None, timeout=0):
        if u.endswith("/devicecode"):
            assert data["scope"] == cs.MS_SCOPE
            return Resp(200, {"device_code": "D", "user_code": "ABC-123", "verification_uri": "https://microsoft.com/devicelogin",
                              "interval": 5, "expires_in": 900})
        return seq.pop(0)
    with mock.patch.object(cs, "_http", lambda: SimpleNamespace(post=ms_post)):
        dc = cs.outlook_start("app-id")
        check("Outlook: код для владельца выдан", dc.user_code == "ABC-123")
        cs.outlook_finish("app-id", dc, sleep=sleeps.append)
    saved = json.loads(VAULT.get("outlook:oauth", "{}"))
    check("Outlook: ждёт входа, при slow_down реже, токен сохранён",
          saved.get("refresh_token") == "ms-r" and sleeps == [5, 5, 10], str(sleeps))
    with mock.patch.object(cs, "_http", lambda: SimpleNamespace(post=lambda *a, **k: Resp(400, {"error": "access_denied"}))):
        try:
            cs.outlook_finish("app-id", dc, sleep=lambda s: None)
            check("отказ во входе → ошибка, а не «подключено»", False)
        except RuntimeError as e:
            check("отказ во входе → ошибка, а не «подключено»", "access_denied" in str(e))
    import comms_sync
    check("адаптеры почты видят сохранённый вход", comms_sync.GmailAdapter().connected() and comms_sync.OutlookAdapter().connected())

    # --- статус -----------------------------------------------------------------------------------------------
    VAULT["telegram_bot:token"] = "123:SECRET-TOKEN"
    rows = {n: ok for n, ok, _ in cs.status_all()}
    check("статус: DeepSeek, Gmail, Outlook, бот — есть; GPT — нет",
          rows["DeepSeek"] and rows["Gmail"] and rows["Outlook"] and rows["Telegram-бот"] and not rows["GPT (OpenAI)"], str(rows))
    s = cs.say_status()
    check("в ответе нет ни одного секрета", not any(v in s for v in VAULT.values()) and "Не хватает" in s, s[:300])

    # --- автоконсилиум ----------------------------------------------------------------------------------------
    long_q = "Как лучше спроектировать архитектуру телеграм бота чтобы он выдержал десять тысяч пользователей в день"
    orch.use({"anthropic": Fake("anthropic"), "openai": Fake("openai"), "gemini": Fake("gemini", key=False),
              "deepseek": Fake("deepseek", key=False), "groq": Fake("groq", key=False)})
    check("длинная задача про архитектуру + 2 модели → консилиум", orch.worth_auto(long_q))
    check("«подумай как следует …» → консилиум", orch.worth_auto("Подумай как следует, стоит ли мне менять работу"))
    check("простой вопрос → не консилиум", not orch.worth_auto("Какая сегодня погода в Ташкенте"))
    check("короткий вопрос про код → не консилиум", not orch.worth_auto("Что такое функция в питоне"))
    orch.use({"anthropic": Fake("anthropic"), "openai": Fake("openai", key=False), "gemini": Fake("gemini", key=False),
              "deepseek": Fake("deepseek", key=False), "groq": Fake("groq", key=False)})
    check("одна модель → не консилиум (не с кем сверять)", not orch.worth_auto(long_q))
    orch.use({"anthropic": Fake("anthropic"), "openai": Fake("openai"), "gemini": Fake("gemini", key=False),
              "deepseek": Fake("deepseek", key=False), "groq": Fake("groq", key=False)})
    core.CONFIG["orchestrator"]["auto"] = False
    check("автоконсилиум выключен → не консилиум", not orch.worth_auto(long_q))
    core.CONFIG["orchestrator"].pop("auto")

    mod = sys.modules["jarvis_plugin_orchestrator_skills"]
    with mock.patch.object(mod, "_answer", lambda q, s: "ИТОГ КОНСИЛИУМА"), \
            mock.patch.object(core, "_ask_agent", lambda *a: "ОДИН МОЗГ"), \
            mock.patch.object(core, "_ask_engine", lambda *a: "ОДИН МОЗГ"):
        core.LAST_ACTION.update(skill="")
        r = core._ask_brain(long_q, "текст")
        check("сложный вопрос в мозг → консилиум, а не один мозг", r == "ИТОГ КОНСИЛИУМА"
              and core.LAST_ACTION.get("skill") == "orchestrator.auto", r)
        r = core._ask_brain("Расскажи анекдот", "текст")
        check("обычный вопрос → обычный мозг", r == "ОДИН МОЗГ", r)
        with mock.patch.object(core, "speak", lambda *a, **k: None):
            r = mod.auto(long_q, "голос")
        check("голосом консилиум не держит микрофон: сразу «скажу итог»", "скажу итог" in r.lower(), r)
    with mock.patch.object(mod, "_answer", side_effect=RuntimeError("boom")), \
            mock.patch.object(core, "_ask_agent", lambda *a: None), mock.patch.object(core, "_ask_engine", lambda *a: "ЗАПАС"):
        r = core._ask_brain(long_q, "текст")
        check("сбой консилиума → обычный мозг, не молчание", r == "ЗАПАС", r)

    # --- голосовые навыки -------------------------------------------------------------------------------------
    for phrase, sk in [("Проверь подключения", "connect.status"), ("Что подключено", "connect.status"),
                       ("Как подключить ключи", "connect.howto"), ("Выключи автоконсилиум", "orchestrator.auto_toggle")]:
        core.LAST_ACTION.update(skill="")
        with mock.patch.object(core, "save_setting", lambda sec, k, v: core.CONFIG.setdefault(sec, {}).__setitem__(k, v)):
            r = core.route(phrase, "ru", "текст", core.CONFIG)
        check(f"«{phrase}» → {sk}", core.LAST_ACTION.get("skill") == sk, f"{core.LAST_ACTION.get('skill')}: {r[:120]}")
    check("«Выключи автоконсилиум» сохраняет настройку", core.CONFIG["orchestrator"].get("auto") is False)
    core.CONFIG["orchestrator"].pop("auto", None)
    with mock.patch.dict(pv.CLASSES, {n: (lambda n=n: Fake(n, fail="auth" if n == "openai" else None)) for n in cs.AI}):
        core.LAST_ACTION.update(skill="")
        r = core.route("Проверь ключи по-настоящему", "ru", "текст", core.CONFIG)
    check("«Проверь ключи по-настоящему» → по каждой модели", core.LAST_ACTION.get("skill") == "connect.live_check"
          and "GPT (OpenAI) — ключ не принят" in r and "DeepSeek — работает" in r, r[:300])
    r = core.route("Как подключить ключи", "ru", "текст", core.CONFIG)
    check("ключи голосом не принимаются — только мастер или настройки", "голосом я их не принимаю" in r, r)
    import tool_registry as tr
    check("новые навыки отмечены как чтение (R0)", all(tr.risk_of(n) == tr.risk_of("orchestrator.status")
                                                       for n in ("connect.status", "connect.live_check", "connect.howto")))


if __name__ == "__main__":
    sys.exit(main())
