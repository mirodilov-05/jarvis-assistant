"""The list of everything Jarvis can do, for the window's «Команды → Что умеет Джарвис» (grouped, with examples)."""
from __future__ import annotations

import core

GROUPS = {  # plugin module -> the group the window shows
    "Компьютер": ("system", "desktop", "apps", "appfinder", "pc_plus", "pc_scan", "optimize", "sleep_cursor", "windows_plus", "look_plus", "setup_check", "daily_commands", "daily_batch3", "health", "activity_memory"),
    "Дела и время": ("tasks", "reminders", "goals", "notes", "notes_plus", "calendar_ics", "briefing", "greeting", "everyday", "everyday_more", "daily_batch2", "wellbeing", "office"),
    "Связь": ("messaging", "telegram", "tg_dictate", "whatsapp", "email_imap", "remote_ui"),
    "Медиа": ("music", "youtube", "youtube_plus", "tv_media", "prime_tv", "creator"),
    "Игры": ("games", "game_plus", "steam_catalog"),
    "ИИ и память": ("llm", "ai_brains", "cognition", "learning", "vision", "pro", "assist", "groq_lab"),
    "Режимы и голос": ("modes", "voice_id", "voice_packs", "recorder", "clap", "pet", "v3_skills", "basics"),
    "Свои команды": ("macros", "aliases", "action_rec"),
}


def group_of(module: str) -> str:
    m = (module or "").replace("jarvis_plugin_", "")
    return next((g for g, mods in GROUPS.items() if m in mods), "Другое")


@core.api_route("GET", "/api/skills/list")
async def api_skills(_r):
    from aiohttp import web
    out = []
    for s in core.SKILLS:
        title = s.title.get("ru") if isinstance(s.title, dict) else s.title
        ex = s.examples.get("ru", []) if isinstance(s.examples, dict) else []
        if title and ex:
            out.append({"name": s.name, "title": title, "examples": ex, "group": group_of(s.module)})
    order = list(GROUPS) + ["Другое"]
    out.sort(key=lambda x: (order.index(x["group"]), x["title"]))
    return web.json_response({"items": out, "count": len(core.SKILLS)})
