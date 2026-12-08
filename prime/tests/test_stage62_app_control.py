"""Stage 62: любая программа голосом — кнопки, меню, вкладки, поля, галочки (plugins/app_control.py + appctl.py).

Окно программы поддельное (appctl подменён): ни одно настоящее окно не трогается. Проверяется понимание фраз,
выбор элемента по имени (с падежами), проверка результата и честные ответы, и что старые команды не сломаны.
"""
import sys
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "prime" / "tests"))

# Ни одной настоящей клавиши, вкладки, программы: тест управляет только поддельным окном.
# (Раньше «Нажми контрол эс», «Напечатай: привет», «Закрой вкладку» из проверки «старые команды не сломаны»
# доходили до настоящей клавиатуры и браузера.)
import os  # noqa: E402
import subprocess  # noqa: E402
import webbrowser  # noqa: E402

for _m in ("keyboard", "pyautogui", "pyperclip"):
    sys.modules[_m] = mock.MagicMock(name=_m)
os.startfile = lambda *a, **k: None
subprocess.Popen = mock.MagicMock(name="Popen")
webbrowser.open = webbrowser.open_new_tab = lambda *a, **k: True

import appctl  # noqa: E402
from appctl import Ctl, Snap  # noqa: E402

FAILS: list[str] = []


def check(name, ok, detail=""):
    print(("OK   " if ok else "FAIL ") + name + (f" — {detail}" if detail and not ok else ""))
    if not ok:
        FAILS.append(name)


class FakeApp:
    """Окно «Блокнот + калькулятор»: нажатия меняют состояние, как в настоящей программе."""

    def __init__(self):
        self.hwnd = 77
        self.title = "Без имени — Блокнот"
        self.display = "0"
        self.pressed: list[str] = []
        self.entered = 0
        self.c = [Ctl("Файл", "menuitem"), Ctl("Правка", "menuitem"), Ctl("Вид", "tab"), Ctl("Настройки", "button"),
                  Ctl("Сохранить", "button"), Ctl("Пустая кнопка", "button"), Ctl("Семь", "button"), Ctl("Плюс", "button"),
                  Ctl("Два", "button"), Ctl("Равно", "button"), Ctl("Перенос по словам", "checkbox", toggled=False),
                  Ctl("Поиск", "edit"), Ctl("Имя", "edit"), Ctl("Сумма", "edit"), Ctl("Отключённая", "button", enabled=False)]

    def snapshot(self, hwnd, deadline=2.5):
        return Snap(hwnd, self.title, "notepad.exe", [Ctl(c.name, c.kind, c, c.value, c.toggled, c.enabled) for c in self.c]
                    + [Ctl("Результат " + self.display, "text")])

    def press(self, c):
        real = c.el
        self.pressed.append(real.name)
        if real.kind == "checkbox":
            real.toggled = not real.toggled
        elif real.name == "Сохранить":
            self.title = "Сохранение"
        elif real.name in ("Семь", "Два"):
            d = {"Семь": "7", "Два": "2"}[real.name]
            self.display = d if self.display == "0" else self.display + d
        elif real.name == "Плюс":
            self.display += "+"
        elif real.name == "Равно":
            self.display = str(eval(self.display.lstrip("0") or "0"))  # noqa: S307 — тестовая строка из цифр
        elif real.name in ("Вид", "Файл", "Настройки"):
            self.title = f"{real.name} — Блокнот"
        return "invoke"

    def set_text(self, c, text):
        c.el.value = text
        return "value"

    def read_value(self, c):
        return c.el.value


def env(app):
    return [mock.patch.object(appctl, "target_window", lambda: app.hwnd if app else 0),
            mock.patch.object(appctl, "snapshot", lambda h, deadline=2.5: app.snapshot(h)),
            mock.patch.object(appctl, "press", lambda c: app.press(c)),
            mock.patch.object(appctl, "set_text", lambda c, t: app.set_text(c, t)),
            mock.patch.object(appctl, "read_value", lambda c: app.read_value(c)),
            mock.patch.object(appctl, "send_enter", lambda: setattr(app, "entered", app.entered + 1)),
            mock.patch.object(appctl, "focus", lambda h: None), mock.patch.object(appctl, "sleep", lambda s: None)]


def run(app, phrase):
    import core
    ps = env(app)
    for p in ps:
        p.start()
    try:
        core.PENDING.clear()
        core.LAST_ACTION.clear()
        r = core.route(phrase, "ru", "текст", core.CONFIG)
        return r, core.LAST_ACTION.get("skill", "")
    finally:
        for p in ps:
            p.stop()


def test_matching():
    cs = [Ctl("Настройки", "button"), Ctl("Настройки звука", "button"), Ctl("Сохранить как", "menuitem"), Ctl("Сохранить", "button")]
    check("точное имя важнее похожего", appctl.best(cs, "сохранить").name == "Сохранить")
    check("падеж: «настройках» → «Настройки»", appctl.best(cs, "настройках").name == "Настройки")
    check("начало имени: «сохранить как»", appctl.best(cs, "сохранить как").name == "Сохранить как")
    check("чужое слово не цепляется", appctl.best(cs, "удалить") is None)


def test_phrases():
    import test_stage36_wayvel_plus as s36
    s36.setup()
    app = FakeApp()
    r, sk = run(app, "Нажми кнопку Сохранить")
    check("«Нажми кнопку Сохранить» → нажата, окно изменилось", sk == "app.press" and r == "Нажал «Сохранить»." and app.pressed[-1] == "Сохранить", r)
    app = FakeApp()
    for w in ("Нажми семь", "Нажми плюс", "Нажми два", "Нажми равно"):
        r, sk = run(app, w)
    check("калькулятор голосом: 7 + 2 = 9", app.display == "9" and sk == "app.press", f"{app.display} {app.pressed} {r}")
    r, sk = run(app, "Нажми контрол эс")
    check("«Нажми контрол эс» — по-прежнему клавиши", sk == "assist.keys", f"{sk} {r}")
    r, sk = run(app, "Нажми энтер")
    check("«Нажми энтер» — клавиша", sk == "assist.keys", sk)
    r, sk = run(FakeApp(), "Открой вкладку Вид")
    check("«Открой вкладку Вид»", sk == "app.press" and "«Вид»" in r, r)
    r, sk = run(FakeApp(), "Открой меню Файл")
    check("«Открой меню Файл»", sk == "app.press" and "«Файл»" in r, r)
    r, sk = run(FakeApp(), "Перейди в раздел настройках")
    check("падеж в фразе: «в раздел настройках» → «Настройки»", sk == "app.press" and "«Настройки»" in r, r)
    r, sk = run(FakeApp(), "Открой меню пуск")
    check("«Открой меню пуск» — не кнопка программы", sk != "app.press", sk)
    r, sk = run(FakeApp(), "Нажми кнопку Экспорт в облако")
    check("нет такой кнопки — честно и с подсказкой", "не нашёл «Экспорт в облако»" in r and "Есть:" in r, r)
    r, sk = run(FakeApp(), "Нажми пустая кнопка")
    check("ничего не изменилось — так и говорит", r == "Нажал «Пустая кнопка», но в окне ничего не изменилось.", r)
    r, sk = run(FakeApp(), "Нажми Отключённая")
    check("неактивная кнопка не нажимается", "Отключённая" not in FakeApp().pressed and "не нашёл" in r, r)
    r, sk = run(FakeApp(), "Что можно нажать")
    check("«Что можно нажать» перечисляет меню, вкладки, кнопки, поля", sk == "app.list" and "меню: Файл, Правка" in r
          and "кнопки:" in r and "поля:" in r and "Отключённая" not in r, r)
    app = FakeApp()
    r, sk = run(app, "Найди здесь котики")
    check("«Найди здесь котики» → поле поиска + Enter", sk == "app.fill" and app.c[11].value == "котики" and app.entered == 1
          and r.startswith("Ищу «котики»"), r)
    app = FakeApp()
    r, sk = run(app, "Впиши в поле Имя Алекс")
    check("«Впиши в поле Имя Алекс» → поле Имя = Алекс", sk == "app.fill" and app.c[12].value == "Алекс" and app.entered == 0, r)
    r, sk = run(app, "Введи в поле сумма 500")
    check("«Введи в поле сумма 500» (регистр)", app.c[13].value == "500", r)
    app = FakeApp()
    r, sk = run(app, "Включи галочку Перенос по словам")
    check("галочка включается и проверяется", sk == "app.toggle" and app.c[10].toggled is True and "включено" in r, r)
    r, sk = run(app, "Включи галочку перенос по словам")
    check("уже включена — не трогает", r.endswith("и так включено.") and app.pressed.count("Перенос по словам") == 1, r)
    r, sk = run(None, "Нажми кнопку Сохранить")
    check("нет окна программы — честно", r == sys.modules["jarvis_plugin_app_control"].NO_WINDOW, r)
    # старые команды не перехвачены
    for phrase, want in (("Нажми плей", "music.press_play"), ("Найди в интернете рецепт плова", "apps.search"),
                         ("Найди в заметках домофон", "notes.search"), ("Закрой вкладку", "everyday.tabs"),
                         ("Найди файл договор", "desktop.find_file"), ("Напиши маме что я опоздаю", "messaging.send"),
                         ("Напечатай: привет", "assist.type")):
        import core
        target = next(s for s in core.SKILLS if s.name == want)
        with mock.patch.object(target, "handler", lambda ctx: "MARK"):     # сам навык не выполняется
            r, sk = run(FakeApp(), phrase)
        check(f"«{phrase}» — по-прежнему {want}", sk == want and r == "MARK", f"{sk} {r}")


if __name__ == "__main__":
    test_matching()
    test_phrases()
    print("\nИТОГ:", "всё прошло" if not FAILS else f"провалов: {len(FAILS)}")
    sys.exit(1 if FAILS else 0)
