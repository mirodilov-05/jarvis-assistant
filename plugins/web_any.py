"""Любой сайт по имени: «открой сайт кинопоиск», «открой hh.uz», «зайди на сайт ТУИТ», «открой госуслуги узбекистана».

Порядок (вместо «не нашёл»):
  1. адрес (hh.uz, my.gov.uz, https://…) — открывается сразу;
  2. известные сайты (plugins/apps.SITES) и выученные — data/sites_learned.json;
  3. установленная программа с таким именем — это не сайт: фраза уходит прежним навыкам (сайтом не перехватывается);
  4. официальный сайт: ИИ называет адрес по памяти (сайт проверяется — отвечает ли), иначе поиск в интернете (Groq);
     сайт открывается и запоминается — в следующий раз сразу;
  5. ничего не нашлось или нет сети — открывается поиск по этому названию в браузере. Честно говорится, что открыто.
«Забудь сайт <имя>» — убрать выученный адрес.
"""
import html
import re
import sys
import urllib.parse

import core
from core import Ctx, skill

LEARNED = core.DATA / "sites_learned.json"
FIND_LIMIT = 10
DOMAIN = re.compile(r"^(?:https?://)?(?:www\.)?([a-z0-9][a-z0-9-]*(?:\.[a-z0-9-]+)*\.[a-z]{2,})(/\S*)?$", re.I)
SKIP_DOMAINS = ("duckduckgo.", "google.com/search", "yandex.ru/search", "bing.com", "wikipedia.org", "example.")


def _learned() -> dict:
    d = core.load_json(LEARNED, {})
    return d if isinstance(d, dict) else {}


def _key(name: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"[«»\"'.,!?]", "", (name or "").lower().replace("ё", "е"))).strip()


def known(name: str) -> str:
    k = _key(name)
    apps = sys.modules.get("jarvis_plugin_apps")
    sites = getattr(apps, "SITES", {}) if apps else {}
    return _learned().get(k) or sites.get(k) or ""


def is_program(name: str) -> bool:
    """Установленная программа с таким именем — тогда это не сайт."""
    apps = sys.modules.get("jarvis_plugin_apps")
    try:
        return bool(apps and apps.recognizes(core.normalize(f"открой {name}", "ru")))
    except Exception:  # noqa: BLE001
        return False


URL_IN = re.compile(r"https?://[a-z0-9.-]+\.[a-z]{2,}(?:/[^\s)\]>\"']*)?", re.I)


def _url_from(text: str) -> str:
    m = URL_IN.search(text or "")
    if not m:
        return ""
    p = urllib.parse.urlparse(m.group(0).rstrip(".,;"))
    if any(s in p.netloc for s in SKIP_DOMAINS):
        return ""
    return f"{p.scheme}://{p.netloc}"


def reachable(url: str, http=None) -> bool:
    """Сайт отвечает (любой код, кроме ошибок сервера и «нет такого адреса») — ИИ не выдумал домен."""
    import requests
    try:
        r = (http or requests).head(url, timeout=4, allow_redirects=True, headers={"User-Agent": "Mozilla/5.0 (Jarvis assistant)"})
        return r.status_code < 500
    except Exception:  # noqa: BLE001
        return False


def find_official(name: str, http=None) -> str:
    """Адрес официального сайта: сначала ИИ по памяти (быстро) с проверкой, что сайт отвечает; иначе поиск в интернете
    (Groq browser search). Ответы ИИ и страницы — чужие данные: берётся только адрес. '' — не нашлось / нет сети."""
    ask = (f"Официальный сайт: «{name}». Ответь ТОЛЬКО адресом вида https://… без слов. Если не уверен — ответь NONE.")
    try:
        import cloud
        text, _ = cloud.chat([{"role": "user", "content": ask}], max_tokens=60, temperature=0, timeout=8)
        url = _url_from(text)
        if url and reachable(url, http):
            return url
    except Exception:  # noqa: BLE001
        pass
    lab = sys.modules.get("jarvis_plugin_groq_lab")
    if lab is not None and lab.key():
        try:
            r = lab.chat([{"role": "system", "content": "Найди в интернете официальный сайт и ответь только его адресом (URL)."},
                          {"role": "user", "content": ask}], search=True, max_tokens=300)
            url = _url_from(r.get("text", ""))
            if url:
                return url
        except Exception:  # noqa: BLE001
            pass
    return ""


def remember(name: str, url: str) -> None:
    d = _learned()
    d[_key(name)] = url
    core.save_json(LEARNED, d)


def _open(url: str) -> None:
    import webopen
    if not webopen.open_url(url):
        import webbrowser
        webbrowser.open(url)


def site_for(name: str) -> str:
    """Адрес сайта по названию без открытия: известный / выученный / найденный (не дольше FIND_LIMIT) — '' если нет."""
    url = known(name)
    if url:
        return url
    import concurrent.futures as cf
    pool = cf.ThreadPoolExecutor(max_workers=1)
    fut = pool.submit(find_official, name)
    try:
        url = fut.result(timeout=FIND_LIMIT)
    except cf.TimeoutError:
        url = ""
    pool.shutdown(wait=False)
    if url:
        remember(name, url)
    return url


def open_any(name: str) -> str:
    name = name.strip(" .,!?«»\"")
    m = DOMAIN.match(name.replace(" ", ""))
    if m and "." in name:
        url = name if name.startswith("http") else f"https://{m.group(1)}{m.group(2) or ''}"
        _open(url)
        core.LAST_ACTION.update(skill="web.open_any")
        return f"Открыл {m.group(1)}."
    url = known(name)
    how = ""
    if not url:                                 # не дольше FIND_LIMIT секунд: иначе сразу поиск в браузере
        import concurrent.futures as cf
        pool = cf.ThreadPoolExecutor(max_workers=1)
        fut = pool.submit(find_official, name)
        try:
            url = fut.result(timeout=FIND_LIMIT)
        except cf.TimeoutError:
            url = ""
        pool.shutdown(wait=False)
        if url:
            remember(name, url)
            how = " (нашёл официальный сайт и запомнил)"
    if url:
        _open(url)
        return f"Открыл {urllib.parse.urlparse(url).netloc or url}{how}."
    _open("https://yandex.ru/search/?text=" + urllib.parse.quote(name))
    return f"Точного сайта «{name}» не нашёл — открыл поиск по нему."


@skill("web.open_any", title={"ru": "Открыть любой сайт по названию или адресу (найдёт официальный и запомнит)"},
       patterns={"ru": [r"^(?:джарвис )?(?:открой|покажи) (?:официальный )?сайт (?P<n>.{2,80})$",
                        # адрес после нормализации: «открой hh.uz» → «открой hh uz», «my.gov.uz» → «my gov uz»
                        r"^(?:джарвис )?открой (?P<d>(?:[a-z0-9-]+ ){1,3}(?:uz|ru|com|org|net|io|me|tv|kz|ai|dev|app|edu|gov|info|co))$"]},
       examples={"ru": ["Открой сайт кинопоиск", "Открой hh.uz", "Открой сайт ташкентского университета информационных технологий"]},
       priority=45)
def open_site(ctx: Ctx):
    name = ctx.group("n") or ""
    if ctx.group("d"):                    # адрес: точки из сказанного / набранного, иначе собрать из слов
        m = re.search(r"(?:https?://)?[\w-]+(?:\.[\w-]+)+(?:/\S*)?", ctx.text)
        name = m.group(0) if m else ctx.group("d").replace(" ", ".")
    if not name:
        return None
    if ctx.group("n") and is_program(name) and not known(name):
        return None                       # «открой сайт телеграм» с установленной программой — пусть решают прежние навыки
    return open_any(name)


core._LONG_OK.add("web.open_any")      # «открой сайт ташкентского университета информационных технологий» — длинная фраза

LOCAL = re.compile(r"\b(?:файл|папк|документ|настройк|окн|вкладк|видео|песн|трек|музык|проводник|диск|игр|фото|картин|"
                   r"заметк|задач|дел[ао]?\b|напоминан|календар|почт|чат|диалог|последн|первое|второе|третье|рабоч|экран|"
                   r"буфер|корзин|загрузк|программ|приложени|панел|меню|пуск|камер|микрофон|звук|громкост|блютуз|bluetooth|wi-?fi|вайфай|"
                   r"калькулятор|блокнот|notepad|paint|пейнт|диспетчер|параметр|терминал|командн|cmd|powershell|word|ворд|excel|эксель)",
                   re.I)


core._LONG_OK.add("web.forget_site")


@skill("web.forget_site", title={"ru": "Забыть выученный адрес сайта"},
       patterns={"ru": [r"^(?:джарвис )?забудь сайт (?P<n>.+)$"]}, examples={"ru": ["Забудь сайт кинопоиск"]}, priority=45)
def forget(ctx: Ctx) -> str:
    d = _learned()
    k = _key(ctx.group("n"))
    if d.pop(k, None) is None:
        return f"Сайта «{ctx.group('n')}» среди выученных нет."
    core.save_json(LEARNED, d)
    return f"Забыл адрес сайта «{ctx.group('n')}»."
