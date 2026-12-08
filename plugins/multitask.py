"""Multitasking by voice, virtual desktops and a few more everyday shortcuts.

  Раскладка:   «разложи окна» · «режим многозадачности» · «раздели экран» · «окна каскадом»
  Несколько окон сразу:  «открой хром и телеграм рядом» · «открой хром, ворд и проводник для многозадачности»
  Фокус:       «сверни всё кроме хрома» · «оставь только телеграм» · «сверни остальные окна»
  Углы:        «окно в левый верхний угол» · «окно по центру»
  Столы:       «новый рабочий стол» · «следующий рабочий стол» · «предыдущий рабочий стол» · «закрой рабочий стол» · «обзор окон»
  Мелочи:      «скриншот области» · «история буфера» · «эмодзи» · «быстрые настройки» · «центр уведомлений» ·
               «очисти буфер обмена» · «тёмная тема» / «светлая тема» · «выключи компьютер через час»

Nothing here closes a program or deletes anything. Windows are only moved, resized or minimised (and can be brought back with
«верни окна»); the shutdown timer asks «да/нет» first and is cancelled with «отмени выключение».
"""
from __future__ import annotations

import ctypes
import math
import re
import subprocess
import sys
import threading
import time

import core
from core import Ctx, skill

NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
MAX_WINDOWS = 6


def _wp():
    return sys.modules.get("jarvis_plugin_windows_plus")


def _keys(combo: str) -> None:
    import keyboard
    keyboard.send(combo)


# ---------------------------------------------------------------------------------------------------- geometry (pure)

def layout(n: int, area: tuple[int, int, int, int]) -> list[tuple[int, int, int, int]]:
    """n windows on a work area (left, top, right, bottom) -> [(x, y, w, h)]: halves, 1+2, 2x2, then a grid."""
    left, top, right, bottom = area
    w, h = right - left, bottom - top
    if n <= 0:
        return []
    if n == 1:
        return [(left, top, w, h)]
    if n == 2:
        return [(left, top, w // 2, h), (left + w // 2, top, w - w // 2, h)]
    if n == 3:
        return [(left, top, w // 2, h), (left + w // 2, top, w - w // 2, h // 2), (left + w // 2, top + h // 2, w - w // 2, h - h // 2)]
    cols = 2 if n == 4 else math.ceil(math.sqrt(n))
    rows = math.ceil(n / cols)
    cw, ch = w // cols, h // rows
    return [(left + (i % cols) * cw, top + (i // cols) * ch, cw, ch) for i in range(n)]


def cascade(n: int, area: tuple[int, int, int, int]) -> list[tuple[int, int, int, int]]:
    left, top, right, bottom = area
    w, h = int((right - left) * 0.7), int((bottom - top) * 0.7)
    step = min(48, max(24, ((right - left) - w) // max(1, n)))
    return [(left + i * step, top + i * step, w, h) for i in range(n)]


def corner(where: str, area: tuple[int, int, int, int]) -> tuple[int, int, int, int]:
    left, top, right, bottom = area
    w, h = (right - left) // 2, (bottom - top) // 2
    return {"lt": (left, top, w, h), "rt": (left + w, top, w, h), "lb": (left, top + h, w, h), "rb": (left + w, top + h, w, h),
            "center": (left + (right - left) // 6, top + (bottom - top) // 8, (right - left) * 2 // 3, (bottom - top) * 3 // 4)}[where]


# ---------------------------------------------------------------------------------------------------- windows

def _cloaked(hwnd: int) -> bool:
    try:
        v = ctypes.c_int(0)
        ctypes.windll.dwmapi.DwmGetWindowAttribute(hwnd, 14, ctypes.byref(v), 4)
        return bool(v.value)
    except Exception:  # noqa: BLE001
        return False


def real_windows(minimised: bool = False) -> list[int]:
    """Program windows in z-order (front first): visible, titled, not cloaked, not tool windows, not Jarvis himself."""
    w = _wp()
    if not w or not w.IS_WIN:
        return []
    out: list[int] = []

    def cb(hwnd, _l):
        if not w.u32.IsWindowVisible(hwnd) or w.u32.GetWindow(hwnd, 4) or w.u32.GetWindowTextLengthW(hwnd) == 0:
            return True
        if bool(w.u32.IsIconic(hwnd)) != minimised or _cloaked(hwnd):
            return True
        if w.u32.GetWindowLongW(hwnd, -20) & 0x80:                  # WS_EX_TOOLWINDOW
            return True
        t = w.title(hwnd)
        if t in ("Program Manager", "Settings") and not minimised and w._exe(hwnd) in ("explorer.exe", ""):
            return True
        if "джарвис" in t.lower() or "jarvis" in t.lower():
            return True
        out.append(int(hwnd))
        return True

    w.u32.EnumWindows(w.EnumProc(cb), 0)
    return out


def _place(hwnd: int, rect: tuple[int, int, int, int]) -> None:
    w = _wp()
    x, y, cw, ch = rect
    w.u32.ShowWindow(hwnd, 9)                                       # restore (a maximised window cannot be moved)
    w.u32.MoveWindow(hwnd, x, y, cw, ch, True)


def _arrange(hwnds: list[int], rects: list[tuple[int, int, int, int]]) -> None:
    for h, r in zip(hwnds, rects):
        _place(h, r)


# a spoken program name -> parts of its .exe or window title
APPS = {
    "хром": ("chrome",), "хроме": ("chrome",), "гугл хром": ("chrome",), "chrome": ("chrome",),
    "браузер": ("chrome", "msedge", "firefox", "yandex", "brave", "opera"), "браузере": ("chrome", "msedge", "firefox", "yandex", "brave", "opera"),
    "эдж": ("msedge",), "едж": ("msedge",), "фаерфокс": ("firefox",), "яндекс": ("yandex",), "опера": ("opera",),
    "телеграм": ("telegram",), "телеграмм": ("telegram",), "телеграме": ("telegram",), "телега": ("telegram",),
    "ватсап": ("whatsapp",), "вацап": ("whatsapp",), "дискорд": ("discord",), "зум": ("zoom",), "тимс": ("teams",),
    "ворд": ("winword",), "word": ("winword",), "эксель": ("excel",), "excel": ("excel",), "пауэрпоинт": ("powerpnt",),
    "повер поинт": ("powerpnt",), "блокнот": ("notepad",), "проводник": ("explorer",), "калькулятор": ("calc", "calculator", "калькулятор"),
    "стим": ("steam",), "спотифай": ("spotify",), "ютуб": ("youtube",), "почта": ("outlook", "mail", "gmail", "почта"),
    "код": ("code",), "вс код": ("code",), "терминал": ("windowsterminal", "cmd", "powershell"), "консоль": ("windowsterminal", "cmd", "powershell"),
    "паинт": ("mspaint",), "настройки": ("systemsettings", "настройки"), "диспетчер задач": ("taskmgr",),
}


def find_by_name(name: str, hwnds: list[int]) -> list[int]:
    """Windows whose program or title matches the spoken name."""
    w = _wp()
    name = re.sub(r"\s+", " ", name.lower().replace("ё", "е")).strip(" .,!?")
    name = re.sub(r"^(?:в |во |на )", "", name)
    keys = APPS.get(name) or APPS.get(name.rstrip("аеуыию")) or tuple(k for k in re.findall(r"[a-zа-я0-9]{3,}", name))
    out = []
    for h in hwnds:
        hay = (re.sub(r"\.exe$", "", w._exe(h)) + " " + w.title(h)).lower().replace("ё", "е")
        if any(k in hay for k in keys):
            out.append(h)
    return out


def _words(text: str) -> list[str]:
    return [x.strip() for x in re.split(r"\s*,\s*|\s+и\s+", text) if x.strip()]


def _note(n: int, one: str, few: str, many: str) -> str:
    return f"{n} {one if n % 10 == 1 and n % 100 != 11 else few if 2 <= n % 10 <= 4 and not 12 <= n % 100 <= 14 else many}"


# ---------------------------------------------------------------------------------------------------- skills

@skill("multi.already_on", title={"ru": "«Включи ноутбук» — он уже включён"},
       patterns={"ru": [r"^(?:джарвис )?(?:включи|запусти|подключи) (?:ноутбук|ноут|компьютер|комп|пк)$"]},
       examples={"ru": ["Включи ноутбук"]}, priority=2)
def already_on(ctx: Ctx) -> str:
    return "Он уже включён, сэр. Если нужно перезагрузить, скажите «перезагрузи ноутбук»."


@skill("multi.tile", title={"ru": "Разложить окна по экрану (многозадачность)"},
       patterns={"ru": [r"^(?:джарвис )?(?:разложи|расположи|упорядочь|выровняй|расставь|построй)(?: все| мои| открытые)*(?: окна| программы)(?: ровно| сеткой| плиткой| рядом| по экрану)?$",
                        r"^(?:джарвис )?(?:включи )?(?:режим многозадачности|многозадачность|раздели экран|разделить экран|окна рядом|окна сеткой|окна плиткой)$"]},
       examples={"ru": ["Разложи окна", "Раздели экран", "Окна сеткой"]}, priority=2)
def tile(ctx: Ctx) -> str:
    w = _wp()
    if not w or not w.IS_WIN:
        return "Окна раскладываются только в Windows."
    wins = real_windows()[:MAX_WINDOWS]
    if len(wins) < 2:
        return "Открытых окон меньше двух: раскладывать нечего. Скажите «открой хром и телеграм рядом»."
    wins = wins[::-1]                                              # the oldest in front goes first: the layout keeps their order
    _arrange(wins, layout(len(wins), w.work_area()))
    return f"Разложил {_note(len(wins), 'окно', 'окна', 'окон')}."


@skill("multi.cascade", title={"ru": "Окна каскадом"},
       patterns={"ru": [r"^(?:джарвис )?(?:расположи |разложи |сделай )?(?:все )?окна каскадом$", r"^(?:джарвис )?каскад окон$"]},
       examples={"ru": ["Окна каскадом"]}, priority=4)
def do_cascade(ctx: Ctx) -> str:
    w = _wp()
    if not w or not w.IS_WIN:
        return "Окна раскладываются только в Windows."
    wins = real_windows()[:MAX_WINDOWS][::-1]
    if len(wins) < 2:
        return "Открытых окон меньше двух."
    _arrange(wins, cascade(len(wins), w.work_area()))
    return f"Расположил каскадом {_note(len(wins), 'окно', 'окна', 'окон')}."


@skill("multi.only", title={"ru": "Оставить одно окно, остальные свернуть"},
       patterns={"ru": [r"^(?:джарвис )?(?:сверни|убери|спрячь) (?:все|всё|остальные|остальное)(?: окна| программы)? (?:кроме|за исключением) (?P<a>.+)$",
                        r"^(?:джарвис )?оставь (?:только|открытым|открытой) (?P<a>.+?)(?:, остальное сверни| а остальное сверни)?$"]},
       examples={"ru": ["Сверни всё кроме хрома", "Оставь только телеграм"]}, priority=4)
def only(ctx: Ctx) -> str | None:
    w = _wp()
    if not w or not w.IS_WIN:
        return None
    name = ctx.match.group("a")
    wins = real_windows()
    keep = find_by_name(name, wins)
    if not keep:
        return f"Не вижу открытого окна «{name}». Ничего не сворачиваю."
    others = [h for h in wins if h not in keep]
    for h in others:
        w.u32.ShowWindow(h, 6)                                      # minimise
    w.focus(keep[0])
    return f"Оставил «{name}», свернул остальные окна: {len(others)}. Скажите «верни окна», чтобы вернуть их."


@skill("multi.others", title={"ru": "Свернуть остальные окна, кроме текущего"},
       patterns={"ru": [r"^(?:джарвис )?(?:сверни|убери) (?:остальные|прочие|другие)(?: окна)?$", r"^(?:джарвис )?(?:оставь|только) это окно$"]},
       examples={"ru": ["Сверни остальные окна"]}, priority=4)
def others(ctx: Ctx) -> str:
    _keys("windows+home")
    return "Оставил только это окно."


@skill("multi.open", title={"ru": "Открыть несколько программ сразу и разложить рядом"},
       patterns={"ru": [r"^(?:джарвис )?(?:открой|запусти|включи) (?P<a>.+?) (?:рядом|вместе|по половинкам|по половинам|половинками|на две половины|пополам(?: экрана| в экране| на экране)?|поровну|друг с другом|сеткой|плиткой|"
                        r"и разложи(?: их)?|и расположи(?: их)?|для многозадачности|в разных окнах|на экране вместе)"
                        r"(?: (?:ну|ну то|вот|пожалуйста|давай|короче|ладно))*$"]},
       examples={"ru": ["Открой хром и телеграм рядом", "Открой хром, ворд и проводник для многозадачности"]}, priority=4)
def open_many(ctx: Ctx) -> str:
    w = _wp()
    if not w or not w.IS_WIN:
        return "Окна раскладываются только в Windows."
    names = _words(ctx.match.group("a"))[:5]
    if len(names) < 2:
        return "Назовите хотя бы две программы: «открой хром и телеграм рядом»."

    def run() -> None:
        got: list[int] = []
        for name in names:
            before = set(w.windows())
            try:
                if not core.open_target(name):
                    core.log.info("multitask: nothing found for %r", name)
                    continue
            except Exception:  # noqa: BLE001
                core.log.exception("multitask: %s failed", name)
                continue
            end = time.time() + 14
            while time.time() < end:                               # the new window — or one that was already open
                fresh = [h for h in w.windows() if h not in before]
                known = find_by_name(name, real_windows())
                pick = fresh or known
                if pick:
                    got.append(pick[0])
                    break
                time.sleep(0.4)
        got = list(dict.fromkeys(got))
        if len(got) >= 2:
            time.sleep(0.8)
            _arrange(got, layout(len(got), w.work_area()))
        elif got:
            w.focus(got[0])

    threading.Thread(target=run, daemon=True, name="multi-open").start()
    return f"Открываю {', '.join(names)} и раскладываю по экрану."


@skill("multi.corner", title={"ru": "Окно в угол или по центру"},
       patterns={"ru": [r"^(?:джарвис )?окно (?:в )?(?P<w>левый верхний|правый верхний|левый нижний|правый нижний|левый верх|правый верх|левый низ|правый низ|по центру|в центр|на центр)(?: угол)?$",
                        r"^(?:джарвис )?(?:поставь |прижми )окно (?:в )?(?P<w>левый верхний|правый верхний|левый нижний|правый нижний|центр|по центру)(?: угол)?$"]},
       examples={"ru": ["Окно в левый верхний угол", "Окно по центру"]}, priority=4)
def do_corner(ctx: Ctx) -> str:
    w = _wp()
    if not w or not w.IS_WIN:
        return "Окна двигаются только в Windows."
    spec = ctx.match.group("w")
    code = "center" if re.search(r"центр", spec) else ("l" if "лев" in spec else "r") + ("t" if re.search(r"верх", spec) else "b")
    hwnd = int(w.u32.GetForegroundWindow())
    if not hwnd or "джарвис" in w.title(hwnd).lower():
        wins = real_windows()
        hwnd = wins[0] if wins else 0
    if not hwnd:
        return "Нет окна, которое можно двигать."
    _place(hwnd, corner(code, w.work_area()))
    return "Готово."


DESKTOP_KEYS = [
    (r"(?:новый|создай|добавь) (?:виртуальный )?рабочий стол", "windows+ctrl+d", "Новый рабочий стол."),
    (r"(?:следующий|правый) (?:виртуальный )?рабочий стол|стол вправо", "windows+ctrl+right", "Следующий рабочий стол."),
    (r"(?:предыдущий|левый) (?:виртуальный )?рабочий стол|стол влево", "windows+ctrl+left", "Предыдущий рабочий стол."),
    (r"закрой (?:этот |текущий )?(?:виртуальный )?рабочий стол", "windows+ctrl+f4", "Закрыл рабочий стол: его окна перешли на соседний."),
    (r"обзор окон|покажи все окна|все окна и столы|режим обзора", "windows+tab", "Обзор окон."),
]


@skill("multi.desktops", title={"ru": "Виртуальные рабочие столы и обзор окон"},
       patterns={"ru": [r"^(?:джарвис )?(" + "|".join(rx for rx, _, _ in DESKTOP_KEYS) + r")$"]},
       examples={"ru": ["Новый рабочий стол", "Следующий рабочий стол", "Обзор окон"]}, priority=4)
def desktops(ctx: Ctx) -> str | None:
    for rx, keys, reply in DESKTOP_KEYS:
        if re.fullmatch(rf"(?:джарвис )?(?:{rx})", ctx.norm):
            _keys(keys)
            return reply
    return None


QUICK_KEYS = [
    (r"скриншот области|вырежи область экрана|снимок области|ножницы", "windows+shift+s", "Выделите область на экране."),
    (r"историю буфера windows|панель буфера обмена|журнал буфера", "windows+v", "Панель буфера обмена Windows."),
    (r"(?:открой |покажи )?эмодзи|смайлики", "windows+.", "Эмодзи."),
    (r"быстрые настройки|центр управления", "windows+a", "Быстрые настройки."),
    (r"(?:открой |покажи )?(?:центр )?уведомлени\w+", "windows+n", "Центр уведомлений."),
    (r"поиск windows|поиск виндовс|открой поиск windows", "windows+s", "Поиск."),
    (r"запись экрана|запиши экран", "windows+alt+r", "Запись экрана Windows."),
    (r"режим проекции|подключи (?:второй )?экран|проектор", "windows+p", "Выберите режим проекции."),
    (r"увеличь экран|включи лупу", "windows+=", "Лупа включена."),
    (r"выключи лупу|убери лупу", "windows+esc", "Лупа выключена."),
]


@skill("multi.quickkeys", title={"ru": "Быстрые функции Windows: скриншот области, буфер, эмодзи, уведомления"},
       patterns={"ru": [r"^(?:джарвис )?(" + "|".join(rx for rx, _, _ in QUICK_KEYS) + r")$"]},
       examples={"ru": ["Скриншот области", "Эмодзи", "Быстрые настройки"]}, priority=5)
def quick_keys(ctx: Ctx) -> str | None:
    for rx, keys, reply in QUICK_KEYS:
        if re.fullmatch(rf"(?:джарвис )?(?:{rx})", ctx.norm):
            _keys(keys)
            return reply
    return None


@skill("multi.clipclear", title={"ru": "Очистить буфер обмена"},
       patterns={"ru": [r"^(?:джарвис )?(?:очисти|сотри|удали) (?:содержимое )?буфер(?:а)? обмена$", r"^(?:джарвис )?очисти буфер$"]},
       examples={"ru": ["Очисти буфер обмена"]}, priority=5)
def clip_clear(ctx: Ctx) -> str:
    subprocess.run(["powershell", "-NoProfile", "-Command", "Set-Clipboard -Value $null"], capture_output=True, timeout=10,
                   creationflags=NO_WINDOW)
    return "Буфер обмена очищен."


def _theme(light: bool) -> None:
    import winreg
    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize", 0, winreg.KEY_SET_VALUE) as k:
        winreg.SetValueEx(k, "AppsUseLightTheme", 0, winreg.REG_DWORD, int(light))
        winreg.SetValueEx(k, "SystemUsesLightTheme", 0, winreg.REG_DWORD, int(light))


@skill("multi.theme", title={"ru": "Тёмная / светлая тема Windows"},
       patterns={"ru": [r"^(?:джарвис )?(?:включи |поставь |сделай )?(?P<t>тёмную|темную|светлую) тему(?: windows| виндовс)?$",
                        r"^(?:джарвис )?(?:включи |поставь )?(?P<t>тёмный|темный|светлый) режим windows$"]},
       examples={"ru": ["Включи тёмную тему", "Светлую тему"]}, priority=5)
def theme(ctx: Ctx) -> str:
    light = ctx.match.group("t").startswith("свет")
    try:
        _theme(light)
    except Exception as e:  # noqa: BLE001
        core.log.warning("theme failed: %s", e)
        return "Не получилось сменить тему: Windows не дал записать настройку."
    return "Светлая тема включена." if light else "Тёмная тема включена."


_NUM = {"полчаса": 30, "час": 60, "два часа": 120, "три часа": 180}


@skill("multi.shutdown_timer", title={"ru": "Выключить компьютер через время (спросит «да»)"},
       patterns={"ru": [r"^(?:джарвис )?(?:выключи|выруби) (?:компьютер|ноутбук|пк)(?: сам)? через (?P<n>полчаса|час|два часа|три часа)$"]},
       examples={"ru": ["Выключи компьютер через час", "Выключи компьютер через полчаса"]}, priority=3)
def shutdown_timer(ctx: Ctx) -> str:
    spec = ctx.match.group("n")
    minutes = _NUM[spec]                                           # «N минут» / «N часов» is more.shutdown_later

    def go() -> str:
        subprocess.run(["shutdown", "/s", "/t", str(minutes * 60)], creationflags=NO_WINDOW)
        return f"Хорошо, выключу через {minutes} мин. Скажите «отмени выключение», если передумаете."

    return core.ask_confirm(ctx, f"Выключить компьютер через {minutes} мин?", go)


core._LONG_OK.update({"multi.open", "multi.only", "multi.shutdown_timer", "multi.tile", "multi.corner"})
