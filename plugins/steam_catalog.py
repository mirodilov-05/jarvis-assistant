"""The Steam catalogue: every game, not only the installed ones; genres; your own names; the games you play most.

«Запусти игру Apex Legends» when it is not installed → found in the Steam store: «Установить через Steam?»
«Какие у меня шутеры» / «найди игру жанра стратегия» — genres come from the Steam store, cached in data/game_meta.json.
«Переименуй игру Counter-Strike 2 в контра» — your own name for a game. The home widget «Игры» has buttons for the
games you start most often.
"""
from __future__ import annotations

import os
import re
import sys
import threading
import time

import requests

import core
from core import Ctx, ask_confirm, skill

META = core.DATA / "game_meta.json"          # {appid: {"name", "genres": [...], "free": bool}}
NAMES = core.DATA / "game_names.json"        # {your name: real name}
STATS = core.DATA / "game_stats.json"        # {real name: {"count", "last", "launch"}}
STORE = "https://store.steampowered.com/api"
_lock = threading.Lock()

GENRES = {  # spoken word -> a part of Steam's Russian genre name
    "шутер": "экшен", "стрелялк": "экшен", "экшен": "экшен", "action": "экшен", "стратеги": "стратеги", "рпг": "ролев",
    "ролев": "ролев", "гонк": "гонки", "спорт": "спорт", "симулятор": "симулятор", "приключен": "приключен",
    "инди": "инди", "казуальн": "казуальн", "бесплатн": "бесплатн", "ммо": "mmo", "онлайн": "mmo",
}


def games_mod():
    return sys.modules.get("jarvis_plugin_games")


def appid(game: dict) -> str:
    m = re.search(r"rungameid/(\d+)", game.get("launch", ""))
    return m.group(1) if m else ""


# ------------------------------------------------------------------ names and stats

def user_names() -> dict:
    return core.load_json(NAMES, {}) or {}


def real_name(spoken: str) -> str:
    s = spoken.lower().strip()
    return user_names().get(s, spoken)


def record_launch(game: dict) -> None:
    with _lock:
        st = core.load_json(STATS, {}) or {}
        e = st.setdefault(game["name"], {"count": 0})
        e.update(count=e["count"] + 1, last=int(time.time()), launch=game["launch"])
        core.save_json(STATS, st)


def top_games(n: int = 6) -> list[dict]:
    st = core.load_json(STATS, {}) or {}
    return [{"name": k, **v} for k, v in sorted(st.items(), key=lambda kv: (-kv[1]["count"], -kv[1].get("last", 0)))[:n]]


# ------------------------------------------------------------------ the store

def store_search(term: str) -> list[dict]:
    try:
        r = requests.get(f"{STORE}/storesearch/", params={"term": term, "l": "russian", "cc": "RU"}, timeout=8)
        items = r.json().get("items", []) if r.ok else []
    except (requests.RequestException, ValueError):
        return []
    skip = re.compile(r"soundtrack|саундтрек|dlc|pack|набор|artbook|demo|player profiles", re.I)
    return [{"id": str(i["id"]), "name": i["name"]} for i in items if not skip.search(i["name"])]


def details(app: str) -> dict:
    meta = core.load_json(META, {}) or {}
    if app in meta:
        return meta[app]
    try:
        r = requests.get(f"{STORE}/appdetails", params={"appids": app, "filters": "basic,genres", "l": "russian"}, timeout=8)
        d = (r.json().get(app) or {}).get("data") or {}
    except (requests.RequestException, ValueError):
        return {}
    info = {"name": d.get("name", ""), "genres": [g["description"] for g in d.get("genres", [])], "free": bool(d.get("is_free"))}
    with _lock:
        meta = core.load_json(META, {}) or {}
        meta[app] = info
        core.save_json(META, meta)
    return info


def fill_genres(limit: int = 60) -> int:
    """Genres for the installed Steam games (once; a few seconds), in the background at start."""
    g = games_mod()
    if not g:
        return 0
    meta, n = core.load_json(META, {}) or {}, 0
    for game in g.all_games():
        a = appid(game)
        if a and a not in meta and n < limit:
            details(a)
            n += 1
            time.sleep(0.3)
    return n


@core.on_start
def _genres_later() -> None:
    time.sleep(90)                      # after start-up, quietly
    try:
        fill_genres()
    except Exception:  # noqa: BLE001
        core.log.exception("steam genres")


def install_offer(ctx: Ctx, term: str):
    """Not installed: find it in the Steam store and offer to install."""
    found = store_search(term)
    if not found:
        return None
    first = found[0]
    info = details(first["id"])
    price = "бесплатная" if info.get("free") else "платная"

    def go() -> str:
        os.startfile(f"steam://install/{first['id']}" if info.get("free") else f"steam://store/{first['id']}")
        return f"Открываю {first['name']} в Steam." + ("" if info.get("free") else " Купить или установить можно на её странице.")

    genres = ", ".join(info.get("genres", [])[:3])
    return ask_confirm(ctx, f"«{first['name']}» не установлена. Это {price} игра{', ' + genres if genres else ''}. "
                            "Открыть её в Steam для установки?", go)


# ------------------------------------------------------------------ skills

@skill("games.genre", title={"ru": "Мои игры по жанру (шутеры, стратегии, гонки…)"},
       patterns={"ru": [r"^(?:джарвис )?(?:какие|покажи|найди|список)(?: у меня| мои)? (?P<g>шутер\w*|стрелялк\w*|экшен\w*|стратеги\w*|рпг|ролев\w*|"
                        r"гонк\w*|спорт\w*|симулятор\w*|приключен\w*|инди|казуальн\w*|бесплатн\w*|ммо|онлайн\w*)(?: игр\w*)?$",
                        r"^(?:джарвис )?(?:найди|покажи) игр\w* жанра (?P<g2>.+)$"]},
       examples={"ru": ["Какие у меня шутеры", "Найди игру жанра стратегия"]}, priority=5)
def by_genre(ctx: Ctx) -> str:
    word = (ctx.match.groupdict().get("g") or ctx.match.groupdict().get("g2") or "").lower()
    want = next((v for k, v in GENRES.items() if word.startswith(k)), word[:6])
    g = games_mod()
    meta = core.load_json(META, {}) or {}
    have = []
    for game in (g.all_games() if g else []):
        info = meta.get(appid(game)) or {}
        if any(want in x.lower() for x in info.get("genres", [])):
            have.append(game["name"])
    if not have:
        known = sum(1 for game in (g.all_games() if g else []) if appid(game) in meta)
        tail = "" if known else " Жанры ещё загружаются из Steam, спросите через минуту."
        return f"Игр жанра «{word}» у вас не нашёл.{tail}"
    return f"{word.capitalize()}: " + ", ".join(have[:12]) + "."


@skill("games.rename", title={"ru": "Своё название для игры"},
       patterns={"ru": [r"^(?:джарвис )?(?:переименуй|назови) игру (?P<a>.+?) (?:в|как) (?P<b>.+)$"]},
       examples={"ru": ["Переименуй игру Counter-Strike 2 в контра"]}, priority=5)
def rename(ctx: Ctx) -> str:
    g = games_mod()
    game = g.find_game(ctx.match.group("a")) if g else None
    if not game:
        return f"Не нашёл игру «{ctx.match.group('a')}»."
    new = ctx.match.group("b").strip().lower()
    names = user_names()
    names[new] = game["name"]
    core.save_json(NAMES, names)
    return f"Хорошо: «{new}» — это {game['name']}. Скажите «запусти игру {new}»."


@skill("games.top", title={"ru": "В какие игры я играю чаще всего"},
       patterns={"ru": [r"^(?:джарвис )?(?:в какие игры я (?:играю|играл) (?:чаще|больше) всего|мои любимые игры|частые игры)$"]},
       examples={"ru": ["Мои любимые игры"]}, priority=44)
def top(ctx: Ctx) -> str:
    t = top_games(5)
    if not t:
        return "Я ещё не запускал вам игры. Скажите «запусти игру …»."
    return "Чаще всего: " + ", ".join(f"{x['name']} ({x['count']})" for x in t) + "."


@core.api_route("GET", "/api/games")
async def api_games(_r):
    import asyncio

    from aiohttp import web
    g = games_mod()
    meta = core.load_json(META, {}) or {}
    every = await asyncio.to_thread(g.all_games) if g else []
    items = [{"name": x["name"], "store": x.get("store", ""), "genres": (meta.get(appid(x)) or {}).get("genres", [])} for x in every]
    return web.json_response({"top": top_games(6), "all": items, "names": user_names()})


@core.api_route("POST", "/api/games/launch")
async def api_games_launch(r):
    from aiohttp import web
    body = await r.json()
    name = str(body.get("name", ""))
    st = core.load_json(STATS, {}) or {}
    g = games_mod()
    game = {"name": name, "launch": st[name]["launch"]} if name in st else (g.find_game(name) if g else None)
    if not game:
        raise web.HTTPNotFound()
    os.startfile(game["launch"])
    record_launch(game)
    return web.json_response({"ok": True, "reply": f"Запускаю {game['name']}."})


core._LONG_OK.update({"games.rename"})
