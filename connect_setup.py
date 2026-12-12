"""Подключение ключей и аккаунтов владельцем: ИИ-ключи, Gmail, Outlook, Telegram-бот, облако.

Секреты вводит только владелец. Ключ набирается скрыто (getpass) в консоли «Подключить ключи и почту.bat»
или на странице «Настройки → Ключи». Хранится ключ только в Диспетчере учётных данных Windows
(connections.set_secret) и обратно не показывается.

Каждый ИИ-ключ сразу проверяется живым запросом в 5 токенов. Итог проверки — правда, а не «сохранено».

Gmail — OAuth «приложение для ПК» с PKCE. Владелец скачивает JSON клиента из Google Cloud. Дальше открывается
браузер, владелец сам входит в аккаунт, ответ принимается на 127.0.0.1. Права только на чтение (gmail.readonly).
Outlook — вход по коду устройства (Microsoft Entra, публичный клиент). Владелец вводит код на microsoft.com/devicelogin.
Права Mail.Read и offline_access.
"""
from __future__ import annotations

import base64
import hashlib
import json
import os
import secrets
import time
import urllib.parse
from dataclasses import dataclass
from pathlib import Path

AI = ["anthropic", "openai", "deepseek", "gemini", "groq", "xai"]
TITLE = {"anthropic": "Claude (Anthropic)", "openai": "GPT (OpenAI)", "deepseek": "DeepSeek", "gemini": "Gemini",
         "groq": "Groq", "xai": "Grok (xAI)", "local": "Локальная модель"}
GMAIL_SCOPE = "https://www.googleapis.com/auth/gmail.readonly"
GOOGLE_AUTH = "https://accounts.google.com/o/oauth2/v2/auth"
GOOGLE_TOKEN = "https://oauth2.googleapis.com/token"
MS_SCOPE = "Mail.Read offline_access"
MS_BASE = "https://login.microsoftonline.com/{tenant}/oauth2/v2.0"


def _secret(name: str) -> str:
    import connections
    return connections.get_secret(name)


def _save(name: str, value: str) -> None:
    import connections
    connections.set_secret(name, value)


def _http():
    import requests
    return requests


# ---------- ИИ-ключи ----------

def anthropic_profile() -> bool:
    """Вход через `ant auth login` (или ANTHROPIC_API_KEY в окружении): ключ в Диспетчере тогда не нужен."""
    if os.environ.get("ANTHROPIC_API_KEY") or os.environ.get("ANTHROPIC_AUTH_TOKEN"):
        return True
    cfg = Path(os.environ.get("ANTHROPIC_CONFIG_DIR") or Path.home() / ".config" / "anthropic")
    return cfg.is_dir() and any(cfg.rglob("*.json"))


def save_ai_key(name: str, value: str) -> None:
    if name not in AI:
        raise ValueError(name)
    _save(f"{name}:api_key", value.strip())


def check_ai(name: str) -> tuple[bool, str]:
    """Живая проверка: один короткий вопрос этому провайдеру. (работает?, что сказать владельцу)."""
    from orchestrator import providers as pv
    p = pv.CLASSES[name]()
    if not p.has_key():
        return False, f"ключа нет — взять: {pv.SPEC[name][2]}"
    try:
        r = p.complete("Ответь одним словом.", [{"role": "user", "content": "Скажи: ок"}], max_tokens=16)
    except pv.ProviderError as e:
        why = {"auth": "ключ не принят (неверный или отозван)", "no_key": "ключа нет",
               "rate_limit": "лимит запросов или нет средств на счёте", "network": "нет связи с сервером",
               "timeout": "сервер не ответил вовремя", "server": "ошибка на стороне сервера",
               "bad_request": "запрос отклонён (модель недоступна этому ключу?)",
               "refused": "модель отказалась отвечать"}.get(e.kind, e.kind)
        return False, f"{why}{(': ' + e.detail[:120]) if e.detail and e.kind in ('bad_request', 'server') else ''}"
    except Exception as e:  # noqa: BLE001
        return False, f"сбой проверки: {str(e)[:120]}"
    return True, f"работает ({r.model}, {r.ms} мс)"


# ---------- Gmail: OAuth для ПК с PKCE ----------

def read_google_client(path: str | Path) -> dict:
    """JSON клиента из Google Cloud Console (тип «Приложение для ПК»): {"installed": {client_id, client_secret}}."""
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    c = data.get("installed") or data.get("web") or {}
    if not c.get("client_id"):
        raise ValueError("в файле нет client_id — нужен JSON клиента типа «Приложение для ПК»")
    return {"client_id": c["client_id"], "client_secret": c.get("client_secret", "")}


def pkce() -> tuple[str, str]:
    verifier = secrets.token_urlsafe(64)[:96]
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
    return verifier, challenge


def gmail_auth_url(client_id: str, redirect: str, state: str, challenge: str) -> str:
    q = {"client_id": client_id, "redirect_uri": redirect, "response_type": "code", "scope": GMAIL_SCOPE,
         "access_type": "offline", "prompt": "consent", "state": state, "code_challenge": challenge,
         "code_challenge_method": "S256"}
    return f"{GOOGLE_AUTH}?{urllib.parse.urlencode(q)}"


def gmail_exchange(client: dict, code: str, redirect: str, verifier: str) -> dict:
    r = _http().post(GOOGLE_TOKEN, data={"client_id": client["client_id"], "client_secret": client.get("client_secret", ""),
                                         "code": code, "code_verifier": verifier, "redirect_uri": redirect,
                                         "grant_type": "authorization_code"}, timeout=20)
    if r.status_code != 200:
        raise RuntimeError(f"Google не выдал токен ({r.status_code}): {r.text[:160]}")
    tok = r.json()
    if not tok.get("refresh_token"):
        raise RuntimeError("Google не выдал refresh_token — удалите доступ приложения в аккаунте Google и повторите")
    return {"client_id": client["client_id"], "client_secret": client.get("client_secret", ""),
            "refresh_token": tok["refresh_token"]}


def listen_loopback():
    """Приём ответа браузера на 127.0.0.1 (случайный порт), без потоков. (адрес возврата, ждать(секунд) -> параметры)."""
    import http.server
    got: dict = {}

    class H(http.server.BaseHTTPRequestHandler):
        def do_GET(self):  # noqa: N802
            q = dict(urllib.parse.parse_qsl(urllib.parse.urlsplit(self.path).query))
            if "code" in q or "error" in q:
                got.update(q)
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.end_headers()
            self.wfile.write("<h2>Можно закрыть вкладку и вернуться к Джарвису.</h2>".encode())

        def log_message(self, *a):
            pass

    srv = http.server.HTTPServer(("127.0.0.1", 0), H)
    srv.timeout = 0.5

    def wait(seconds: float) -> dict:
        end = time.time() + seconds
        try:
            while time.time() < end and not got:
                srv.handle_request()
        finally:
            srv.server_close()
        return got
    return f"http://127.0.0.1:{srv.server_port}/", wait


def gmail_login(client_file: str | Path, open_browser=None, wait: float = 300.0, listen=None) -> dict:
    """Весь вход в Gmail: браузер → владелец входит сам → ответ на 127.0.0.1 → обмен кода. Сохраняет gmail:oauth."""
    client = read_google_client(client_file)
    verifier, challenge = pkce()
    state = secrets.token_urlsafe(24)
    redirect, receive = (listen or listen_loopback)()
    (open_browser or __import__("webbrowser").open)(gmail_auth_url(client["client_id"], redirect, state, challenge))
    got = receive(wait)
    if got.get("state") != state:                      # ответ не на наш запрос — не принимаем
        raise RuntimeError("вход не завершён: " + (got.get("error") or ("чужой ответ" if got else "нет ответа от браузера")))
    if not got.get("code"):
        raise RuntimeError(f"вход не завершён: {got.get('error', 'нет кода')}")
    data = gmail_exchange(client, got["code"], redirect, verifier)
    _save("gmail:oauth", json.dumps(data))
    return data


# ---------- Outlook: код устройства ----------

@dataclass
class DeviceCode:
    device_code: str
    user_code: str
    url: str
    interval: int
    expires: float
    message: str


def outlook_start(client_id: str, tenant: str = "common") -> DeviceCode:
    r = _http().post(f"{MS_BASE.format(tenant=tenant)}/devicecode", data={"client_id": client_id, "scope": MS_SCOPE},
                     timeout=20)
    if r.status_code != 200:
        raise RuntimeError(f"Microsoft не выдал код ({r.status_code}): {r.text[:160]}")
    d = r.json()
    return DeviceCode(d["device_code"], d["user_code"], d.get("verification_uri", "https://microsoft.com/devicelogin"),
                      int(d.get("interval", 5)), time.time() + int(d.get("expires_in", 900)), d.get("message", ""))


def outlook_finish(client_id: str, dc: DeviceCode, tenant: str = "common", sleep=time.sleep) -> dict:
    """Ждёт, пока владелец введёт код. Сохраняет outlook:oauth."""
    interval = dc.interval
    while time.time() < dc.expires:
        sleep(interval)
        r = _http().post(f"{MS_BASE.format(tenant=tenant)}/token", timeout=20, data={
            "client_id": client_id, "device_code": dc.device_code,
            "grant_type": "urn:ietf:params:oauth:grant-type:device_code"})
        d = r.json() if r.content else {}
        if r.status_code == 200 and d.get("refresh_token"):
            data = {"client_id": client_id, "tenant": tenant, "refresh_token": d["refresh_token"]}
            _save("outlook:oauth", json.dumps(data))
            return data
        err = d.get("error", "")
        if err == "authorization_pending":
            continue
        if err == "slow_down":
            interval += 5
            continue
        raise RuntimeError(f"вход не завершён: {err or r.status_code} {d.get('error_description', '')[:120]}")
    raise RuntimeError("код устарел — начните заново")


# ---------- Общий статус ----------

def status_all(live: bool = False) -> list[tuple[str, bool, str]]:
    """[(что, готово?, подробность)]. live=True — ИИ-ключи проверяются запросом, иначе только «ключ есть»."""
    from orchestrator import providers as pv
    out = []
    for name in AI:
        if live:
            ok, why = check_ai(name)
        else:
            ok = pv.CLASSES[name]().has_key()
            why = "ключ сохранён" if ok else f"нет ключа — взять: {pv.SPEC[name][2]}"
        out.append((TITLE[name], ok, why))
    loc = pv.CLASSES["local"]()
    out.append((TITLE["local"], loc.has_key(), f"модель {loc.model}" if loc.has_key() else
                "не задана — по желанию: Ollama и [orchestrator] local_model"))
    for name, title in (("gmail", "Gmail"), ("outlook", "Outlook")):
        raw = _secret(f"{name}:oauth")
        out.append((title, bool(raw), "вход выполнен (только чтение)" if raw else "не подключён — «Подключить ключи и почту.bat»"))
    try:
        import connections
        boxes = connections.load().get("email", [])
    except Exception:  # noqa: BLE001
        boxes = []
    imap = [b["address"] for b in boxes if _secret(f"email:{b['address']}")]
    out.append(("Почта IMAP", bool(imap), f"ящиков: {len(imap)}" if imap else "нет — «Настройки → Подключения → Почта»"))
    tg = _secret("telegram_bot:token")
    out.append(("Telegram-бот", bool(tg), "токен сохранён" if tg else "нет токена — @BotFather, затем «Настройки → Ключи»"))
    node = _secret("cloud:node_token")
    out.append(("Облако 24/7", bool(node), "токен ноды сохранён" if node else "нужен свой VPS — cloud_core/README.md"))
    try:
        import browser_automation
        pw = browser_automation.installed()
    except Exception:  # noqa: BLE001
        pw = False
    out.append(("Браузер (Playwright)", pw, "установлен" if pw else "не установлен — пункт 6 в мастере"))
    return out


def say_status(live: bool = False) -> str:
    rows = status_all(live)
    ready = [n for n, ok, _ in rows if ok]
    missing = [f"{n}: {why}" for n, ok, why in rows if not ok and n != TITLE["local"]]     # локальная — по желанию
    head = f"Готово {len(ready)} из {len(rows)}" + (f": {', '.join(ready)}." if ready else ".")
    return head + (" Не хватает — " + "; ".join(missing) + "." if missing else " Всё подключено.")
