"""Stage 82 (Jarvis 2.0, этап 5): проверка результата для частых действий вне Nova — окна, музыка / видео, телевизор.

verifiers.snapshot (до навыка) → действие (здесь: подделка меняет мир) → verifiers.verify (после) → статус.
Проверяется: успех, провал (окно не свернулось, звук не пошёл / не стих), недоступная проверка → unknown,
сломанная проверка → unknown, зависшая проверка → unknown за бюджет, телевизор только по ответу устройства,
а итог доходит до execution.from_step как success / failed. Окна, звук и телевизор — подделки.
"""
import sys
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "prime" / "tests"))

import skill_sweep  # noqa: E402,F401 — песочница ставится при импорте
import execution  # noqa: E402
import verifiers  # noqa: E402

FAILS: list[str] = []


def check(name, ok, detail=""):
    print(("OK   " if ok else "FAIL ") + name + (f" — {detail}" if detail and not ok else ""), flush=True)
    if not ok:
        FAILS.append(name)


DESK = 1


class Fake:
    """Мир для проверок: окна (hwnd → состояние) и звучащие программы. Ничего настоящего не трогает."""

    def __init__(self):
        self.wins = {100: {"min": False, "max": False, "rect": (100, 100, 900, 700)},
                     200: {"min": False, "max": False, "rect": (200, 150, 1000, 750)},
                     300: {"min": True, "max": False, "rect": (0, 0, 800, 600)}}
        self.fg = 100
        self.sound: list[str] | None = []
        self.no_windows = False
        self.hang = None            # threading.Event: чтение звука «висит», пока не отпустят
        self.boom = False

    def foreground(self):
        return self.fg

    def is_desktop(self, h):
        return h == DESK

    def exists(self, h):
        return h in self.wins

    def is_minimized(self, h):
        return self.wins[h]["min"] if h in self.wins else False

    def is_maximized(self, h):
        return self.wins[h]["max"] if h in self.wins else False

    def windows(self, minimized=False):
        if self.no_windows:
            return None
        return [h for h, w in self.wins.items() if w["min"] == minimized]

    def rect(self, h):
        return self.wins[h]["rect"] if h in self.wins else None

    def work_area(self):
        return 0, 0, 1920, 1040

    def sound_apps(self):
        if self.boom:
            raise RuntimeError("COM сломался")
        if self.hang is not None:
            self.hang.wait(4)
        return None if self.sound is None else list(self.sound)


def run(skill, text, reply, act=None, fake=None, budget=verifiers.CHECK_BUDGET):
    f = fake or Fake()
    snap = verifiers.snapshot(skill, text, f)
    if act:
        act(f)
    t0 = time.monotonic()
    got = verifiers.verify(skill, text, reply, snap, f, budget=budget)
    return got, time.monotonic() - t0


# ---------------------------------------------------------------- реестр
for name in ("prime.tv", "tv.media", "desktop.windows", "multi.tile", "multi.cascade", "multi.only", "multi.others",
             "multi.corner", "multi.open", "music.play", "music.pause", "system.media", "music.youtube", "video.pause"):
    check(f"в реестре: {name}", name in verifiers.VERIFIERS)
check("нет проверки → None", verifiers.verify("basics.time", "который час", "12:00", None, Fake()) is None)
check("нет проверки → снимок None", verifiers.snapshot("basics.time", "который час", Fake()) is None)

# ---------------------------------------------------------------- окна
(st, ev), secs = run("desktop.windows", "сверни окно", "Свернул.", lambda f: f.wins[100].update(min=True))
check("сверни окно: свернулось → success", st == "success", f"{st} {ev}")
check("успех без ожидания всего бюджета", secs < 0.6, f"{secs:.2f}s")

(st, ev), secs = run("desktop.windows", "сверни окно", "Свернул.")
check("сверни окно: не свернулось → failed", st == "failed", f"{st} {ev}")
check("провал укладывается в 1.5 с", secs <= 1.6, f"{secs:.2f}s")


def _fg_max(f):
    f.wins[100]["max"] = True


f0 = Fake()
f0.wins[100]["max"] = True
(st, ev), _ = run("desktop.windows", "сверни окно", "Свернул.", lambda f: f.wins[100].update(max=False), fake=f0)
check("Win+↓ у развёрнутого: восстановилось → success (шаг вниз)", st == "success", f"{st} {ev}")

(st, ev), _ = run("desktop.windows", "разверни окно", "Развернул.", _fg_max)
check("разверни окно → success", st == "success", f"{st} {ev}")
(st, ev), _ = run("desktop.windows", "разверни окно", "Развернул.")
check("разверни окно, не развернулось → failed", st == "failed", f"{st} {ev}")

(st, ev), _ = run("desktop.windows", "сверни все окна", "Свернул все окна.", lambda f: setattr(f, "fg", DESK))
check("сверни все окна: впереди рабочий стол → success", st == "success", f"{st} {ev}")
(st, ev), _ = run("desktop.windows", "закрой окно", "Закрыл окно.", lambda f: f.wins.pop(100))
check("закрой окно: окна нет → success", st == "success", f"{st} {ev}")
(st, ev), _ = run("desktop.windows", "закрой окно", "Закрыл окно.")
check("закрой окно: осталось (диалог сохранения) → failed", st == "failed" and "сохранении" in ev.get("why", ""), f"{st} {ev}")
(st, ev), _ = run("desktop.windows", "переключи окно", "Переключил.", lambda f: setattr(f, "fg", 200))
check("переключи окно: другое впереди → success", st == "success", f"{st} {ev}")
(st, ev), _ = run("desktop.windows", "окно влево", "Окно слева.", lambda f: f.wins[100].update(rect=(0, 0, 960, 1040)))
check("окно влево: у левого края → success", st == "success", f"{st} {ev}")
(st, ev), _ = run("desktop.windows", "окно вправо", "Окно справа.", lambda f: f.wins[100].update(rect=(0, 0, 960, 1040)))
check("окно вправо, а оно слева → failed", st == "failed", f"{st} {ev}")
(st, ev), _ = run("desktop.windows", "восстанови окна", "Вернул свёрнутые окна.", lambda f: f.wins[300].update(min=False))
check("верни окна: свёрнутых меньше → success", st == "success", f"{st} {ev}")
(st, ev), _ = run("desktop.windows", "закрой окно", "Это моё окно, сэр. Скажите «сверни в трей».")
check("навык отказался сам («моё окно») → unknown", st == "unknown", f"{st} {ev}")
fd = Fake()
fd.fg = DESK
(st, ev), _ = run("desktop.windows", "сверни окно", "Свернул.", fake=fd)
check("впереди рабочий стол: сворачивать нечего → unknown", st == "unknown", f"{st} {ev}")


def _only(f):
    f.wins[200]["min"] = True


(st, ev), _ = run("multi.only", "оставь только хром", "Оставил «хром», свернул остальные окна: 1.", _only)
check("multi.only: одно окно впереди → success", st == "success", f"{st} {ev}")
(st, ev), _ = run("multi.others", "сверни остальные окна", "Оставил только это окно.")
check("multi.others: остальные не свернулись → failed", st == "failed", f"{st} {ev}")
(st, ev), secs = run("multi.only", "оставь только зум", "Не вижу открытого окна «зум». Ничего не сворачиваю.")
check("multi.only: окна нет → failed сразу", st == "failed" and secs < 0.3, f"{st} {ev} {secs:.2f}s")


def _tile(f):
    f.wins[100]["rect"] = (0, 0, 960, 1040)
    f.wins[200]["rect"] = (960, 0, 1920, 1040)


(st, ev), _ = run("multi.tile", "разложи окна", "Разложил 2 окна.", _tile)
check("multi.tile: окна сдвинуты → success", st == "success", f"{st} {ev}")
(st, ev), _ = run("multi.tile", "разложи окна", "Разложил 2 окна.")
check("multi.tile: ничего не сдвинулось → unknown (могли уже стоять так)", st == "unknown", f"{st} {ev}")
(st, ev), _ = run("multi.corner", "окно по центру", "Готово.", lambda f: f.wins[100].update(rect=(560, 220, 1360, 820)))
check("multi.corner: окно сдвинуто → success", st == "success", f"{st} {ev}")
(st, ev), _ = run("multi.open", "открой хром и телеграм рядом", "Открываю хром, телеграм и раскладываю по экрану.")
check("multi.open: фоновое → unknown (async)", st == "unknown" and ev.get("why") == "async", f"{st} {ev}")

fn = Fake()
fn.no_windows = True
(st, ev), _ = run("multi.others", "сверни остальные окна", "Оставил только это окно.", fake=fn)
check("список окон недоступен → unknown", st == "unknown", f"{st} {ev}")

# ---------------------------------------------------------------- звук
fp = Fake()
fp.sound = ["chrome.exe"]
(st, ev), _ = run("music.pause", "пауза", "Пауза.", lambda f: setattr(f, "sound", []), fake=fp)
check("пауза: звук стих → success", st == "success", f"{st} {ev}")
fp = Fake()
fp.sound = ["chrome.exe"]
(st, ev), secs = run("music.pause", "пауза", "Пауза.", fake=fp)
check("пауза: звук не стих → failed", st == "failed", f"{st} {ev}")
check("провал паузы ≤ 1.5 с", secs <= 1.6, f"{secs:.2f}s")
(st, ev), _ = run("music.pause", "пауза", "Сейчас ничего не играет, сэр.")
check("умная пауза при тишине → success", st == "success", f"{st} {ev}")
(st, ev), _ = run("music.pause", "продолжи", "Продолжаю.")
check("продолжи: звук не пошёл → failed", st == "failed", f"{st} {ev}")
(st, ev), _ = run("music.pause", "продолжи", "Продолжаю.", lambda f: setattr(f, "sound", ["spotify.exe"]))
check("продолжи: звук пошёл → success", st == "success", f"{st} {ev}")
(st, ev), _ = run("music.pause", "пауза", "Система управления телевизором не запущена.")
check("пауза на ТВ, PRIME не запущен → failed", st == "failed", f"{st} {ev}")
(st, ev), _ = run("music.pause", "пауза", "Пауза на телевизоре.")
check("пауза на ТВ без состояния → unknown", st == "unknown", f"{st} {ev}")

(st, ev), _ = run("system.media", "пауза", "Готово.", lambda f: setattr(f, "sound", ["chrome.exe"]))
check("медиа-клавиша «пауза» при тишине включила звук → failed", st == "failed", f"{st} {ev}")
(st, ev), _ = run("system.media", "следующий трек", "Готово.")
check("следующий трек: смену не видно → unknown", st == "unknown", f"{st} {ev}")
fv = Fake()
fv.sound = ["chrome.exe"]
(st, ev), _ = run("video.pause", "поставь видео на паузу", "", lambda f: setattr(f, "sound", []), fake=fv)
check("видео на паузу: стихло → success", st == "success", f"{st} {ev}")

(st, ev), secs = run("music.play", "включи музыку для работы", "Включаю: Lofi mix.")
check("music.play: плеер ещё грузится → partial, без ожидания", st == "partial" and secs < 0.4, f"{st} {ev} {secs:.2f}s")
(st, ev), _ = run("music.youtube", "поставь believer в ютуб", "Включаю: Believer.", lambda f: setattr(f, "sound", ["chrome.exe"]))
check("music.youtube: новый звук → success", st == "success", f"{st} {ev}")
(st, ev), _ = run("music.play", "включи музыку", "Что включить, сэр: Мою волну…?")
check("music.play задал вопрос → unknown", st == "unknown", f"{st} {ev}")

fu = Fake()
fu.sound = None
(st, ev), _ = run("music.pause", "пауза", "Пауза.", fake=fu)
check("аудио-сессии недоступны → unknown", st == "unknown" and ev.get("why") == "no_audio_sessions", f"{st} {ev}")

fb = Fake()
fb.sound = ["chrome.exe"]
(st, ev), _ = run("video.pause", "пауза видео", "", lambda f: setattr(f, "boom", True), fake=fb)
check("исключение в проверке → unknown", st == "unknown" and "error" in ev.get("why", ""), f"{st} {ev}")

# ---------------------------------------------------------------- таймаут
fh = Fake()
fh.sound = ["chrome.exe"]
snap = verifiers.snapshot("music.pause", "пауза", fh)
fh.hang = threading.Event()
t0 = time.monotonic()
got = verifiers.verify("music.pause", "пауза", "Пауза.", snap, fh)
secs = time.monotonic() - t0
fh.hang.set()
check("зависшая проверка → unknown «timeout»", got and got[0] == "unknown" and got[1].get("why") == "timeout", str(got))
check("зависшая проверка не держит дольше 1.5 с", secs <= 1.7, f"{secs:.2f}s")

fh2 = Fake()
fh2.hang = threading.Event()
t0 = time.monotonic()
snap = verifiers.snapshot("music.pause", "пауза", fh2)
secs = time.monotonic() - t0
fh2.hang.set()
check("зависший снимок → ≤ 0.5 с, ошибка в снимке", snap.get("error") == "timeout" and secs <= 0.7, f"{snap} {secs:.2f}s")
got = verifiers.verify("music.pause", "пауза", "Пауза.", snap, Fake())
check("после зависшего снимка проверка → unknown", got[0] == "unknown", str(got))

# ---------------------------------------------------------------- телевизор: только ответ устройства
TV = [
    ("включи телевизор", "Система управления телевизором не запущена. Запустите Jarvis PRIME.", "failed"),
    ("включи телевизор", "Телевизор уже включён.", "success"),
    ("статус телевизора", "Телевизор в режиме ожидания.", "success"),
    ("включи телевизор", "Телевизор в режиме ожидания.", "failed"),
    ("громче телевизор", "Телевизор не отвечает: он выключен или не в сети.", "failed"),
    ("выключи телевизор", "Телевизор не отвечает: он выключен или не в сети.", "success"),
    ("громче телевизор", "Готово.", "unknown"),
]
for text, reply, want in TV:
    (st, ev), secs = run("prime.tv", text, reply)
    check(f"ТВ «{text}» / «{reply[:30]}» → {want}", st == want and secs < 0.3, f"{st} {ev}")
(st, ev), _ = run("tv.media", "поставь музыку на телевизоре", "Ставлю на телевизоре: Hits. Включаю видео на телевизоре.")
check("tv.media: команда ушла, итог не виден → unknown", st == "unknown", f"{st} {ev}")
check("ТВ: никаких новых запросов к сети", not [b for b in skill_sweep.BLOCKED if "8765" in str(b) or "http" in str(b)],
      str(skill_sweep.BLOCKED[-3:]))

# ---------------------------------------------------------------- до execution.from_step
la = {"skill": "desktop.windows", "verdict": ""}
verifiers.record(la, verifiers.verify("desktop.windows", "сверни окно", "Свернул.",
                                      verifiers.snapshot("desktop.windows", "сверни окно", Fake()), Fake()))
r = execution.from_step("Свернул.", la, False, verify="post")
check("failed → LAST_ACTION.verdict failed → from_step failed", la["verdict"] == "failed" and r.status == "failed", f"{la} {r}")

f1 = Fake()
s1 = verifiers.snapshot("desktop.windows", "сверни окно", f1)
f1.wins[100]["min"] = True
la = {"skill": "desktop.windows", "verdict": ""}
verifiers.record(la, verifiers.verify("desktop.windows", "сверни окно", "Свернул.", s1, f1))
r = execution.from_step("Свернул.", la, False, verify="post")
check("success → from_step success", r.status == "success" and la["post"]["status"] == "success", f"{la} {r}")

la = {"skill": "music.pause", "verdict": ""}
verifiers.record(la, ("unknown", {"why": "no_audio_sessions"}))
r = execution.from_step("Не получилось поставить паузу.", la, False, verify="post")
check("unknown не ставит вердикт: провал из ответа навыка остаётся", la["verdict"] == "" and r.status == "failed", f"{la} {r}")
la = {"skill": "music.play", "verdict": ""}
verifiers.record(la, ("partial", {}))
check("partial → pending → from_step partial", execution.from_step("Включаю.", la, False).status == "partial")

print(f"\n{len(FAILS)} провалов" if FAILS else "\nstage 82: OK")
sys.exit(1 if FAILS else 0)
