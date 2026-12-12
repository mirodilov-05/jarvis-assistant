"""Stage 97: страница «ИИ» нового окна и личный Telegram в ленте «Требует внимания».

ИИ: настоящий статус провайдеров (без ключей наружу), живая проверка с понятной причиной отказа («нет денег»,
«ключ не принят»), вкл/выкл, выбор модели для роли меняет, кто реально отвечает в консилиуме, лимиты с проверкой
значений. Telegram: только личные незаглушённые чаты, срочные выше, все в одной группе, лента не ждёт сети.
Сеть, ключи и Telegram подменены; журнал оркестратора и настройки — во временной папке.
"""
import asyncio
import json
import sys
import tempfile
import time
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "prime" / "tests"))

import skill_sweep  # noqa: E402,F401
import core  # noqa: E402

TMP = Path(tempfile.mkdtemp(prefix="jarvis97_"))
FAILS: list[str] = []
SECRET = "sk-test-SECRET-123"


def check(name, ok, detail=""):
    print(("OK   " if ok else "FAIL ") + name + (f" — {detail}" if detail and not ok else ""), flush=True)
    if not ok:
        FAILS.append(name)


def run(coro):
    async def now_(fn, *a, **k):
        return fn(*a, **k)
    with mock.patch.object(asyncio, "to_thread", now_):
        try:
            coro.send(None)
        except StopIteration as e:
            return e.value
    raise RuntimeError("обработчик ждал чего-то внешнего")


class Req:
    def __init__(self, body=None):
        self._b, self.query, self.headers = body, {}, {"X-Jarvis": "1"}

    async def json(self):
        return self._b


def body(resp):
    return json.loads(resp.text)


def t_ai():
    import orchestrator as orch
    import cloud
    ws = sys.modules["jarvis_plugin_workspace_api"]
    routes = {(m, p) for m, p, _ in core.API_ROUTES}
    check("адреса GET/POST /api/j4/ai есть", {("GET", "/api/j4/ai"), ("POST", "/api/j4/ai")} <= routes)
    orch.LEDGER_PATH = TMP / "orch.db"
    with mock.patch.object(cloud, "key", lambda p: SECRET if p in ("gemini", "deepseek") else ""):
        orch.PROVIDERS.clear()
        a = ws.ai_overview()
        text = json.dumps(a, ensure_ascii=False)
        check("ключи наружу не уходят", SECRET not in text)
        ids = {p["id"]: p for p in a["providers"]}
        check("все провайдеры с честным статусом", {"anthropic", "openai", "gemini", "deepseek", "groq", "xai", "local"} <= set(ids)
              and all(isinstance(p["key"], bool) for p in a["providers"]))
        check("роли: кто сейчас отвечает — из доступных", all(r["now"] in (None, *r["who"]) for r in a["roles"]))
        check("лимиты на месте", set(a["budget"]) == {"max_dollars", "max_seconds", "max_tokens", "critique_rounds"})

        r = body(run(ws.api_ai_post(Req({"action": "role", "role": "engineer", "provider": "gemini"}))))
        check("выбор модели для роли сохраняется", r["ok"] and core.setting("orchestrator", "roles", {}).get("engineer") == "gemini")
        with mock.patch.object(orch, "available", lambda n: n in ("gemini", "deepseek")):
            check("и правда меняет, кто отвечает (код → Gemini, а не DeepSeek)", orch.pick("engineer") == "gemini")
        run(ws.api_ai_post(Req({"action": "role", "role": "engineer", "provider": ""})))
        with mock.patch.object(orch, "available", lambda n: n in ("gemini", "deepseek")):
            check("«автоматически» возвращает порядок по умолчанию", orch.pick("engineer") == "deepseek")
        bad = run(ws.api_ai_post(Req({"action": "role", "role": "engineer", "provider": "hacker"})))
        check("чужая модель для роли — отказ", bad.status == 400)

        run(ws.api_ai_post(Req({"action": "toggle", "provider": "deepseek", "on": False})))
        check("выключить провайдера — он больше не участвует", "deepseek" in orch.disabled() and not orch.available("deepseek"))
        run(ws.api_ai_post(Req({"action": "toggle", "provider": "deepseek", "on": True})))
        check("включить обратно", "deepseek" not in orch.disabled())

        r = body(run(ws.api_ai_post(Req({"action": "budget", "max_dollars": "999", "max_seconds": "5", "critique_rounds": "7"}))))
        b = orch.Budget.from_settings()
        check("лимиты зажаты в разумные рамки", r["ok"] and b.dollars == 20.0 and b.seconds == 10 and b.rounds == 2)
        check("мусор в лимитах — отказ", run(ws.api_ai_post(Req({"action": "budget", "max_dollars": "много"}))).status == 400)

        def fail(code):
            def f(_n):
                raise cloud.CloudError(f"{code}: error")
            return f
        with mock.patch.object(cloud, "test", fail(402)):
            r = body(run(ws.api_ai_post(Req({"action": "test", "provider": "deepseek"}))))
        check("проверка: 402 → «на счёте нет денег»", not r["ok"] and "нет денег" in r["message"])
        check("модель без денег пропускается: «Код» уходит к следующей", not orch.available("deepseek")
              and orch.pick("engineer") != "deepseek" and "нет денег" in orch.unusable("deepseek"))
        with mock.patch.object(cloud, "test", lambda n: "ok"):
            run(ws.api_ai_post(Req({"action": "test", "provider": "deepseek"})))
        check("пополнили и проверили — снова в работе", orch.unusable("deepseek") == "")
        from orchestrator.providers import ProviderError

        class Broke:
            model = "m"

            @staticmethod
            def has_key():
                return True

            @staticmethod
            def complete(*a, **k):
                raise ProviderError("deepseek", "no_money", "на счёте нет денег")
        with mock.patch.dict(orch.PROVIDERS, {"deepseek": Broke()}):
            orch.ask("engineer", "x", orch.Budget(), "t")
        check("и сам консилиум, получив «нет денег», больше не зовёт эту модель час", "нет денег" in orch.unusable("deepseek"))
        orch.UNUSABLE.clear()
        with mock.patch.object(cloud, "test", fail(401)):
            check("проверка: 401 → «ключ не принят»", "не принят" in body(run(ws.api_ai_post(Req({"action": "test", "provider": "gemini"}))))["message"])
        with mock.patch.object(cloud, "test", lambda n: "ok"):
            r = body(run(ws.api_ai_post(Req({"action": "test", "provider": "gemini"}))))
        check("проверка прошла → «работает» и видно на странице", r["ok"] and ws.ai_overview()["providers"][[p["id"] for p in ws.ai_overview()["providers"]].index("gemini")]["tested"]["ok"])
        check("неизвестный провайдер — отказ", run(ws.api_ai_post(Req({"action": "test", "provider": "x"}))).status == 400)


def t_telegram():
    import attention as at

    class TG:
        @staticmethod
        def connected():
            return True

        @staticmethod
        def unread_dialogs():
            return [{"name": "Ахмад", "unread": 1, "last": "ответь срочно, сегодня сдаём", "is_user": True, "muted": False},
                    {"name": "Мама", "unread": 4, "last": "как дела?", "is_user": True, "muted": False},
                    {"name": "Новости канал", "unread": 90, "last": "реклама", "is_user": False, "muted": False},
                    {"name": "Болтун", "unread": 9, "last": "мемы", "is_user": True, "muted": True}]
    at.TG_CACHE.update(at=0.0, rows=[], busy=False)
    with mock.patch.object(at, "_plugin", lambda n: TG if n == "telegram" else None):
        first = at.src_telegram()
        check("лента не ждёт сети: первый раз пусто, чтение Telegram запущено в фоне", first == [] and at.TG_CACHE["busy"])
        at._tg_refresh(TG)                      # в песочнице фоновые потоки заглушены — делаем то, что сделал бы поток
        check("после чтения в фоне — кэш на 3 минуты, без повторного запроса", at.TG_CACHE["rows"] and not at.TG_CACHE["busy"])
        rows = at.src_telegram()
    names = [r["title"] for r in rows]
    check("только личные незаглушённые чаты", names and all("канал" not in n and "Болтун" not in n for n in names), str(names))
    by = {r["title"]: r for r in rows}
    check("срочное сообщение — «важно», обычное ниже", at.level_of(by["Сообщение от Ахмад"]["score"]) == "high"
          and by["Сообщение от Мама"]["score"] < by["Сообщение от Ахмад"]["score"])
    check("все из Telegram — одна группа (без потока дублей)", {r["group"] for r in rows} == {"telegram"})
    check("кнопка «Поручить» — прочитать этот чат", by["Сообщение от Ахмад"]["action"] == "Прочитай сообщения от Ахмад")
    with mock.patch.object(at, "_plugin", lambda n: None):
        check("личный Telegram не подключён — ничего не выдумывается", at.src_telegram() == [])


def t_files():
    js = (ROOT / "web/v4/app.js").read_text(encoding="utf-8")
    check("окно: страница «ИИ» в меню", 'ai: { t: "ИИ", i: "brain" }' in js and "async ai()" in js)
    check("окно: проверка, вкл/выкл, роли, лимиты", all(k in js for k in ('"ai-test"', '"ai-toggle"', '"ai-budget"', "data-ai-role")))
    check("окно: больше не отправляет в классическое окно за настройками ИИ", "в классическом окне, раздел API" not in js)


def main():
    with mock.patch.object(core, "DATA", TMP), \
            mock.patch.object(core, "save_setting", lambda sec, k, v: core.CONFIG.setdefault(sec, {}).__setitem__(k, v)), \
            mock.patch.dict(core.CONFIG, {"orchestrator": {}}):
        core.load_plugins()
        t_ai()
        t_telegram()
        t_files()
    print("stage 97:", "OK" if not FAILS else f"FAIL ({len(FAILS)}): {FAILS}")
    return 1 if FAILS else 0


if __name__ == "__main__":
    sys.exit(main())
