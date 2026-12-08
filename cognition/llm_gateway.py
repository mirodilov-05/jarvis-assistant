"""LLM-шлюз: тиры моделей и бесшовный fallback при 429, таймаутах и сбоях провайдера.

Идея: вызывающий код просит ответ у тира (`fast` — роутинг и простые ответы, `smart` — конспекты, код, анализ),
а шлюз сам перебирает провайдеров. Ошибка 429 не роняет сценарий: модель уходит «в остывание» на время из
заголовка/текста ответа, следующий провайдер получает ТЕ ЖЕ сообщения (контекст не теряется). Последняя ступень —
локальная Ollama (если разрешена и не идёт игра).

Транспорт вынесен в `Backend`, поэтому шлюз целиком проверяется тестами без сети.
"""

from __future__ import annotations

import json
import logging
import re
import threading
import time
from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Callable, Optional, Protocol

log = logging.getLogger("jarvis.gateway")


class Tier(str, Enum):
    fast = "fast"
    smart = "smart"


class LLMError(Exception):
    """Провайдер не смог ответить."""


class RateLimited(LLMError):
    def __init__(self, msg: str = "rate limited", retry_after: float = 20.0):
        super().__init__(msg)
        self.retry_after = retry_after


class ProviderError(LLMError):
    def __init__(self, msg: str, cooldown: float = 5.0, fatal: bool = False):
        super().__init__(msg)
        self.cooldown = cooldown
        self.fatal = fatal            # модели нет / ключ неверный: не пробовать долго


class AllProvidersFailed(LLMError):
    def __init__(self, attempts: list["Attempt"]):
        self.attempts = attempts
        super().__init__("; ".join(f"{a.provider}/{a.model}: {a.error}" for a in attempts) or "нет доступных провайдеров")


@dataclass
class Attempt:
    provider: str
    model: str
    ok: bool
    ms: int = 0
    status: str = ""
    error: str = ""


@dataclass
class LLMResult:
    text: str
    tool_calls: list[tuple[str, dict]]
    provider: str
    model: str
    tier: Tier
    ms: int
    attempts: list[Attempt] = field(default_factory=list)

    @property
    def fallback_used(self) -> bool:
        return len(self.attempts) > 1


class Backend(Protocol):
    name: str
    model: str
    is_local: bool

    def call(self, messages: list[dict], tools: Optional[list[dict]], max_tokens: int, temperature: float,
             timeout: float, json_mode: bool) -> tuple[str, list[tuple[str, dict]]]: ...


# ---------------------------------------------------------------------------
# разбор «когда можно повторить»
# ---------------------------------------------------------------------------

_RETRY = re.compile(r"try again in\s+([\d.]+)\s*(ms|s|m)\b", re.I)


def parse_retry_after(text: str = "", headers: Optional[dict] = None, default: float = 20.0, cap: float = 120.0) -> float:
    """Секунды до следующей попытки: заголовок Retry-After, либо фраза «try again in 8.9s» из тела ответа."""
    headers = {str(k).lower(): v for k, v in (headers or {}).items()}
    val = None
    if "retry-after" in headers:
        try:
            val = float(headers["retry-after"])
        except (TypeError, ValueError):
            val = None
    if val is None:
        m = _RETRY.search(text or "")
        if m:
            n = float(m.group(1))
            val = n / 1000 if m.group(2).lower() == "ms" else n * 60 if m.group(2).lower() == "m" else n
    if val is None:
        val = default
    return max(0.5, min(cap, val + 0.3))        # небольшой запас, чтобы не упереться в границу окна


# ---------------------------------------------------------------------------
# реальные бэкенды: облако проекта (cloud.py) и локальная Ollama
# ---------------------------------------------------------------------------

def clean_json(text: str) -> Optional[str]:
    """JSON-ответ модели: снимает ```json-обёртку и текст вокруг объекта. None — это не JSON (нужна другая модель)."""
    s = re.sub(r"^```(?:json)?\s*|\s*```$", "", (text or "").strip())
    for cand in (s, s[s.find("{"): s.rfind("}") + 1] if "{" in s else ""):
        if not cand:
            continue
        try:
            json.loads(cand)
            return cand
        except json.JSONDecodeError:
            continue
    return None


class CloudBackend:
    is_local = False

    def __init__(self, name: str, base: str, model: str):
        self.name, self.base, self.model = name, base, model

    def call(self, messages, tools, max_tokens, temperature, timeout, json_mode):
        import cloud
        import requests
        body = cloud._body(self.model, messages, tools, max_tokens, temperature)
        if json_mode and not tools and self.name in ("groq", "deepseek", "openai"):
            body["response_format"] = {"type": "json_object"}
        headers = {"Authorization": f"Bearer {cloud.key(self.name)}"}
        try:
            r = cloud._http.post(f"{self.base}/chat/completions", headers=headers, json=body, timeout=timeout)
            if r.status_code == 400 and "reasoning" in r.text.lower() and "reasoning_effort" in body:
                body.pop("reasoning_effort")
                r = cloud._http.post(f"{self.base}/chat/completions", headers=headers, json=body, timeout=timeout)
            if r.status_code == 400 and "response_format" in body and "response_format" in r.text:
                body.pop("response_format")
                r = cloud._http.post(f"{self.base}/chat/completions", headers=headers, json=body, timeout=timeout)
        except requests.RequestException as e:
            raise ProviderError(e.__class__.__name__, cooldown=5.0) from e
        code = r.status_code
        if code == 429:
            raise RateLimited(r.text[:160], parse_retry_after(r.text, dict(r.headers)))
        if code in (401, 403):
            raise ProviderError(f"ключ не принят ({code})", cooldown=600.0, fatal=True)
        if code in (404,) or (code == 400 and re.search(r"model_not_found|decommissioned|does not exist", r.text)):
            cloud._DEAD.add(self.model)
            raise ProviderError(f"модели нет ({code})", cooldown=3600.0, fatal=True)
        if code in (408, 409, 425) or code >= 500:
            raise ProviderError(f"HTTP {code}", cooldown=8.0)
        if code != 200:
            raise ProviderError(f"HTTP {code}: {r.text[:120]}", cooldown=30.0)
        msg = (r.json().get("choices") or [{}])[0].get("message") or {}
        calls = []
        for c in msg.get("tool_calls") or []:
            fn = c.get("function") or {}
            args = fn.get("arguments") or {}
            if isinstance(args, str):
                try:
                    args = json.loads(args or "{}")
                except json.JSONDecodeError:   # инструмент с пустыми аргументами = «полудело»; берём другую модель
                    raise ProviderError(f"битый JSON аргументов {fn.get('name', '')}", cooldown=2.0)
            calls.append((fn.get("name", ""), args if isinstance(args, dict) else {}))
        text = re.sub(r"<think>.*?</think>", "", msg.get("content") or "", flags=re.S).strip()
        if not text and not calls:
            raise ProviderError("пустой ответ", cooldown=3.0)
        return text, calls


class OllamaBackend:
    name = "ollama"
    is_local = True

    def __init__(self, model: str, url: str = "http://127.0.0.1:11434"):
        self.model, self.url = model, url

    def call(self, messages, tools, max_tokens, temperature, timeout, json_mode):
        import requests
        body: dict[str, Any] = {"model": self.model, "messages": messages, "stream": False, "think": False,
                                "keep_alive": "5m", "options": {"num_predict": max_tokens, "temperature": temperature}}
        if json_mode:
            body["format"] = "json"
        try:
            r = requests.post(self.url + "/api/chat", json=body, timeout=max(timeout, 60))
        except requests.RequestException as e:
            raise ProviderError("Ollama недоступна: " + e.__class__.__name__, cooldown=30.0) from e
        if r.status_code != 200:
            raise ProviderError(f"Ollama HTTP {r.status_code}", cooldown=30.0)
        text = ((r.json().get("message") or {}).get("content") or "").strip()
        text = re.sub(r"<think>.*?</think>", "", text, flags=re.S).strip()
        if not text:
            raise ProviderError("пустой ответ Ollama", cooldown=10.0)
        return text, []


def default_backends(tier: Tier) -> list[Backend]:
    """Порядок попыток для тира. Быстрый тир начинает с лёгких моделей, умный — с мощных; потом всё остальное."""
    import cloud
    import core
    cfg = core.CONFIG.get("gateway", {}) or {}
    fast = list(cfg.get("fast_models", ["openai/gpt-oss-20b", "qwen/qwen3.8-27b"]))
    smart = list(cfg.get("smart_models", [cloud.setting("llm_model", "openai/gpt-oss-120b"),
                                          cloud.setting("llm_backup_model", "qwen/qwen3.8-27b")]))
    first = fast if tier == Tier.fast else smart
    second = smart if tier == Tier.fast else fast
    order = list(dict.fromkeys([m for m in first + second if m]))
    out: list[Backend] = []
    seen = set()
    provs = cloud._providers(False)
    groq = {m: (n, b) for n, b, m in provs if n == "groq"}
    for m in order:                                   # сначала модели Groq в порядке тира
        if m in groq and m not in cloud._DEAD:
            out.append(CloudBackend("groq", groq[m][1], m))
            seen.add(("groq", m))
    for n, b, m in provs:                             # затем всё остальное, что есть у проекта (Gemini, DeepSeek…)
        if (n, m) not in seen:
            out.append(CloudBackend(n, b, m))
            seen.add((n, m))
    pref = cloud.setting("prefer", "")
    if pref:                                          # «отвечай через Gemini»: понимание команд тоже сначала через него
        out.sort(key=lambda b: getattr(b, "name", "") != pref)
    local_ok = bool(cfg.get("local_fallback", True)) and not core.CONFIG.get("_game_mode")
    if local_ok:
        llm_cfg = core.CONFIG.get("llm", {}) or {}
        out.append(OllamaBackend(llm_cfg.get("model", "qwen3.5:2b-q4_K_M"), llm_cfg.get("ollama_url", "http://127.0.0.1:11434")))
    return out


# ---------------------------------------------------------------------------
# шлюз
# ---------------------------------------------------------------------------

class LLMGateway:
    def __init__(self, backends_for: Optional[Callable[[Tier], list[Backend]]] = None,
                 clock: Callable[[], float] = time.monotonic, sleep: Callable[[float], None] = time.sleep,
                 max_wait: float = 4.0, deadline: float = 40.0):
        self._backends_for = backends_for or default_backends
        self._clock, self._sleep = clock, sleep
        self.max_wait = max_wait
        self.deadline = deadline
        self._cool: dict[tuple[str, str], float] = {}
        self._lock = threading.RLock()
        self.stats: dict[str, Any] = {"calls": 0, "fallbacks": 0, "rate_limits": 0, "failures": 0,
                                      "last_provider": "", "last_model": "", "last_ms": 0}

    # --- остывание ---------------------------------------------------------
    def _cooling(self, b: Backend) -> float:
        with self._lock:
            return max(0.0, self._cool.get((b.name, b.model), 0.0) - self._clock())

    def cool(self, b: Backend, seconds: float) -> None:
        with self._lock:
            self._cool[(b.name, b.model)] = self._clock() + seconds

    def cooldowns(self) -> dict[str, float]:
        now = self._clock()
        with self._lock:
            return {f"{p}/{m}": round(u - now, 1) for (p, m), u in self._cool.items() if u > now}

    # --- вызов ---------------------------------------------------------------
    def chat(self, messages: list[dict], tier: Tier = Tier.smart, tools: Optional[list[dict]] = None,
             max_tokens: int = 400, temperature: float = 0.3, timeout: float = 12.0, json_mode: bool = False) -> LLMResult:
        """Ответ модели. Сообщения не меняются между попытками: контекст сохраняется при любом fallback."""
        t0 = self._clock()
        attempts: list[Attempt] = []
        backends = self._backends_for(tier)
        pending = list(backends)
        raw: Optional[tuple[str, Backend]] = None      # битый JSON: отдадим вызывающему, если никто не ответил лучше
        for round_no in range(2):
            skipped: list[Backend] = []
            for b in pending:
                if self._clock() - t0 > self.deadline:
                    break
                if self._cooling(b) > 0:
                    skipped.append(b)
                    continue
                a0 = self._clock()
                try:
                    text, calls = b.call(messages, tools if not b.is_local else None, max_tokens, temperature, timeout, json_mode)
                    if json_mode and not calls:
                        fixed = clean_json(text)
                        if fixed is None:
                            raw = raw or (text, b)
                            raise ProviderError("битый JSON в ответе", cooldown=0.0)
                        text = fixed
                except RateLimited as e:
                    self.cool(b, e.retry_after)
                    attempts.append(Attempt(b.name, b.model, False, int((self._clock() - a0) * 1000), "429", str(e)[:120]))
                    with self._lock:
                        self.stats["rate_limits"] += 1
                    log.warning("429 %s/%s: пауза %.1f c, беру следующего", b.name, b.model, e.retry_after)
                    continue
                except ProviderError as e:
                    self.cool(b, e.cooldown)
                    attempts.append(Attempt(b.name, b.model, False, int((self._clock() - a0) * 1000), "error", str(e)[:120]))
                    log.warning("сбой %s/%s: %s", b.name, b.model, e)
                    continue
                except Exception as e:  # noqa: BLE001 — любой неожиданный сбой транспорта не должен ронять сценарий
                    self.cool(b, 10.0)
                    attempts.append(Attempt(b.name, b.model, False, int((self._clock() - a0) * 1000), "exception", repr(e)[:120]))
                    log.exception("неожиданный сбой %s/%s", b.name, b.model)
                    continue
                ms = int((self._clock() - a0) * 1000)
                attempts.append(Attempt(b.name, b.model, True, ms, "200"))
                with self._lock:
                    self.stats.update(calls=self.stats["calls"] + 1, last_provider=b.name, last_model=b.model, last_ms=ms,
                                      fallbacks=self.stats["fallbacks"] + (1 if len(attempts) > 1 else 0))
                return LLMResult(text, calls, b.name, b.model, tier, int((self._clock() - t0) * 1000), attempts)
            # все доступные упали; если кто-то лишь остывает и ждать недолго — подождём один раз и повторим их
            if round_no == 0:
                cooling = [b for b in pending if self._cooling(b) > 0]   # и пропущенные, и только что получившие 429
                if cooling:
                    wait = min(self._cooling(b) for b in cooling)
                    if 0 < wait <= self.max_wait and self._clock() - t0 + wait < self.deadline:
                        self._sleep(wait)
                        pending = cooling
                        continue
            break
        if raw:                                          # все дали битый JSON: пусть вызывающий попросит починить
            text, b = raw
            return LLMResult(text, [], b.name, b.model, tier, int((self._clock() - t0) * 1000), attempts)
        with self._lock:
            self.stats["failures"] += 1
        raise AllProvidersFailed(attempts)

    def snapshot(self) -> dict[str, Any]:
        with self._lock:
            return {**self.stats, "cooldowns": self.cooldowns()}


_GATEWAY: Optional[LLMGateway] = None


def get_gateway() -> LLMGateway:
    global _GATEWAY
    if _GATEWAY is None:
        _GATEWAY = LLMGateway()
    return _GATEWAY
