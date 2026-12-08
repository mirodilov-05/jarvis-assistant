"""Видео голосом: найти и включить, переключаться между найденными, пауза, скорость, пересказ видео.

Работает с YouTube в браузере. Найденные ролики запоминаются очередью: «следующее видео», «включи второе»,
«какие видео нашёл». Клавиши посылаются только окну YouTube, а если оно не в фокусе — фразу получают музыка и ТВ.
"""

from __future__ import annotations

import os
import re
import sys
import threading
import time
import urllib.parse

import core
import study
from core import Ctx, skill

_Q: dict = {"items": [], "i": -1, "at": 0.0, "query": ""}
_TTL = 2 * 3600
_ORD = {"перв": 0, "втор": 1, "трет": 2, "четв": 3, "пят": 4, "шест": 5, "седьм": 6, "восьм": 7}


def _apps():
    return sys.modules.get("jarvis_plugin_apps")


def _yt():
    return sys.modules.get("jarvis_plugin_youtube_plus")


def _alive() -> bool:
    return bool(_Q["items"]) and time.time() - _Q["at"] < _TTL


def _open(i: int) -> str:
    it = _Q["items"][i]
    _Q["i"] = i
    _Q["at"] = time.time()
    os.startfile(f"https://www.youtube.com/watch?v={it['id']}")      # type: ignore[attr-defined]
    return it["title"]


@skill("video.play", title={"ru": "Найти и включить видео (потом переключаться: следующее, второе)"},
       patterns={"ru": [r"^(?:джарвис )?(?:включи|поставь|запусти|найди и включи|покажи|давай посмотрим|хочу посмотреть)(?: мне)? (?:видео|ролик|лекцию|обзор|урок на ютубе)(?: про| о| об| по)? (?!номер \d+$)(?P<q>.+)$"]},
       examples={"ru": ["Включи видео про квантовые компьютеры"]}, priority=3)
def play(ctx: Ctx) -> str:
    q = ctx.group("q")
    apps = _apps()
    items = apps.youtube_list(q, 8) if apps else []
    if not items:
        os.startfile("https://www.youtube.com/results?search_query=" + urllib.parse.quote(q))
        return f"Не смог выбрать ролик сам, открыл поиск YouTube по запросу «{q}»."
    _Q.update(items=items, i=-1, at=time.time(), query=q)
    core.set_results("youtube", items)
    title = _open(0)
    return f"Включаю: {title}. Скажите «следующее видео» или «какие видео нашёл», если нужно другое."


@skill("video.next", title={"ru": "Переключить на следующее/предыдущее найденное видео"},
       patterns={"ru": [r"^(?:джарвис )?(?:переключи на |давай )?(?P<d>следующ\w+|предыдущ\w+|прошл\w+|друго\w+) (?:видео|ролик)$",
                        r"^(?:джарвис )?(?P<d2>другое|не это) видео$"]},
       examples={"ru": ["Переключи на другое видео"]}, priority=5)
def step(ctx: Ctx):
    if not _alive():
        return None                              # очереди нет — «следующее видео» достанется самому YouTube (yt.control)
    d = ctx.match.groupdict().get("d") or ctx.match.groupdict().get("d2") or ""
    back = d.startswith(("предыд", "прошл"))
    i = _Q["i"] + (-1 if back else 1)
    if not 0 <= i < len(_Q["items"]):
        return "Дальше ничего нет: это был последний найденный ролик." if not back else "Это самый первый найденный ролик."
    return f"Включаю: {_open(i)}."


@skill("video.number", title={"ru": "Включить найденное видео по номеру"},
       patterns={"ru": [r"^(?:джарвис )?(?:включи|переключи на|переключись на) (?P<o>перв|втор|трет|четвёрт|четверт|пят|шест|седьм|восьм)\w* (?:видео|ролик)$",
                        r"^(?:джарвис )?(?:включи|переключи на|переключись на) (?:видео|ролик) (?:номер )?(?P<n>\d)$"]},
       examples={"ru": ["Переключи на третье видео"]}, priority=2)
def number(ctx: Ctx):
    if not _alive():
        return None
    g = ctx.match.groupdict()
    i = int(g["n"]) - 1 if g.get("n") else next((v for k, v in _ORD.items() if (g.get("o") or "").startswith(k[:4])), -1)
    if not 0 <= i < len(_Q["items"]):
        return f"Найдено только {len(_Q['items'])} видео."
    return f"Включаю: {_open(i)}."


@skill("video.list", title={"ru": "Какие видео нашёл"},
       patterns={"ru": [r"^(?:джарвис )?(?:какие видео (?:ты )?нашёл|какие видео нашел|что в списке видео|прочитай список видео|список видео)$"]},
       examples={"ru": ["Какие видео нашёл"]}, priority=3)
def listing(ctx: Ctx) -> str:
    if not _alive():
        return "Список видео пуст. Скажите «включи видео про …»."
    names = [f"{n}. {it['title'][:70]}" for n, it in enumerate(_Q["items"][:5], 1)]
    return f"По запросу «{_Q['query']}»: " + "; ".join(names) + ". Скажите «включи третье видео»."


def _in_video(ctx: Ctx):
    y = _yt()
    return y._in_video(ctx) if y else None


def _keys(seq: str, times: int = 1) -> None:
    y = _yt()
    if y:
        y._keys(seq, times)


@skill("video.pause", title={"ru": "Видео: пауза и продолжить"},
       patterns={"ru": [r"^(?:джарвис )?(?:поставь (?:это )?видео на паузу|пауза видео|останови видео|видео на паузу|приостанови видео)$",
                        r"^(?:джарвис )?(?:продолжи|продолжай|возобнови|запусти дальше|включи дальше) видео$"]},
       examples={"ru": ["Поставь видео на паузу"]}, priority=2)
def pause(ctx: Ctx):
    if not _in_video(ctx):
        return None
    _keys("k")
    return ""


@skill("video.speed", title={"ru": "Видео: быстрее, медленнее, обычная скорость"},
       patterns={"ru": [r"^(?:джарвис )?(?P<a>ускорь|замедли|быстрее|медленнее|обычная скорость|нормальная скорость|скорость один)(?: видео)?$"]},
       examples={"ru": ["Ускорь видео"]}, priority=4)
def speed(ctx: Ctx):
    a = ctx.group("a")
    if a in ("быстрее", "медленнее") and "видео" not in ctx.norm and not _alive():
        return None                              # голое «быстрее» без видео никому не мешаем
    if not _in_video(ctx):
        y = _yt()
        return y._no_video(ctx) if y and "видео" in ctx.norm else None
    if a.startswith(("ускор", "быстр")):
        _keys("shift+.")
    elif a.startswith(("замедл", "медленн")):
        _keys("shift+,")
    else:
        _keys("shift+,", 8)
        _keys("shift+.", 3)
    return ""


@skill("video.sound", title={"ru": "Видео: громче, тише, без звука"},
       patterns={"ru": [r"^(?:джарвис )?(?P<a>громче|тише|выключи звук|включи звук|без звука) (?:у )?видео$"]},
       examples={"ru": ["Тише видео"]}, priority=3)
def sound(ctx: Ctx):
    if not _in_video(ctx):
        return None
    a = ctx.group("a")
    _keys("m") if "звук" in a else _keys("up" if a == "громче" else "down", 3)
    return ""


@skill("video.focus", title={"ru": "Переключиться на окно с видео"},
       patterns={"ru": [r"^(?:джарвис )?(?:переключись на|вернись к|покажи|открой окно с|верни) (?:окно с )?видео$"]},
       examples={"ru": ["Вернись к видео"]}, priority=3)
def focus(ctx: Ctx) -> str:
    y = _yt()
    hwnd = y.yt_window() if y else 0
    if hwnd and y.wp().focus(hwnd):
        return ""
    return "Не вижу открытого видео."


@skill("video.explain", title={"ru": "Посмотреть видео и рассказать, о чём оно"},
       patterns={"ru": [r"^(?:джарвис )?(?:расскажи|скажи),? (?:что|о чём|про что) (?:в|это|в этом) (?:этом )?видео$",
                        r"^(?:джарвис )?(?:посмотри|прочитай) (?:это )?видео и (?:расскажи|перескажи|скажи)(?: кратко)?$",
                        r"^(?:джарвис )?(?:перескажи|кратко перескажи) (?:это )?видео$"]},
       examples={"ru": ["Перескажи это видео"]}, priority=3)
def explain(ctx: Ctx) -> str:
    y = _yt()
    url = y.current_url() if y else ""
    if not study.video_id(url):
        return "Не вижу открытого видео YouTube."

    def job():
        try:
            title, text = study.video_transcript(url)
            raw = study.ask_brain("Перескажи видео по субтитрам по-русски: 3–4 коротких предложения, без списков и разметки.",
                                  text[:12000], 350)
            said = re.sub(r"[*#`_]+", "", raw or "").strip()
            if not said:
                said = study.extractive(text)["summary"]
            core.speak(f"Видео «{title[:50]}»: {said}", "ru")
        except Exception as e:  # noqa: BLE001
            core.speak(str(e) or "Не получилось прочитать видео.", "ru")
    threading.Thread(target=job, daemon=True, name="video-explain").start()
    return "Смотрю видео по субтитрам, секунду."


@skill("video.lesson", title={"ru": "Включить видео урока"},
       patterns={"ru": [r"^(?:джарвис )?(?:включи|открой|продолжи|покажи) видео (?:из )?урока(?: (?P<n>.+))?$"]},
       examples={"ru": ["Включи видео урока"]}, priority=2)
def lesson_video(ctx: Ctx) -> str:
    n = ctx.group("n")
    l = study.find(n) if n else study.active()
    if not l:
        return "Сначала выберите урок."
    vids = (study.get(l["folder"]) or {}).get("videos", [])
    if not vids:
        return f"В уроке «{l['title']}» ещё нет видео. Откройте ролик и скажите «выучи это видео»."
    os.startfile(vids[-1]["url"])      # type: ignore[attr-defined]
    return f"Включаю видео урока: {vids[-1]['title'][:70]}."


core._LONG_OK.update({"video.play", "video.next", "video.number", "video.explain", "video.lesson", "video.pause"})
