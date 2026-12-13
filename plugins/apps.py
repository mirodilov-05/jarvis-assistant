"""Open/close programs and websites, search the web and YouTube."""

import csv
import difflib
import io
import json
import os
import re
import subprocess
import threading
import sys
import urllib.parse
from pathlib import Path

import core
from core import Ctx, skill

NO_WINDOW = 0x08000000

SITES = {
    "ютуб": "https://www.youtube.com", "youtube": "https://www.youtube.com", "yutub": "https://www.youtube.com",
    "гугл": "https://www.google.com", "google": "https://www.google.com", "gugl": "https://www.google.com",
    "яндекс": "https://ya.ru", "yandex": "https://ya.ru",
    "почту": "https://mail.google.com", "почта": "https://mail.google.com", "pochta": "https://mail.google.com",
    "pochtani": "https://mail.google.com", "gmail": "https://mail.google.com", "джимейл": "https://mail.google.com",
    "вконтакте": "https://vk.com", "вк": "https://vk.com", "инстаграм": "https://www.instagram.com",
    "instagram": "https://www.instagram.com", "instagramni": "https://www.instagram.com",
    "гитхаб": "https://github.com", "github": "https://github.com", "чатгпт": "https://chatgpt.com",
    "chatgpt": "https://chatgpt.com", "переводчик": "https://translate.yandex.ru", "tarjimon": "https://translate.yandex.ru",
    # chats / messengers — «открой чаты», "open chats", 「チャットを開いて」
    "чаты": "https://web.telegram.org", "чат": "https://web.telegram.org", "чата": "https://web.telegram.org",
    "chats": "https://web.telegram.org", "chat": "https://web.telegram.org",
    "мессенджер": "https://web.telegram.org", "messenger": "https://web.telegram.org",
    "карты": "https://yandex.ru/maps", "xarita": "https://yandex.ru/maps", "погоду": "https://yandex.ru/pogoda",
    "джарвис": "http://127.0.0.1:50778", "jarvis": "http://127.0.0.1:50778", "openjarvis": "http://127.0.0.1:5173",
    # music & video
    "яндекс музыку": "https://music.yandex.ru", "яндекс музыка": "https://music.yandex.ru", "музыку": "https://music.yandex.ru",
    "yandex music": "https://music.yandex.ru", "yandex musiqa": "https://music.yandex.ru", "musiqa": "https://music.yandex.ru",
    "spotify web": "https://open.spotify.com", "вк музыку": "https://vk.com/audio", "кинопоиск": "https://www.kinopoisk.ru",
    "нетфликс": "https://www.netflix.com", "netflix": "https://www.netflix.com", "твич": "https://www.twitch.tv",
    "twitch": "https://www.twitch.tv", "тикток": "https://www.tiktok.com", "tiktok": "https://www.tiktok.com",
    "ютуб музыку": "https://music.youtube.com", "youtube music": "https://music.youtube.com",
    # social & messengers (web versions)
    "фейсбук": "https://www.facebook.com", "facebook": "https://www.facebook.com", "твиттер": "https://x.com",
    "икс": "https://x.com", "linkedin": "https://www.linkedin.com", "линкедин": "https://www.linkedin.com",
    "телеграм веб": "https://web.telegram.org", "ватсап веб": "https://web.whatsapp.com",
    # work & tools
    "гугл диск": "https://drive.google.com", "google drive": "https://drive.google.com", "документы гугл": "https://docs.google.com",
    "гугл документы": "https://docs.google.com", "таблицы": "https://sheets.google.com", "календарь": "https://calendar.google.com",
    "kalendar": "https://calendar.google.com", "claude": "https://claude.ai", "клод": "https://claude.ai",
    "википедию": "https://ru.wikipedia.org", "википедия": "https://ru.wikipedia.org", "переводчик гугл": "https://translate.google.com",
    "яндекс диск": "https://disk.yandex.ru", "почту яндекс": "https://mail.yandex.ru", "яндекс почту": "https://mail.yandex.ru",
    # shopping & local services (Uzbekistan / CIS)
    "узум": "https://uzum.uz", "uzum": "https://uzum.uz", "олх": "https://www.olx.uz", "olx": "https://www.olx.uz",
    "озон": "https://www.ozon.ru", "ozon": "https://www.ozon.ru", "вайлдберриз": "https://www.wildberries.ru",
    "wildberries": "https://www.wildberries.ru", "алиэкспресс": "https://aliexpress.ru", "hh": "https://hh.uz",
    "хедхантер": "https://hh.uz", "яндекс такси": "https://taxi.yandex.uz", "кун уз": "https://kun.uz", "kun uz": "https://kun.uz",
    "газета уз": "https://www.gazeta.uz", "gazeta": "https://www.gazeta.uz", "новости": "https://kun.uz",
    "yangiliklar": "https://kun.uz",
}

# when the desktop app isn't installed, open its web version instead
WEB_FALLBACK = {
    "telegram": "https://web.telegram.org", "телеграм": "https://web.telegram.org", "телегу": "https://web.telegram.org",
    "whatsapp": "https://web.whatsapp.com", "ватсап": "https://web.whatsapp.com", "вотсап": "https://web.whatsapp.com",
    "vatsap": "https://web.whatsapp.com", "spotify": "https://open.spotify.com", "спотифай": "https://open.spotify.com",
    "discord": "https://discord.com/app", "дискорд": "https://discord.com/app", "instagram": "https://www.instagram.com",
    "zoom": "https://app.zoom.us", "зум": "https://app.zoom.us", "word": "https://www.office.com", "ворд": "https://www.office.com",
    "excel": "https://www.office.com", "эксель": "https://www.office.com", "chatgpt": "https://chatgpt.com",
}

COMMANDS = {
    "блокнот": "notepad.exe", "notepad": "notepad.exe", "bloknot": "notepad.exe",
    "калькулятор": "calc.exe", "kalkulyator": "calc.exe", "calculator": "calc.exe",
    "проводник": "explorer.exe", "провод": "explorer.exe", "papkalar": "explorer.exe", "provodnik": "explorer.exe",
    "file explorer": "explorer.exe", "explorer": "explorer.exe",
    "диспетчер задач": "taskmgr.exe", "vazifalar dispetcheri": "taskmgr.exe", "task manager": "taskmgr.exe",
    "параметры": "ms-settings:", "настройки": "ms-settings:", "sozlamalar": "ms-settings:", "settings": "ms-settings:",
    "пейнт": "mspaint.exe", "paint": "mspaint.exe", "командную строку": "cmd.exe", "терминал": "wt.exe",
    "terminal": "wt.exe", "command prompt": "cmd.exe",
    "загрузки": str(Path.home() / "Downloads"), "yuklamalar": str(Path.home() / "Downloads"),
    "downloads": str(Path.home() / "Downloads"),
    "документы": str(Path.home() / "Documents"), "hujjatlar": str(Path.home() / "Documents"),
    "documents": str(Path.home() / "Documents"),
    "рабочий стол": str(Path.home() / "Desktop"), "ish stoli": str(Path.home() / "Desktop"),
    "desktop": str(Path.home() / "Desktop"),
    "корзину": "shell:RecycleBinFolder", "korzina": "shell:RecycleBinFolder", "savat": "shell:RecycleBinFolder",
    "recycle bin": "shell:RecycleBinFolder",
    "картинки": str(Path.home() / "Pictures"), "rasmlar": str(Path.home() / "Pictures"),
    "pictures": str(Path.home() / "Pictures"),
    "заметки джарвиса": str(Path(__file__).resolve().parents[1] / "data"),
}

# Japanese names of programs and sites -> what open_target knows (katakana comes from Whisper)
JA_APPS = {
    "テレグラム": "telegram", "トグラム": "telegram", "ワッツアップ": "whatsapp", "ワッツアプ": "whatsapp",
    "ディスコード": "discord", "スチーム": "steam", "スティーム": "steam", "スポティファイ": "spotify",
    "ブラウザ": "browser", "ノートパッド": "notepad", "電卓": "calculator",
    "ユーチューブ": "youtube", "ユーチューブミュージック": "youtube music",
    "グーグル": "google", "クローム": "chrome", "インスタグラム": "instagram",
    "チャット": "chat", "チャッツ": "chat", "メッセンジャー": "messenger", "メール": "mail",
    "ワード": "word", "エクセル": "excel", "パワーポイント": "powerpoint", "ミュージック": "music",
    "ギットハブ": "github", "ネットフリックス": "netflix", "ティックトック": "tiktok",
    "エッジ": "edge", "オブズ": "obs", "ズーム": "zoom", "ツイッター": "x",
    "フェイスブック": "facebook", "ダウンロード": "downloads", "ドキュメント": "documents",
    "デスクトップ": "desktop", "ピクチャーズ": "pictures", "ゴミ箱": "recycle bin",
}

ALIASES = {  # spoken name -> start-menu name fragment
    "браузер": "yandex", "brauzer": "yandex", "яндекс браузер": "yandex", "хром": "chrome", "гугл хром": "chrome",
    "xrom": "chrome", "телеграм": "telegram", "телегу": "telegram", "телеграмм": "telegram",
    "дискорд": "discord", "diskord": "discord", "стим": "steam", "ворд": "word", "vord": "word",
    "эксель": "excel", "eksel": "excel", "пауэр поинт": "powerpoint", "спотифай": "spotify",
    "вс код": "visual studio code", "вскод": "visual studio code", "обс": "obs", "зум": "zoom",
    "ватсап": "whatsapp", "вотсап": "whatsapp", "vatsap": "whatsapp", "эдж": "edge",
    "browser": "yandex", "edge": "microsoft edge", "vs code": "visual studio code",
    "vscode": "visual studio code", "code": "visual studio code",
    "cs": "counter-strike 2", "cs2": "counter-strike 2", "cs 2": "counter-strike 2", "кс": "counter-strike 2",
    "кс2": "counter-strike 2", "кс 2": "counter-strike 2", "контра": "counter-strike 2", "контр страйк": "counter-strike 2",
    "контур страйк": "counter-strike 2", "каунтер страйк": "counter-strike 2", "клауд": "claude", "клод": "claude",
    "cloud": "claude", "фейсит": "faceit", "античит": "faceit anti-cheat", "anticheat": "faceit anti-cheat",
    "фейсит античит": "faceit anti-cheat",
}

PROCESS_ALIASES = {
    "telegram": "telegram.exe", "телеграм": "telegram.exe", "браузер": "browser.exe", "brauzer": "browser.exe",
    "яндекс": "browser.exe", "хром": "chrome.exe", "chrome": "chrome.exe", "блокнот": "notepad.exe",
    "bloknot": "notepad.exe", "калькулятор": "calculatorapp.exe", "kalkulyator": "calculatorapp.exe",
    "дискорд": "discord.exe", "discord": "discord.exe", "стим": "steam.exe", "steam": "steam.exe",
    "ворд": "winword.exe", "word": "winword.exe", "эксель": "excel.exe", "excel": "excel.exe",
    "ватсап": "whatsapp.exe", "whatsapp": "whatsapp.exe", "vatsap": "whatsapp.exe", "spotify": "spotify.exe",
    "яндекс браузер": "browser.exe", "клауд": "claude.exe", "клод": "claude.exe", "cloud": "claude.exe",
    "claude": "claude.exe", "фейсит": "faceit.exe", "faceit": "faceit.exe", "cs": "cs2.exe", "кс": "cs2.exe",
    "cs2": "cs2.exe", "counter strike": "cs2.exe", "контр страйк": "cs2.exe", "стим": "steam.exe",
}
# как называть программу в ответе («Закрываю Яндекс Браузер», а не «browser.exe»)
EXE_NAMES = {"browser.exe": "Яндекс Браузер", "chrome.exe": "Google Chrome", "msedge.exe": "Microsoft Edge",
             "telegram.exe": "Telegram", "discord.exe": "Discord", "steam.exe": "Steam", "cs2.exe": "Counter-Strike 2",
             "claude.exe": "Claude", "faceit.exe": "FACEIT", "notepad.exe": "Блокнот", "calculatorapp.exe": "Калькулятор",
             "winword.exe": "Word", "excel.exe": "Excel", "whatsapp.exe": "WhatsApp", "spotify.exe": "Spotify"}

_TRANSLIT = str.maketrans({
    "а": "a", "б": "b", "в": "v", "г": "g", "д": "d", "е": "e", "ж": "zh", "з": "z", "и": "i", "й": "y",
    "к": "k", "л": "l", "м": "m", "н": "n", "о": "o", "п": "p", "р": "r", "с": "s", "т": "t", "у": "u",
    "ф": "f", "х": "h", "ц": "ts", "ч": "ch", "ш": "sh", "щ": "sch", "ъ": "", "ы": "y", "ь": "", "э": "e",
    "ю": "yu", "я": "ya",
})

_index: dict[str, str] = {}


def _registry_apps() -> dict[str, str]:
    """Programs the Windows registry knows about, with no shortcut needed: App Paths (exe names) and the
    uninstall list (DisplayIcon points to the program). Returns {name: path to the exe}."""
    try:
        import winreg
    except ImportError:
        return {}
    found: dict[str, str] = {}

    def read(hive, path, value=None):
        try:
            with winreg.OpenKey(hive, path) as k:
                return winreg.QueryValueEx(k, value)[0] if value else None
        except OSError:
            return None

    def subkeys(hive, path):
        try:
            with winreg.OpenKey(hive, path) as k:
                i = 0
                while True:
                    try:
                        yield winreg.EnumKey(k, i)
                    except OSError:
                        return
                    i += 1
        except OSError:
            return

    for hive in (winreg.HKEY_LOCAL_MACHINE, winreg.HKEY_CURRENT_USER):
        base = r"SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths"
        for sub in subkeys(hive, base):
            exe = sub.lower()
            path = read(hive, f"{base}\\{sub}", "")
            if path and exe.endswith(".exe") and Path(str(path).strip('"')).exists():
                found.setdefault(exe[:-4], str(path).strip('"'))
        uninstall = r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall"
        for sub in subkeys(hive, uninstall):
            name = read(hive, f"{uninstall}\\{sub}", "DisplayName")
            icon = read(hive, f"{uninstall}\\{sub}", "DisplayIcon")
            if not name or not icon:
                continue
            exe = str(icon).split(",")[0].strip('"')
            low = exe.lower()
            if low.endswith(".exe") and Path(exe).exists() and "package cache" not in low and "uninstall" not in low and not re.search(r"(setup|installer|uninstall)", Path(exe).stem.lower()):
                found.setdefault(str(name).lower(), exe)
    return found


def app_index() -> dict[str, str]:
    if _index:
        return _index
    roots = [
        Path(os.environ.get("ProgramData", r"C:\ProgramData")) / r"Microsoft\Windows\Start Menu\Programs",
        Path(os.environ.get("APPDATA", "")) / r"Microsoft\Windows\Start Menu\Programs",
        Path.home() / "Desktop",
        Path(os.environ.get("PUBLIC", r"C:\Users\Public")) / "Desktop",
    ]
    for root in roots:
        if root.exists():
            for p in root.rglob("*"):
                if p.suffix.lower() in {".lnk", ".url", ".appref-ms"} and "uninstall" not in p.stem.lower():
                    _index.setdefault(p.stem.lower(), str(p))
    for key, path in _registry_apps().items():   # programs without a shortcut (App Paths, uninstall list)
        _index.setdefault(key, path)
    try:  # Microsoft Store apps (Telegram, WhatsApp, ...)
        out = subprocess.run(
            ["powershell", "-NoProfile", "-Command",
             "[Console]::OutputEncoding=[Text.Encoding]::UTF8; Get-StartApps | ConvertTo-Json -Compress"],
            capture_output=True, timeout=30, creationflags=NO_WINDOW,
        )
        apps = json.loads(out.stdout.decode("utf-8", errors="replace") or "[]")
        for app in apps if isinstance(apps, list) else [apps]:
            name = (app.get("Name") or "").lower()
            if name and "uninstall" not in name:
                _index.setdefault(name, "shell:AppsFolder\\" + app["AppID"])
    except Exception:  # noqa: BLE001
        pass
    return _index


def recognizes(norm: str) -> bool:
    """«открой телеграм» / «запусти cs, discord» — все названия известны (программа, сайт, папка)? Иначе фразу стоит
    сначала понять (Gemini): «открой чат он нашел ним в телеге» — это не программа «он нашел ним в телеге»."""
    raw = norm
    for head in _OPEN_HEADS:
        raw = head.sub("", raw, count=1)
    if raw == norm:
        return False
    items = [i.strip() for i in re.split(r"\s*,\s*|\s+и\s+", raw) if i.strip()]
    try:
        return bool(items) and all(i in SITES or i in ALIASES or find_app(i) for i in items)
    except Exception:  # noqa: BLE001 — индекс программ недоступен: пусть разбирается обычный путь
        return True


def find_app(name: str):
    idx = app_index()
    name = name.strip().lower()
    for c in filter(None, [name, ALIASES.get(name, ""), name.translate(_TRANSLIT)]):
        if c in idx:  # exact name first ("steam", not "steam support center")
            return c, idx[c]
        tests = (lambda k: k.startswith(c + " "), lambda k: c in k.split(), lambda k: c in k)
        for test in (tests[:2] if len(c) <= 3 else tests):
            hits = sorted((k for k in idx if test(k)), key=len)  # shortest = most likely the main app
            hits = [k for k in hits if not re.search(r"(support|help|readme|manual|справк|документац|website|сайт)", k)] or hits
            if hits:
                return hits[0], idx[hits[0]]
        close = difflib.get_close_matches(c, list(idx), n=1, cutoff=0.75) if len(c) > 3 else []
        if close:
            return close[0], idx[close[0]]
    return None


def _strip_uz_suffix(name: str) -> str:
    return re.sub(r"(ni|ga|dan|da)$", "", name) if len(name) > 4 else name


SHORTCUTS_FILE = core.DATA / "shortcuts.json"  # {"name": "https://... or C:\\path\\app.exe"}


def shortcuts() -> dict[str, str]:
    return core.load_json(SHORTCUTS_FILE, {})


def save_shortcut(name: str, target: str) -> None:
    with core.file_lock:
        data = shortcuts()
        data[name.strip().lower()] = target.strip()
        core.save_json(SHORTCUTS_FILE, data)


def delete_shortcut(name: str) -> None:
    with core.file_lock:
        data = shortcuts()
        data.pop(name.strip().lower(), None)
        core.save_json(SHORTCUTS_FILE, data)


def clipboard_text() -> str:
    out = subprocess.run(["powershell", "-NoProfile", "-Command",
                          "[Console]::OutputEncoding=[Text.Encoding]::UTF8; Get-Clipboard -Raw"],
                         capture_output=True, timeout=10, creationflags=NO_WINDOW)
    return out.stdout.decode("utf-8", errors="replace").strip()


_URL_RE = re.compile(r"(https?://\S+|www\.\S+|[\w-]+\.(?:com|ru|uz|org|net|io|ai|tv|me)(?:/\S*)?)")


def _front(*names: str) -> None:
    """The opened program in front of the other windows (Windows often leaves an already running one behind)."""
    wp = sys.modules.get("jarvis_plugin_windows_plus")
    if not wp:
        return
    words = []
    for n in names:
        n = str(n or "")
        words += [Path(n).stem] if ("\\" in n or "/" in n) else n.split()
    def go():
        if wp.bring_to_front(words, wait=15.0) or not hasattr(wp, "find_by_words") or wp.find_by_words(words):
            return                                   # окно есть (впереди или Windows не дала вывести вперёд) — цель достигнута
        # Post-condition не выполнен: «Открываю…» было сказано, а окна программы нет — честно сообщить и записать косяк
        label = " ".join(str(n) for n in names if n)[:60] or "программа"
        try:
            from cognition import action_verifier as av
            from cognition.schemas import DiagnosticFailure
            av.get_journal().add(DiagnosticFailure(action=f"открыть {label}", module="apps.open", step_id="verify_window",
                                                   root_cause_code="window_not_ready",
                                                   human_reason=f"запуск отправлен, но окна «{label}» нет и через 15 секунд",
                                                   fix_hint="Программа могла открыться в трее, упасть при старте или требовать прав администратора"))
        except Exception:  # noqa: BLE001
            core.log.exception("defect journal")
        core.speak(f"Не вижу окна «{label}»: возможно, программа открылась в трее или не запустилась.", "ru")
    threading.Thread(target=go, daemon=True, name="front").start()


def open_target(ctx: Ctx, target: str) -> str:
    target = JA_APPS.get(target.strip(), target).strip()      # katakana name from Whisper -> what we know
    candidates = [target, _strip_uz_suffix(target)] if ctx.lang == "uz" else [target]
    custom = shortcuts()
    for t in candidates:
        if t in custom:
            os.startfile(custom[t])
            return ctx.t(f"Открываю {t}.", f"{t} ochilmoqda.", f"Opening {t}.", f"{t}を開きます。")
        close = difflib.get_close_matches(t, list(custom), n=1, cutoff=0.8)
        if close:
            os.startfile(custom[close[0]])
            return ctx.t(f"Открываю {close[0]}.", f"{close[0]} ochilmoqda.", f"Opening {close[0]}.", f"{close[0]}を開きます。")
    for t in candidates:
        if t in SITES:
            os.startfile(SITES[t])
            return ctx.t(f"Открываю {t}.", f"{t} ochilmoqda.", f"Opening {t}.", f"{t}を開きます。")
        if t in COMMANDS:
            os.startfile(COMMANDS[t])
            return ctx.t(f"Открываю {t}.", f"{t} ochilmoqda.", f"Opening {t}.", f"{t}を開きます。")
        if re.match(r"^[\w.-]+\.(ru|com|org|net|io|uz|ai|tv)$", t):
            os.startfile("https://" + t)
            return ctx.t(f"Открываю сайт {t}.", f"{t} sayti ochilmoqda.", f"Opening the site {t}.", f"サイト{t}を開きます。")
    finder = sys.modules.get("jarvis_plugin_appfinder")
    for t in candidates:   # learned Russian names and sound-alike first: exact and quick
        hit = finder.find(t, use_brain=False) if finder else None
        if hit:
            os.startfile(hit[1])
            _front(hit[0], hit[1], t)
            return ctx.t(f"Запускаю {hit[0]}.", f"{hit[0]} ishga tushirilmoqda.", f"Starting {hit[0]}.", f"{hit[0]}を起動します。")
    for t in candidates:
        found = find_app(t)
        if found:
            os.startfile(found[1])
            _front(found[0], found[1], t)
            return ctx.t(f"Запускаю {found[0]}.", f"{found[0]} ishga tushirilmoqda.", f"Starting {found[0]}.", f"{found[0]}を起動します。")
    games = sys.modules.get("jarvis_plugin_games")
    for t in candidates:
        game = games.find_game(t) if games else None
        if game:
            os.startfile(game["launch"])
            return ctx.t(f"Запускаю игру {game['name']}.", f"{game['name']} o'yini ishga tushirilmoqda.",
                         f"Starting the game {game['name']}.", f"ゲーム{game['name']}を起動します。")
    finder = sys.modules.get("jarvis_plugin_appfinder")
    for t in candidates:
        hit = finder.find(t) if finder else None
        if hit:
            os.startfile(hit[1])
            _front(hit[0], hit[1], t)
            return ctx.t(f"Запускаю {hit[0]}.", f"{hit[0]} ishga tushirilmoqda.", f"Starting {hit[0]}.", f"{hit[0]}を起動します。")
    for t in candidates:
        if t in WEB_FALLBACK:
            os.startfile(WEB_FALLBACK[t])
            return ctx.t(f"Приложение не установлено, открываю {t} в браузере.", f"{t} brauzerda ochilmoqda.",
                         f"The app is not installed, opening {t} in the browser.", f"アプリは未インストールなので、{t}をブラウザで開きます。")
    near = near_known(target)
    if near:                 # «github town» / «github desktop» (не установлен) → сайт GitHub, а не «не нашёл»
        name, url = near
        os.startfile(url)
        return ctx.t(f"Программы «{target}» нет, открываю {name}.", f"{name} ochilmoqda.",
                     f"No app \"{target}\", opening {name}.", f"{name}を開きます。")
    web = sys.modules.get("jarvis_plugin_web_any")
    url = web.site_for(target) if web is not None and not web.LOCAL.search(target) else ""
    if url:                  # программы нет, но есть её сайт (официальный, найденный и запомненный) — вместо «не нашёл»
        web._open(url)
        return f"Программы «{target}» на компьютере нет — открыл её сайт {url.split('//')[-1]}."
    return ctx.t(f"Не нашёл программу «{target}». Скажите название, как в меню Пуск.",
                 f"«{target}» dasturini topmadim. Pusk menyusidagi nomini ayting.",
                 f"I couldn't find the app \"{target}\". Say its name as it appears in the Start menu.",
                 f"「{target}」というアプリが見つかりません。スタートメニューの名前を言ってください。")


NOISE_WORDS = {"desktop", "десктоп", "app", "апп", "приложение", "программу", "программа", "town", "таун", "сайт", "ну", "мне"}


def near_known(target: str):
    """Название, которое распознавание или ИИ чуть исказили, → известный сайт или веб-версия: (имя, адрес) или None.
    Сначала отдельные слова («github town» → github), потом похожее написание («гитхап» → github)."""
    known = {**WEB_FALLBACK, **SITES}
    words = [w for w in re.findall(r"[\w.+-]+", target.lower()) if w not in NOISE_WORDS]
    for w in words:
        if w in known:
            return w, known[w]
    for w in [" ".join(words)] + words:
        if len(w) < 4:
            continue
        close = difflib.get_close_matches(w, list(known), n=1, cutoff=0.8)
        if close:
            return close[0], known[close[0]]
    return None


@skill(
    "apps.open_link",
    title={"ru": "Открыть ссылку из буфера обмена", "uz": "Buferdagi havolani ochish"},
    patterns={"ru": [r"(открой|перейди по) (ссылк\w*|линк\w*)(?: из буфера)?$", r"открой (то )?что (я )?скопировал"],
              "uz": [r"(havola|ssilka|link)\w* (och|ochib ber)\w*$", r"nusxalagan\w* (narsani )?och"]},
    examples={"ru": ["Открой ссылку"], "uz": ["Havolani och"]},
    priority=50,
)
def open_link(ctx: Ctx) -> str:
    text = clipboard_text()
    m = _URL_RE.search(text)
    if not m:
        return ctx.t("В буфере обмена нет ссылки. Скопируйте ссылку и повторите.",
                     "Buferda havola yo'q. Havolani nusxalab, qayta ayting.")
    url = m.group(1)
    if not url.startswith("http"):
        url = "https://" + url
    os.startfile(url)
    return ctx.t("Открываю ссылку.", "Havola ochilmoqda.")


@skill(
    "apps.save_link",
    title={"ru": "Сохранить ссылку из буфера под именем", "uz": "Buferdagi havolani nom bilan saqlash"},
    patterns={"ru": [r"(?:сохрани|запомни) (?:ссылку|линк|сайт)(?: из буфера)? (?:как|под именем|под названием) (.+)$"],
              "uz": [r"havola\w* (.+?) (?:deb|nomi bilan) saqla\w*$"]},
    examples={"ru": ["Сохрани ссылку как работа"], "uz": ["Havolani ish deb saqla"]},
    priority=49,
)
def save_link(ctx: Ctx) -> str:
    text = clipboard_text()
    m = _URL_RE.search(text)
    if not m:
        return ctx.t("В буфере обмена нет ссылки.", "Buferda havola yo'q.")
    url = m.group(1) if m.group(1).startswith("http") else "https://" + m.group(1)
    name = ctx.group(1)
    save_shortcut(name, url)
    return ctx.t(f"Сохранил. Теперь скажите «открой {name}».", f"Saqlandi. Endi «{name}ni och» deng.")


_OPEN_HEADS = [  # what the phrase starts with before the program name (ru / en / ja)
    re.compile(r"^(?:эй,?\s*)?(?:джарвис|jarvis)[,、!！\s]*(?:мне )?", re.I),
    re.compile(r"^(?:открой|запусти|открыть|запустить)(?:[-\s]ка)?(?: мне)?[\s,]+", re.I),
    re.compile(r"^(?:open|launch|run|start)(?: up)?(?: me)?\s+(?:the |a |an |my )?", re.I),
    re.compile(r"^(?:go to|visit)\s+", re.I),
    re.compile(r"^開(?:い|け)て\s*|^起動して\s*|^ジャービス[、,!！\s]+"),
]
_JA_TAIL = re.compile(r"(?:を|は)?(?:開(?:い|け)て|起動して)(?:ください|くれ|ね|よ)?$")


@skill(
    "apps.open",
    title={"ru": "Открыть программу, папку или сайт", "uz": "Dastur, papka yoki saytni ochish",
           "en": "Open a program, folder or site", "ja": "アプリ・フォルダ・サイトを開く"},
    patterns={
        "ru": [r"^(?:джарвис )?(?:открой|запусти|открыть|запустить)(?: мне)? (?:программу |приложение |сайт |папку )?(.+)$"],
        "uz": [r"^(?:jarvis )?(.+?) (?:och|ochib ber|ochgin|ochib qoy|ishga tushir)\w*$",
               r"^(?:jarvis )?(?:och|ishga tushir)\w* (.+)$"],
        "en": [r"^(?:jarvis )?(?:open|launch|run|start)(?: up)?(?: me)? (?:the |a |an |my )?"
               r"(?:program |app |application |website |site |folder )?(.+)$",
               r"^(?:jarvis )?(?:go to|visit) (.+)$"],
        "ja": [r"^(?:ジャービス[、,!！\s]*)?(.+?)(?:を|は)?(?:開(?:い|け)て|起動して)(?:ください|くれ|ね|よ)?$"],
    },
    examples={"ru": ["Открой телеграм", "Открой загрузки", "Открой ютуб"], "uz": ["Telegramni och", "Brauzerni och"],
              "en": ["Open telegram", "Open steam", "Open youtube"],
              "ja": ["テレグラムを開いて", "ユーチューブを開いて"]},
    priority=60,
)
def open_app(ctx: Ctx) -> str:
    # «открой CS, Discord и Telegram» / "open telegram and whatsapp" / 「テレグラムとワッツアップを開いて」: every one
    raw = ctx.text.strip()
    for head in _OPEN_HEADS:
        raw = head.sub("", raw, count=1)
    raw = _JA_TAIL.sub("", raw).strip(" .!?、。,;:")
    parts = [re.sub(r"[をは]$", "", p.strip(" .!?、。,;:")) for p in
             re.split(r"\s*[,;、，]\s*|\s+и\s+|\s+and\s+|\s+va\s+|\s*と\s*", raw) if p.strip(" .!?、。,;:")]
    parts = [_STUTTER.sub("", p) for p in parts]
    if 1 < len(parts) <= 6:
        return " ".join(open_target(ctx, core.normalize(p, ctx.lang)) for p in parts)
    if len(parts) == 1 and ctx.lang == "ru":
        return open_target(ctx, core.normalize(parts[0], ctx.lang))
    return open_target(ctx, ctx.group(1))


_STUTTER = re.compile(r"^(\w)\s+(?=\1\w{2,})", re.I)          # «T Telegram» — распознавание повторило первую букву


@skill(
    "apps.open_turn_on",
    title={"ru": "«Включи телеграм» — открыть программу, если такая есть"},
    patterns={"ru": [r"^(?:джарвис )?(?:включи|включить) (.+)$"],
              "en": [r"^(?:jarvis )?(?:turn on|boot up|fire up) (.+)$"],
              "ja": [r"^(.+?)(?:を|は)?(?:つけて|起動させて)(?:ください|くれ)?$"]},
    examples={"ru": ["Включи телеграм", "Включи блокнот"],
              "en": ["Turn on telegram"], "ja": ["テレビをつけて"]},
    priority=59,                 # before «включи <исполнитель>» (music), only if the name is a known program
)
def open_turn_on(ctx: Ctx):
    name = JA_APPS.get(ctx.group(1).strip(), ctx.group(1)).strip()
    finder = sys.modules.get("jarvis_plugin_appfinder")
    if not (finder and finder.find(name, use_brain=False)):
        return None              # «включи Imagine Dragons» is music, not a program
    return open_target(ctx, name)


def _processes() -> list[str]:
    if os.name != "nt":        # tasklist is a Windows tool; elsewhere there is simply nothing running
        return []
    out = subprocess.run(["tasklist", "/fo", "csv", "/nh"], capture_output=True, creationflags=NO_WINDOW)
    text = out.stdout.decode("cp866", errors="replace")
    return sorted({row[0].lower() for row in csv.reader(io.StringIO(text)) if row})


@skill(
    "apps.close",
    title={"ru": "Закрыть программу", "uz": "Dasturni yopish", "en": "Close a program", "ja": "アプリを閉じる"},
    patterns={
        "ru": [r"^(?:джарвис )?(?:закрой|выключи|заверши) (?:программу |приложение )?(.+)$"],
        "uz": [r"^(?:jarvis )?(.+?) (?:yop|yopib qoy|yopgin)\w*$"],
        "en": [r"^(?:jarvis )?(?:close|quit|exit|shut down|kill) (?:the |a |an )?(?:program |app |application )?(.+)$"],
        "ja": [r"^(?:ジャービス[、,!！\s]*)?(.+?)(?:を|は)?(?:閉じて|終了して|止めて)(?:ください|くれ)?$"],
    },
    examples={"ru": ["Закрой блокнот"], "uz": ["Telegramni yop"],
              "en": ["Close notepad", "Close telegram"], "ja": ["テレグラムを閉じて"]},
    priority=65,
)
def close_app(ctx: Ctx):
    # «Закрой Discord, Cloud, Anticheat, Faceit»: каждую (раньше закрывалась только первая)
    raw = re.sub(r"^(?:эй,?\s*)?(?:джарвис|jarvis)[,!\s]*", "", ctx.text.strip(), flags=re.I)
    raw = re.sub(r"^(?:закрой|выключи|заверши)(?: программу| приложение)?[\s,]+", "", raw, flags=re.I).strip(" .!?,;:")
    parts = [p.strip(" .!?,;:") for p in re.split(r"\s*[,;]\s*|\s+и\s+", raw) if p.strip(" .!?,;:")]
    if ctx.lang == "ru" and 1 < len(parts) <= 6:
        procs = _processes()
        replies = []
        for p in parts:
            name = core.normalize(p, ctx.lang)
            exe = _running_exe(name, procs)
            if exe:
                subprocess.run(["taskkill", "/IM", exe], capture_output=True, creationflags=NO_WINDOW)
                replies.append(EXE_NAMES.get(exe, p))
            else:
                replies.append(f"«{p}» не запущен")
        closed = [r for r in replies if not r.startswith("«")]
        missed = [r for r in replies if r.startswith("«")]
        out = ("Закрываю: " + ", ".join(closed) + ".") if closed else ""
        return (out + (" " if out else "") + "; ".join(missed).capitalize() + "." if missed else out).strip()
    return _close_one(ctx)


def _running_exe(name: str, procs: list[str]) -> str | None:
    exe = PROCESS_ALIASES.get(name)
    if exe and exe in procs:
        return exe
    key = name.translate(_TRANSLIT).replace(" ", "")
    exe = next((p for p in procs if p.startswith(key)), None) if len(key) > 2 else None
    if not exe:
        finder = sys.modules.get("jarvis_plugin_appfinder")
        exe = finder.find_running(name) if finder else None
    return exe


def _close_one(ctx: Ctx):
    name = JA_APPS.get(ctx.group(1).strip(), ctx.group(1)).strip()
    if ctx.lang == "uz":
        name = _strip_uz_suffix(name)
    procs = _processes()
    exe = PROCESS_ALIASES.get(name)
    if not exe or exe not in procs:
        key = name.translate(_TRANSLIT).replace(" ", "")
        exe = next((p for p in procs if p.startswith(key)), None)
    if not exe:
        finder = sys.modules.get("jarvis_plugin_appfinder")
        exe = finder.find_running(name) if finder else None
    if not exe:
        if ctx.lang == "ru" and core.feature("smart_understanding") and not name.startswith(("программ", "приложен")):
            return None
        return ctx.t(f"Не нашёл запущенную программу «{name}».", f"«{name}» ishlab turgan dastur topilmadi.",
                     f"I couldn't find a running program called \"{name}\".",
                     f"「{name}」という実行中のプログラムが見つかりません。")
    subprocess.run(["taskkill", "/IM", exe], capture_output=True, creationflags=NO_WINDOW)
    nice = EXE_NAMES.get(exe, exe)
    return ctx.t(f"Закрываю {nice}.", f"{nice} yopilmoqda.", f"Closing {nice}.", f"{nice}を閉じます。")


@skill(
    "apps.youtube",
    title={"ru": "Найти видео на YouTube", "uz": "YouTube'dan video qidirish",
           "en": "Find a video on YouTube", "ja": "YouTubeで動画を探す"},
    patterns={
        "ru": [r"(?:найди|включи|поставь|покажи) (?:на|в) ютубе? (.+)$", r"(?:найди|включи) (?:видео|клип) (.+?)(?: на ютубе)?$"],
        "uz": [r"(?:youtubedan|yutubdan|youtubeda|yutubda) (.+?) (?:qidir|top|qoy|och)\w*$", r"(.+?) (?:ni )?(?:youtubedan|yutubdan) (?:qidir|top|qoy)\w*$"],
        "en": [r"(?:find|search|play)(?: for)? (.+) (?:on )?youtube$", r"^(?:find|play) (?:a )?(?:video|clip) (?:of |about )?(.+?)(?: on youtube)?$"],
        "ja": [r"(?:ユーチューブ|ユーチューブ)で(.+?)を?(?:探|検索|さが)して(?:ください|くれ)?$"],
    },
    examples={"ru": ["Найди на ютубе рецепт плова"], "uz": ["YouTube'dan palov retseptini qidir"],
              "en": ["Find plov recipe on youtube"], "ja": ["ユーチューブでプロの料理を探して"]},
    priority=38,
)
def youtube(ctx: Ctx) -> str:
    q = ctx.group(1)
    items = youtube_list(q)
    core.set_results("youtube", items)
    os.startfile("https://www.youtube.com/results?search_query=" + urllib.parse.quote(q))
    if items:
        return ctx.t(f"Ищу на YouTube: {q}. Первое: {items[0]['title']}. Скажите «запусти второе видео», если нужно другое.",
                     f"YouTube'dan qidiryapman: {q}.",
                     f"Searching YouTube for {q}. First: {items[0]['title']}. Say \"play the second video\" for another one.",
                     f"YouTubeで「{q}」を探しています。最初は{items[0]['title']}です。別のものは「二番目の動画」と言ってください。")
    return ctx.t(f"Ищу на YouTube: {q}.", f"YouTube'dan qidiryapman: {q}.",
                 f"Searching YouTube for {q}.", f"YouTubeで「{q}」を探しています。")


_YT_UA = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) "
                        "Chrome/124.0 Safari/537.36", "Accept-Language": "ru-RU,ru;q=0.9"}


def youtube_list(query: str, n: int = 5) -> list[dict]:
    """The first video results of a YouTube search, best first: [{id, title}]. Empty if YouTube does not answer."""
    import requests
    try:
        r = requests.get("https://www.youtube.com/results", params={"search_query": query, "hl": "ru"},
                         headers=_YT_UA, timeout=8)
    except Exception:  # noqa: BLE001
        return []
    out, seen = [], set()
    for vid, raw in re.findall(r'"videoRenderer":\{"videoId":"([\w-]{11})".*?"title":\{"runs":\[\{"text":"(.*?)"', r.text):
        if vid in seen:
            continue
        seen.add(vid)
        try:
            title = json.loads('"' + raw + '"')
        except ValueError:
            title = raw
        out.append({"id": vid, "title": title})
        if len(out) >= n:
            break
    return out


ORDINALS = {"первое": 0, "первый": 0, "второе": 1, "второй": 1, "третье": 2, "третий": 2,
            "четвертое": 3, "четвёртое": 3, "четвертый": 3, "четвёртый": 3,
            "пятое": 4, "пятый": 4, "последнее": -1, "последний": -1}


def _tv_video(video_id: str) -> str:
    """Play a YouTube video on the TV, through prime (the TV driver is there)."""
    import json as _json
    import urllib.request as _ur
    body = _json.dumps({"text": f"открой видео {video_id} на телевизоре"}).encode("utf-8")
    req = _ur.Request("http://127.0.0.1:8765/api/command", body, {"Content-Type": "application/json"})
    try:
        with _ur.urlopen(req, timeout=40) as r:
            return str(_json.loads(r.read()).get("reply", "")).strip() or "Готово."
    except Exception:  # noqa: BLE001
        return "Система управления телевизором не запущена."


@skill(
    "apps.result_open",
    title={"ru": "Открыть N-й результат поиска (первое видео, второе видео…)"},
    patterns={"ru": [
        r"^(?:джарвис )?(?:запусти|открой|включи|поставь|покажи|давай)(?: мне)?"
        r"(?: (?P<ord>первое|первый|второе|второй|третье|третий|четвертое|четвёртое|четвертый|четвёртый|пятое|пятый|последнее|последний))?"
        r"(?: (?P<noun>видео|ролик|клип|результат))?(?: номер (?P<n>\d+))?(?: (?:в|на) (?:ютуб\w*|youtube))?$"]},
    examples={"ru": ["Запусти первое видео", "Открой второй результат"]},
    priority=5,
)
def result_open(ctx: Ctx) -> str | None:
    g = ctx.match.groupdict()
    ord_, noun, num = g.get("ord"), g.get("noun"), g.get("n")
    if not (ord_ or noun or num):
        return None
    kind = core.RESULTS.get("kind", "")
    items = core.get_results(kind) if kind in ("youtube", "youtube_tv") else []
    on_tv = kind == "youtube_tv"
    if not items:
        if ord_ or num:   # an explicit «first video» with nothing to pick from: say so instead of guessing
            return ctx.t("Сначала скажите, что найти на YouTube, например «найди на ютубе рецепт плова».",
                         "Avval YouTube'dan nima qidirishni ayting.")
        return None       # «включи песню» with no search: let the music skills take it
    if num:
        idx = int(num) - 1
    elif ord_:
        idx = ORDINALS[ord_]
        if idx == -1:
            idx = len(items) - 1
    else:
        idx = 0
    if not 0 <= idx < len(items):
        return ctx.t(f"В результатах всего {len(items)}.", f"Natijalar jami {len(items)} ta.")
    item = items[idx]
    if on_tv:
        reply = _tv_video(item["id"])
        return ctx.t(f"На телевизоре: {item['title']}. {reply}", f"Televizorda: {item['title']}.")
    os.startfile(f"https://www.youtube.com/watch?v={item['id']}&autoplay=1")
    return ctx.t(f"Открываю: {item['title']}.", f"Ochyapman: {item['title']}.")


@skill(
    "apps.music",
    title={"ru": "Включить музыку (Яндекс Музыка)", "uz": "Musiqa qo'yish (Yandex Musiqa)",
           "en": "Play music (Yandex Music)", "ja": "音楽をかける"},
    patterns={
        "ru": [r"^(?:джарвис )?(?:включи|поставь|запусти|найди)(?: мне)? (?:песню|трек|альбом|плейлист|музыку|группу|исполнителя) (.+?)(?: (?:на|в) яндекс музык\w*)?$",
               r"^(?:джарвис )?(?:включи|поставь|найди) (.+?) (?:на|в) яндекс музык\w*$",
               r"^(?:джарвис )?(?:включи|поставь)(?: мне)? (музыку|что нибудь послушать|мою волну|радио)$"],
        "uz": [r"^(?:jarvis )?(.+?) (?:qoshigini|qoshiqni|musiqasini|trekini) (?:qoy|och|top)\w*$",
               r"^(?:jarvis )?(musiqa|qoshiq) (?:qoy|och)\w*$"],
        "en": [r"^(?:jarvis )?(?:play|put on)(?: some| a)? (music|song|track|album|playlist) ?(.*?)$",
               r"^(?:jarvis )?(?:play|find)(?: me)? (?:the song |the track )?(.+?)(?: on yandex music)?$"],
        "ja": [r"^(?:ジャービス[、,!！\s]*)?(?:音楽|ミュージック)を?(?:かけて|つけて|再生して)(?:ください|くれ)?$",
               r"^(?:ジャービス[、,!！\s]*)?(.+?)(?:の|という)?(?:曲|うた|歌)を?(?:かけて|流して|再生して)(?:ください|くれ)?$"],
    },
    examples={"ru": ["Включи музыку", "Включи песню Шахзода", "Поставь Imagine Dragons на Яндекс Музыке"],
              "uz": ["Musiqa qo'y", "Shahzoda qo'shig'ini qo'y"],
              "en": ["Play music", "Play the song Queen"], "ja": ["音楽をかけて", "クイーンの曲をかけて"]},
    priority=54,
)
def music(ctx: Ctx) -> str:
    q = ctx.group(1)
    service = core.CONFIG.get("music", {}).get("service", "yandex")       # the owner's choice: Yandex Music
    generic = not q or q in ("музыку", "что нибудь послушать", "мою волну", "радио", "musiqa", "qoshiq", "music", "song", "track", "album", "playlist", "音楽", "ミュージック")
    player = sys.modules.get("jarvis_plugin_music")
    if player is not None:
        # тот же путь, что у «включи музыку»: открыть, нажать Play и ПРОВЕРИТЬ, что заиграло (иначе честно сказать вслух)
        player.play("" if generic else q, ask=False)
        return (ctx.t("Включаю музыку.", "Musiqa qo'yilmoqda.", "Starting music.", "音楽をかけます。") if generic else
                ctx.t(f"Включаю: {q}.", f"Qo'yilmoqda: {q}.", f"Starting: {q}.", f"{q}をかけます。"))
    if generic:
        url = "https://music.yandex.ru" if service == "yandex" else "https://music.youtube.com"
        os.startfile(url)
        return ctx.t("Открыл музыку — нажмите Play.", "Musiqa ochildi — Play ni bosing.", "Opened music — press Play.", "音楽を開きました。再生を押してください。")
    url = (f"https://music.yandex.ru/search?text={urllib.parse.quote(q)}" if service == "yandex"
           else f"https://music.youtube.com/search?q={urllib.parse.quote(q)}")
    os.startfile(url)
    return ctx.t(f"Открыл поиск в Яндекс Музыке: {q} — выберите трек.", f"Yandex Musiqada qidiruv ochildi: {q}.",
                 f"Opened Yandex Music search for {q} — pick a track.", f"{q}をYandexミュージックで検索しました。")


@skill(
    "apps.browser",
    title={"ru": "Открыть сайт или запрос в браузере", "uz": "Saytni brauzerda ochish",
           "en": "Open a site or search in the browser", "ja": "ブラウザでサイトを開く"},
    patterns={"ru": [r"^(?:джарвис )?(?:открой|покажи) в браузере (.+)$", r"^(?:джарвис )?(?:зайди|перейди) на (?:сайт )?(.+)$"],
              "uz": [r"^(?:jarvis )?brauzerda (.+?) (?:och|korsat)\w*$", r"^(?:jarvis )?(.+?) saytiga kir\w*$"],
              "en": [r"^(?:jarvis )?(?:open|show) (?:it )?in (?:the )?browser (.+)$", r"^(?:jarvis )?(?:browse|navigate) to (.+)$"],
              "ja": [r"^(?:ジャービス[、,!！\s]*)?ブラウザで(.+)を?開(?:い|け)て(?:ください|くれ)?$"]},
    examples={"ru": ["Открой в браузере кун уз", "Зайди на сайт olx.uz"], "uz": ["Brauzerda kun.uz ni och"],
              "en": ["Open in the browser olx.uz"], "ja": ["ブラウザでクン・ウズを開いて"]},
    priority=52,
)
def browser(ctx: Ctx) -> str:
    q = ctx.group(1).strip()
    domain = re.search(r"((?:https?://)?[\w-]+(?:\.[\w-]+)*\.[a-z]{2,}(?:/\S*)?)", ctx.text, re.I)
    if q in SITES:
        url = SITES[q]
    elif domain:
        url = domain.group(1) if domain.group(1).startswith("http") else "https://" + domain.group(1)
        q = domain.group(1)
    else:
        url = "https://yandex.ru/search/?text=" + urllib.parse.quote(q)
    os.startfile(url)
    return ctx.t(f"Открываю в браузере: {q}.", f"Brauzerda ochilmoqda: {q}.",
                 f"Opening in the browser: {q}.", f"ブラウザで{q}を開きます。")


@skill(
    "apps.search",
    title={"ru": "Найти в интернете", "uz": "Internetdan qidirish",
           "en": "Search the internet", "ja": "インターネットで検索"},
    patterns={
        "ru": [r"^(?:джарвис )?(?:найди|поищи|загугли|погугли)(?: мне| нам)?(?: в интернете| в гугле| в яндексе)?(?: мне)? (.+)$"],
        "uz": [r"^(?:jarvis )?(.+?) (?:ni )?(?:internetdan |googledan |guguldan )?(?:qidir|topib ber)\w*$",
               r"^(?:jarvis )?(?:internetdan |googledan )?qidir\w* (.+)$"],
        "en": [r"^(?:jarvis )?(?:search|google|look up|find)(?: for| on the internet| in google| in yandex)? (.+)$"],
        "ja": [r"^(?:ジャービス[、,!！\s]*)?(?:ネットで|ウェブで)?(.+?)を?(?:検索|さが)して(?:ください|くれ)?$",
               r"^(?:ジャービス[、,!！\s]*)?(.+)について調べて(?:ください|くれ)?$"],
    },
    examples={"ru": ["Найди в интернете курс доллара"], "uz": ["Dollar kursini internetdan qidir"],
              "en": ["Search the dollar rate"], "ja": ["ドルのレートを検索して"]},
    priority=70,
)
def search(ctx: Ctx) -> str:
    q = ctx.group(1)
    os.startfile("https://yandex.ru/search/?text=" + urllib.parse.quote(q))
    return ctx.t(f"Ищу в интернете: {q}.", f"Internetdan qidiryapman: {q}.",
                 f"Searching the web for {q}.", f"{q}をネットで検索しています。")
