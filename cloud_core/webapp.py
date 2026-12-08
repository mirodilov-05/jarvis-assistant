"""Telegram Mini App Джарвиса: окно внутри бота (сфера, разговор, дела, заметки, напоминания, память, ноутбук).

Вход — только по подписи Telegram (initData), её проверяем ключом бота: открыть окно может лишь владелец (TG_OWNER_ID).
Для проверки из обычного браузера годится и ADMIN_TOKEN в заголовке Authorization: Bearer … (в адрес токен не кладём).
https://core.telegram.org/bots/webapps#validating-data-received-via-the-mini-app
"""

from __future__ import annotations

import hashlib
import hmac
import json
import time
from typing import Optional
from urllib.parse import parse_qsl

from aiohttp import web

MAX_AGE_S = 7 * 86400


def check_init_data(init_data: str, bot_token: str, owner: int, now: Optional[float] = None) -> Optional[dict]:
    """Возвращает пользователя Telegram, если подпись верна, свежая и это владелец; иначе None."""
    if not init_data or not bot_token:
        return None
    try:
        pairs = dict(parse_qsl(init_data, keep_blank_values=True, strict_parsing=True))
    except ValueError:
        return None
    got = pairs.pop("hash", "")          # всё остальное, включая signature, входит в строку проверки
    check = "\n".join(f"{k}={v}" for k, v in sorted(pairs.items()))
    secret = hmac.new(b"WebAppData", bot_token.encode(), hashlib.sha256).digest()
    want = hmac.new(secret, check.encode(), hashlib.sha256).hexdigest()
    if not got or not hmac.compare_digest(got, want):
        return None
    try:
        if (now or time.time()) - int(pairs.get("auth_date", "0")) > MAX_AGE_S:
            return None
        user = json.loads(pairs.get("user", "{}"))
    except (ValueError, TypeError):
        return None
    return user if int(user.get("id", 0)) == int(owner) else None


def sign_init_data(fields: dict, bot_token: str) -> str:
    """Для тестов: собрать initData так, как это делает Telegram."""
    from urllib.parse import urlencode
    check = "\n".join(f"{k}={v}" for k, v in sorted(fields.items()))
    secret = hmac.new(b"WebAppData", bot_token.encode(), hashlib.sha256).digest()
    return urlencode({**fields, "hash": hmac.new(secret, check.encode(), hashlib.sha256).hexdigest()})


class MiniApp:
    def __init__(self, core, bot_token: str, owner: int):
        self.core, self.bot_token, self.owner = core, bot_token, int(owner or 0)

    def _auth(self, r: web.Request) -> str:
        if check_init_data(r.headers.get("X-Tg-Init", ""), self.bot_token, self.owner):
            return "owner"
        return self.core._auth(r, "admin")          # 401, если ни подписи, ни токена

    @property
    def brain(self):
        return self.core.brain

    async def page(self, _r):
        from .server import HERE
        return web.FileResponse(HERE / "static" / "app.html", headers={"Cache-Control": "no-cache"})

    async def state(self, r):
        self._auth(r)
        m, st = self.brain.m, self.core.store
        nodes = st.nodes()
        return self.core.json({
            "now": time.time(), "laptop": {"online": st.node_online(), "nodes": nodes},
            "stats": m.stats(), "memory": m.snapshot(), "chat": m.history(int(r.query.get("n", "40") or 40)),
            "tasks": st.tasks(15), "approvals": st.approvals(), "ai": bool(self.brain.llm),
            "tz": str(getattr(self.brain.clock.tz, "key", "") or "UTC+5")})

    async def say(self, r):
        self._auth(r)
        b = await self.core._body(r)
        text = str(b.get("text", "")).strip()[:2000]
        if not text:
            return self.core.json({"error": "пустая фраза"}, 400)
        out = await self.brain.handle(text, source="app", idem=str(b.get("idem") or "")[:80])
        return self.core.json(out)

    async def item(self, r):
        """Правка из окна: add / done / undone / delete / edit для notes, todos, reminders, facts."""
        self._auth(r)
        b = await self.core._body(r)
        kind, act, m = b.get("kind"), b.get("action"), self.brain.m
        if kind not in ("notes", "todos", "reminders", "facts"):
            return self.core.json({"error": "kind: notes|todos|reminders|facts"}, 400)
        try:
            if act == "add":
                extra = {}
                if kind == "reminders":
                    at = self.brain.clock.parse_iso(b.get("at") or "") if b.get("at") else None
                    if not at:
                        at, _ = self.brain.clock.parse_when(str(b.get("when") or ""))
                    if not at:
                        return self.core.json({"error": "когда напомнить? например «через 30 минут» или 2026-12-08 09:00"}, 400)
                    extra["at"] = at
                if kind == "todos" and b.get("due"):
                    extra["due"] = self.brain.clock.parse_iso(b["due"]) or 0
                row = m.add(kind, str(b.get("text") or ""), "окно", **extra)
            elif act in ("done", "undone") and kind == "todos":
                row = m.update(kind, str(b.get("uid")), done=1 if act == "done" else 0)
            elif act == "edit":
                row = m.update(kind, str(b.get("uid")), text=str(b.get("text") or "").strip()[:2000])
            elif act == "delete":
                row = {"uid": b.get("uid")} if m.delete(kind, str(b.get("uid"))) else None
            else:
                return self.core.json({"error": "action: add|done|undone|edit|delete"}, 400)
        except ValueError as e:
            return self.core.json({"error": str(e)}, 400)
        return self.core.json({"ok": bool(row), "item": row}, 200 if row else 404)

    async def decide(self, r):
        self._auth(r)
        b = await self.core._body(r)
        t = self.core.store.decide(str(b.get("id", "")), b.get("decision") == "approve", who="app")
        return self.core.json({"ok": bool(t), "task": t}, 200 if t else 404)

    def routes(self) -> list:
        return [web.get("/app", self.page), web.get("/api/app/state", self.state), web.post("/api/app/say", self.say),
                web.post("/api/app/item", self.item), web.post("/api/app/decide", self.decide)]
