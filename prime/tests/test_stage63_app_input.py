"""Stage 63: голосом в поиск / чат ИИ открытой программы и «ищи» / «отправь» (plugins/app_input.py).

Окна поддельные, клавиатура/буфер/браузер подменены ДО загрузки Джарвиса: ни одной настоящей клавиши.
"""
import os
import subprocess
import sys
import time
import webbrowser
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "prime" / "tests"))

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


class Win:
    def __init__(self, title="YouTube — Яндекс Браузер", fields=None, react=True, echo=True):
        self.hwnd, self.title, self.react, self.echo = 5, title, react, echo
        self.fields = fields if fields is not None else [
            Ctl("Адресная строка", "edit", extra={"area": 30000}), Ctl("Введите запрос", "edit", extra={"area": 20000})]
        self.submitted: list[str] = []
        self.typed: list[tuple] = []

    def snapshot(self, h, deadline=2.5):
        return Snap(h, self.title, "browser.exe", [Ctl(f.name, f.kind, f, f.value, None, True, dict(f.extra)) for f in self.fields])

    def type_into(self, h, c, text, replace):
        f = c.el
        self.typed.append((f.name, text, replace))
        f.value = text if replace else f.value + text

    def read_text(self, c):
        return c.el.value if self.echo else "что-то другое"

    def submit(self, h, c):
        self.submitted.append(c.el.value)
        if self.react:
            self.title = c.el.value + " — поиск"
            c.el.value = ""


STATE = {"win": None}


def patches():
    w = lambda: STATE["win"]  # noqa: E731
    return [mock.patch.object(appctl, "target_window", lambda: w().hwnd if w() else 0),
            mock.patch.object(appctl, "snapshot", lambda h, deadline=2.5: w().snapshot(h)),
            mock.patch.object(appctl, "type_into", lambda h, c, t, r: w().type_into(h, c, t, r)),
            mock.patch.object(appctl, "read_text", lambda c: w().read_text(c)),
            mock.patch.object(appctl, "submit", lambda h, c: w().submit(h, c)),
            mock.patch.object(appctl, "focus", lambda h: None), mock.patch.object(appctl, "sleep", lambda s: None)]


def say(phrase):
    import core
    core.PENDING.clear()
    core.LAST_ACTION.clear()
    r = core.route(phrase, "ru", "голос", core.CONFIG)
    return r, core.LAST_ACTION.get("skill", "")


def test_all():
    import test_stage36_wayvel_plus as s36
    s36.setup()
    import core
    ai = sys.modules["jarvis_plugin_app_input"]
    ps = patches()
    for p in ps:
        p.start()
    try:
        STATE["win"] = w = Win()
        r, sk = say("Напиши в поиске котики")
        check("«Напиши в поиске котики» → поле поиска страницы, не адресная строка",
              sk == "app.type" and w.fields[1].value == "котики" and w.fields[0].value == "" and "Скажите «ищи»" in r, f"{sk} {r}")
        check("Enter ещё не нажат", w.submitted == [])
        r, sk = say("Ищи")
        check("«Ищи» → Enter в том же поле, страница отреагировала", sk == "app.submit" and w.submitted == ["котики"] and r == "Ищу.", f"{sk} {r}")
        r, sk = say("Ищи")
        check("второе «ищи» без нового текста — не наше", sk != "app.submit", sk)
        STATE["win"] = w = Win()
        r, sk = say("Введи как приготовить плов и ищи")
        check("«…и ищи» в той же фразе — сразу поиск", w.submitted == ["как приготовить плов"] and r == "Ищу.", f"{w.submitted} {r}")
        # чат ИИ
        STATE["win"] = w = Win("ChatGPT — Яндекс Браузер", [Ctl("Адресная строка", "edit", extra={"area": 30000}),
                                                            Ctl("", "edit", extra={"area": 300000, "hint": "Спросите что-нибудь"}),
                                                            Ctl("Поиск в чатах", "edit", extra={"area": 9000})])
        r, sk = say("Спроси здесь, что такое инфляция")
        check("«Спроси здесь …» в ChatGPT → большое поле промпта и отправить",
              sk == "app.ask" and w.submitted == ["что такое инфляция"] and r == "Отправил.", f"{sk} {w.submitted} {r}")
        STATE["win"] = Win()
        import gemini_agent                   # без заглушки фраза уходит в настоящий Gemini (сеть, квота 429)
        with mock.patch.object(next(s for s in core.SKILLS if s.name == "llm.chat"), "handler", lambda ctx: "МОЗГ"),                 mock.patch.object(gemini_agent, "wanted", lambda t: False):
            r, sk = say("Спроси что такое инфляция")
        check("нейросеть не открыта — «спроси» не печатается в YouTube", sk != "app.ask" and STATE["win"].typed == [], f"{sk} {r}")
        # поле в фокусе важнее
        STATE["win"] = w = Win(fields=[Ctl("Поиск", "edit", extra={"area": 5000}), Ctl("Комментарий", "edit", extra={"focus": True, "area": 5000})])
        say("Напиши здесь отличное видео")
        check("курсор стоит в поле — пишет туда", w.fields[1].value == "отличное видео" and w.fields[0].value == "", str([f.value for f in w.fields]))
        STATE["win"] = Win(fields=[Ctl("Адресная строка", "edit", extra={"area": 30000})])
        say("Напиши в поиске погода ташкент")
        check("на странице нет поля — адресная строка (поиск в интернете)", STATE["win"].fields[0].value == "погода ташкент")
        STATE["win"] = Win(fields=[])
        r, sk = say("Напиши в поиске котики")
        check("полей нет — честно", "не вижу поля для ввода" in r, r)
        STATE["win"] = Win(echo=False)
        r, sk = say("Напиши в поиске котики")
        check("в поле не тот текст — честно, без «готово»", "вижу другой текст" in r, r)
        STATE["win"] = w = Win()
        real_type = w.type_into

        def lose_first(h, c, text, replace, n=[0]):        # страница ещё грузилась: первый ввод пропал
            n[0] += 1
            real_type(h, c, text, replace)
            if n[0] == 1:
                c.el.value = ""
        w.type_into = lose_first
        r, sk = say("Напиши в поиске котики")
        check("первый ввод пропал (страница грузилась) — второй заход, текст в поле",
              w.fields[1].value == "котики" and len(w.typed) == 2 and "Скажите «ищи»" in r, f"{w.typed} {r}")
        STATE["win"] = w = Win()
        say("Напиши в поиске котики")
        w.fields[1].value = ""                             # страница перезагрузилась и стёрла поле
        r, sk = say("Ищи")
        check("поле опустело до «ищи» — Enter в пустое поле не жмёт, говорит честно",
              w.submitted == [] and "опустело" in r, f"{w.submitted} {r}")
        STATE["win"] = w = Win(react=False)
        say("Напиши в поиске котики")
        r, sk = say("Отправь")
        check("Enter не дал реакции — так и говорит", "не отреагировало" in r, r)
        STATE["win"] = Win()
        say("Напиши в поиске котики")
        STATE["win"] = Win("Блокнот")
        STATE["win"].hwnd = 9
        r, sk = say("Ищи")
        check("окно сменилось — не жмёт Enter в чужом окне", STATE["win"].submitted == [] and "уже не спереди" in r, r)
        # диктовка
        STATE["win"] = w = Win()
        r, sk = say("Режим ввода")
        check("«Режим ввода» — диктовка началась", sk == "app.dictate" and "Диктуйте" in r, r)
        say("билеты в Москву")
        say("на завтра")
        check("фразы печатаются подряд (дописываются)", w.fields[1].value == "билеты в Москву на завтра", repr(w.fields[1].value))
        kb = sys.modules["keyboard"]
        kb.send.reset_mock()
        say("сотри слово")
        check("«сотри слово» → Ctrl+Backspace", any(c.args == ("ctrl+backspace",) for c in kb.send.call_args_list))
        r, sk = say("Отправь")
        check("«Отправь» → Enter и конец диктовки", w.submitted and r == "Ищу." and not ai.INPUT["dictate"], r)
        with mock.patch.object(next(s for s in core.SKILLS if s.name == "basics.time"), "handler", lambda ctx: "ВРЕМЯ"):
            r, sk = say("Который час")
        check("после диктовки команды снова команды", r == "ВРЕМЯ", r)
        STATE["win"] = w = Win()
        say("Пиши")
        r, _ = say("Стоп")
        check("«Стоп» — диктовка закончена, ничего не отправлено", r == "Ввод закончил." and w.submitted == [], r)
        say("Пиши")
        ai.INPUT["at"] = time.time() - 600
        with mock.patch.object(next(s for s in core.SKILLS if s.name == "basics.time"), "handler", lambda ctx: "ВРЕМЯ"):
            r, _ = say("Который час")
        check("диктовка сама закрывается после тишины", r == "ВРЕМЯ" and w.fields[1].value == "", r)
        # старые команды не перехвачены (сами навыки не выполняются)
        ai.INPUT.update(hwnd=0, dictate=False)
        for phrase, want in (("Напечатай: привет", "assist.type"), ("Напиши маме что я опоздаю", "messaging.send"),
                             ("Найди здесь котики", "app.fill"), ("Впиши в поле Имя Алекс", "app.fill"),
                             ("Нажми кнопку Сохранить", "app.press"), ("Найди в интернете рецепт плова", "apps.search")):
            target = next(s for s in core.SKILLS if s.name == want)
            with mock.patch.object(target, "handler", lambda ctx: "MARK"):
                r, sk = say(phrase)
            check(f"«{phrase}» — по-прежнему {want}", sk == want and r == "MARK", f"{sk} {r}")
    finally:
        for p in ps:
            p.stop()


if __name__ == "__main__":
    test_all()
    print("\nИТОГ:", "всё прошло" if not FAILS else f"провалов: {len(FAILS)}")
    sys.exit(1 if FAILS else 0)
