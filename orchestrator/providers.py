"""Адаптеры ИИ-провайдеров для оркестратора (Jarvis 2.0, фаза 3).

Один интерфейс: complete(system, messages, max_tokens) -> Reply(text, tokens, cost, ms, ...) или ProviderError.
  anthropic — официальный SDK `anthropic` (Messages API), модель по умолчанию claude-opus-5-5, серверный запасной
              путь при отказе модели (fallbacks="default", beta server-side-fallback-2026-07-01);
  openai, deepseek, gemini, groq — официальные REST-адреса этих провайдеров в формате chat/completions
              (у OpenAI это родной API; DeepSeek и Gemini официально дают совместимый адрес; пакета `openai` в venv нет).
Ключи — только в Диспетчере учётных данных Windows (connections: "<provider>:api_key"), в коде их нет.
Подписка ChatGPT / Claude / Gemini НЕ даёт API-доступа: нужен отдельный ключ (orchestrator.status() говорит, где взять).
Цены — для оценки бюджета: известные заданы, остальные берутся из [orchestrator] prices в config.toml; если цены нет,
стоимость считается неизвестной (None), а бюджет ограничивает токены и время.
"""
from __future__ import annotations

import time
from dataclasses import dataclass, field

SPEC = {
    # name: (модель по умолчанию, адрес, где взять ключ, цена $/1M (вход, выход) или None)
    "anthropic": ("claude-opus-5-5", "https://api.anthropic.com", "https://console.anthropic.com/ (или `ant auth login`)", (4.0, 20.0)),
    "openai": ("gpt-5-mini", "https://api.openai.com/v1", "https://platform.openai.com/api-keys", None),
    "deepseek": ("deepseek-chat", "https://api.deepseek.com/v1", "https://platform.deepseek.com/api_keys", None),
    "gemini": ("gemini-flash-latest", "https://generativelanguage.googleapis.com/v1beta/openai", "https://aistudio.google.com/apikey", None),
    "groq": ("openai/gpt-oss-120b", "https://api.groq.com/openai/v1", "https://console.groq.com/keys", None),
    "xai": ("grok-4-fast", "https://api.x.ai/v1", "https://console.x.ai/", None),
    # локальная модель (Ollama, LM Studio — любой сервер chat/completions на этом ПК): ключ не нужен, нужна модель
    # в [orchestrator] local_model; адрес — [orchestrator] local_url
    "local": ("", "http://127.0.0.1:11434/v1", "https://ollama.com/download → ollama pull qwen2.5:7b → [orchestrator] local_model", (0.0, 0.0)),
}


class ProviderError(RuntimeError):
    """kind: no_key | rate_limit | server | network | refused | bad_request | auth | no_money | timeout."""

    def __init__(self, provider: str, kind: str, detail: str = ""):
        super().__init__(f"{provider}: {kind} {detail}".strip())
        self.provider, self.kind, self.detail = provider, kind, detail


@dataclass
class Reply:
    provider: str
    model: str
    text: str
    tokens_in: int = 0
    tokens_out: int = 0
    cost: float | None = None
    ms: int = 0
    meta: dict = field(default_factory=dict)


def _setting(key: str, default=None):
    try:
        import core
        return core.setting("orchestrator", key, default)
    except Exception:  # noqa: BLE001
        return default


def _key(name: str) -> str:
    import connections
    return connections.get_secret(f"{name}:api_key")


def price(name: str) -> tuple[float, float] | None:
    custom = (_setting("prices", {}) or {}).get(name)
    if custom and len(custom) == 2:
        return float(custom[0]), float(custom[1])
    return SPEC[name][3]


def cost_of(name: str, tin: int, tout: int) -> float | None:
    p = price(name)
    return None if p is None else round(tin / 1e6 * p[0] + tout / 1e6 * p[1], 6)


class Provider:
    name = ""

    def __init__(self, model: str | None = None, timeout: float = 60.0):
        self.model = model or (_setting("models", {}) or {}).get(self.name) or SPEC[self.name][0]
        self.timeout = timeout

    def has_key(self) -> bool:
        return bool(_key(self.name))

    def complete(self, system: str, messages: list[dict], max_tokens: int = 2000) -> Reply:
        raise NotImplementedError


class AnthropicProvider(Provider):
    name = "anthropic"

    def has_key(self) -> bool:                          # ключ в Диспетчере или вход `ant auth login` / ANTHROPIC_API_KEY
        if _key(self.name):
            return True
        import connect_setup
        return connect_setup.anthropic_profile()

    def complete(self, system: str, messages: list[dict], max_tokens: int = 2000) -> Reply:
        import anthropic
        key = _key(self.name)
        if not key and not self.has_key():
            raise ProviderError(self.name, "no_key")
        # без ключа SDK сам берёт ANTHROPIC_API_KEY или профиль `ant auth login`
        client = (anthropic.Anthropic(api_key=key, timeout=self.timeout, max_retries=1) if key
                  else anthropic.Anthropic(timeout=self.timeout, max_retries=1))
        t0 = time.time()
        try:
            r = client.beta.messages.create(
                model=self.model, max_tokens=max(max_tokens, 1024), system=system, messages=messages,
                output_config={"effort": _setting("anthropic_effort", "medium")},
                betas=["server-side-fallback-2026-07-01"], fallbacks="default")
        except anthropic.RateLimitError as e:
            raise ProviderError(self.name, "rate_limit", str(e)[:200]) from e
        except anthropic.AuthenticationError as e:
            raise ProviderError(self.name, "auth", "ключ не принят") from e
        except anthropic.BadRequestError as e:
            raise ProviderError(self.name, "bad_request", str(e)[:200]) from e
        except anthropic.APITimeoutError as e:
            raise ProviderError(self.name, "timeout") from e
        except anthropic.APIStatusError as e:
            raise ProviderError(self.name, "server" if e.status_code >= 500 else "bad_request", str(e)[:200]) from e
        except anthropic.APIConnectionError as e:
            raise ProviderError(self.name, "network", str(e)[:200]) from e
        if r.stop_reason == "refusal":
            raise ProviderError(self.name, "refused", str(getattr(r.stop_details, "category", "") or ""))
        text = "".join(b.text for b in r.content if b.type == "text")
        tin, tout = int(r.usage.input_tokens or 0), int(r.usage.output_tokens or 0)
        return Reply(self.name, r.model, text, tin, tout, cost_of(self.name, tin, tout), int((time.time() - t0) * 1000),
                     {"stop_reason": r.stop_reason, "request_id": getattr(r, "_request_id", "")})


class ChatCompletionsProvider(Provider):
    """OpenAI / DeepSeek / Gemini / Groq: официальный HTTP chat/completions каждого провайдера."""

    def _auth(self) -> dict:
        key = _key(self.name)
        if not key:
            raise ProviderError(self.name, "no_key")
        return {"Authorization": f"Bearer {key}"}

    def _base(self) -> str:
        return SPEC[self.name][1]

    def complete(self, system: str, messages: list[dict], max_tokens: int = 2000) -> Reply:
        import requests
        headers = self._auth()
        body = {"model": self.model, "messages": [{"role": "system", "content": system}, *messages]}
        body["max_completion_tokens" if self.name == "openai" else "max_tokens"] = max_tokens
        t0 = time.time()
        try:
            r = requests.post(f"{self._base()}/chat/completions", json=body, timeout=self.timeout, headers=headers)
        except requests.Timeout as e:
            raise ProviderError(self.name, "timeout") from e
        except requests.RequestException as e:
            raise ProviderError(self.name, "network", e.__class__.__name__) from e
        if r.status_code == 429:
            raise ProviderError(self.name, "rate_limit", r.text[:200])
        if r.status_code in (401, 403):
            raise ProviderError(self.name, "auth", "ключ не принят")
        if r.status_code == 402 or "insufficient_balance" in r.text[:400].lower():
            raise ProviderError(self.name, "no_money", "на счёте нет денег")
        if r.status_code >= 500:
            raise ProviderError(self.name, "server", str(r.status_code))
        if r.status_code >= 400:
            raise ProviderError(self.name, "bad_request", r.text[:200])
        try:
            data = r.json()
            text = data["choices"][0]["message"].get("content") or ""
        except (ValueError, KeyError, IndexError) as e:
            raise ProviderError(self.name, "server", "битый ответ") from e
        u = data.get("usage") or {}
        tin, tout = int(u.get("prompt_tokens") or 0), int(u.get("completion_tokens") or 0)
        return Reply(self.name, data.get("model", self.model), text, tin, tout, cost_of(self.name, tin, tout),
                     int((time.time() - t0) * 1000), {"finish": data["choices"][0].get("finish_reason")})


def _make(name: str) -> type[ChatCompletionsProvider]:
    return type(f"{name.title()}Provider", (ChatCompletionsProvider,), {"name": name})


class LocalProvider(ChatCompletionsProvider):
    """Локальная модель: приватно, бесплатно, работает без интернета. Включается, когда задана [orchestrator] local_model."""
    name = "local"

    def __init__(self, model: str | None = None, timeout: float = 120.0):
        super().__init__(model or _setting("local_model", "") or "", timeout)

    def has_key(self) -> bool:
        return bool(self.model)

    def _auth(self) -> dict:
        if not self.model:
            raise ProviderError(self.name, "no_key", "не задана [orchestrator] local_model")
        return {}

    def _base(self) -> str:
        return str(_setting("local_url", SPEC["local"][1])).rstrip("/")


CLASSES: dict[str, type[Provider]] = {"anthropic": AnthropicProvider,
                                      **{n: _make(n) for n in ("openai", "deepseek", "gemini", "groq", "xai")},
                                      "local": LocalProvider}
