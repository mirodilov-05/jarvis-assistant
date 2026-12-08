"""Stage 78 (Jarvis 2.0, этап 4; сценарий приёмки 3): слой управления программами с лестницей способов
и «добавь строку в таблицу и проверь итог».

Окна, UI Automation, DOM, зрение и клавиши — подделки; программы — nova.ports.FakePorts; таблицы — временные xlsx.
"""
import os
import stat
import sys
import tempfile
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "prime" / "tests"))

import skill_sweep  # noqa: E402,F401 — песочница ставится при импорте
import appctl  # noqa: E402
import core  # noqa: E402
import execution  # noqa: E402
import tool_registry as tr  # noqa: E402
from openpyxl import Workbook, load_workbook  # noqa: E402

from control import base, ladder, sheet  # noqa: E402
from control.adapters import (AppsAdapter, DomAdapter, InputAdapter, UIAAdapter, VisionAdapter,  # noqa: E402
                              XlsxAdapter)
from control.base import Element, Target  # noqa: E402
from nova import ports as nports  # noqa: E402

FAILS: list[str] = []
TMP = Path(tempfile.mkdtemp(prefix="jarvis78_"))


def check(name, ok, detail=""):
    print(("OK   " if ok else "FAIL ") + name + (f" — {detail}" if detail and not ok else ""), flush=True)
    if not ok:
        FAILS.append(name)


def make_xlsx(name, rows, total=False):
    p = TMP / name
    wb = Workbook()
    ws = wb.active
    ws.append(["Товар", "Цена"])
    for r in rows:
        ws.append(r)
    if total:
        ws.append(["Итого", f"=SUM(B2:B{ws.max_row})"])
    wb.save(p)
    return p


def disk_sum(p):
    ws = load_workbook(p).active
    return sum(c.value for c in ws["B"] if isinstance(c.value, (int, float)))


# ---- подделка UI Automation ---------------------------------------------------------------------------------------

class FakeUIA:
    def __init__(self):
        self.wins = {}            # hwnd -> {"title", "exe", "controls": [Ctl], "hung"}
        self.on_press = {}        # (hwnd, name) -> fn(win)
        self.reject_text = False
        self.focused = 0

    def add(self, hwnd, title, controls, exe="app.exe", hung=False):
        self.wins[hwnd] = {"title": title, "exe": exe, "controls": controls, "hung": hung}

    def window(self, words):
        for h, w in self.wins.items():
            if not words or any(x.lower() in (w["title"] + w["exe"]).lower() for x in words):
                return h
        return 0

    def snapshot(self, hwnd):
        w = self.wins[hwnd]
        return appctl.Snap(hwnd, w["title"], w["exe"], [appctl.Ctl(c.name, c.kind, None, c.value, c.toggled, c.enabled,
                                                                   dict(c.extra)) for c in w["controls"]])

    def best(self, controls, query, kinds=None):
        return appctl.best(controls, query, kinds)

    def _hwnd_of(self, ctl):
        return next(h for h, w in self.wins.items() if any(c.name == ctl.name and c.kind == ctl.kind for c in w["controls"]))

    def press(self, ctl):
        h = self._hwnd_of(ctl)
        fn = self.on_press.get((h, ctl.name))
        if fn:
            fn(self.wins[h])
        return "invoke"

    def set_text(self, ctl, text):
        h = self._hwnd_of(ctl)
        if not self.reject_text:
            for c in self.wins[h]["controls"]:
                if c.name == ctl.name and c.kind == ctl.kind:
                    c.value = text
        return "value"

    def focus(self, hwnd):
        self.focused = hwnd

    def hung(self, hwnd):
        return self.wins[hwnd]["hung"]

    def sleep(self, s):
        pass


class FakePage:
    def __init__(self, title, els):
        self.title, self.els, self.vals, self.clicked = title, els, {}, []

    def elements(self):
        return self.els

    def click(self, name):
        if any(e.name == name for e in self.els):
            self.clicked.append(name)
            return True
        return False

    def fill(self, name, text):
        if any(e.name == name and e.kind == "edit" for e in self.els):
            self.vals[name] = text
            return True
        return False

    def value(self, name):
        return self.vals.get(name, "")

    def text(self):
        return " ".join(e.name for e in self.els)


class FakeDom:
    def __init__(self):
        self.pages = {}

    def page(self, key):
        return self.pages.get(key)


def C(name, kind, value=""):
    return appctl.Ctl(name, kind, None, value)


# ---- 1. общие части: человек, пути ------------------------------------------------------------------------------

def test_base():
    r = base.needs_human("Проверка", [Element("Я не робот", "checkbox")])
    check("CAPTCHA → needs_user (captcha), не обходим", r and r.status == "needs_user" and r.error_code == "captcha", r)
    r = base.needs_human("Вход", [Element("Введите код из SMS", "text"), Element("Код", "edit")])
    check("код подтверждения → needs_user (mfa)", r and r.error_code == "mfa", r)
    r = base.needs_human("Почта", [Element("Логин", "edit"), Element("Пароль", "edit")])
    check("поле пароля → needs_user (login_required)", r and r.error_code == "login_required", r)
    check("обычное окно → ничего не требует", base.needs_human("Блокнот", [Element("Файл", "menuitem")]) is None)

    p = make_xlsx("base.xlsx", [["хлеб", 45]])
    check("файл в temp можно менять", base.check_file(p, (".xlsx",), True) is None)
    r = base.check_file(TMP / "нет.xlsx", (".xlsx",), True)
    check("нет файла → file_not_found", r and r.error_code == "file_not_found", r)
    txt = TMP / "x.txt"
    txt.write_text("x", encoding="utf-8")
    r = base.check_file(txt, (".xlsx",), True)
    check("не xlsx → path_denied", r and r.error_code == "path_denied", r)
    with mock.patch.object(base, "allowed_roots", lambda: [TMP / "другая"]):
        r = base.check_file(p, (".xlsx",), True)
        check("вне разрешённых папок → path_denied", r and r.error_code == "path_denied", r)
        check("читать вне папок можно", base.check_file(p, (".xlsx",), False) is None)
    lock = TMP / ("~$" + p.name)
    lock.write_bytes(b"x")
    r = base.check_file(p, (".xlsx",), True)
    check("файл открыт в Excel (~$) → needs_user file_busy", r and r.status == "needs_user" and r.error_code == "file_busy", r)
    lock.unlink()
    os.chmod(p, stat.S_IREAD)
    r = base.check_file(p, (".xlsx",), True)
    check("только для чтения → path_denied", r and r.error_code == "path_denied", r)
    os.chmod(p, stat.S_IREAD | stat.S_IWRITE)


# ---- 2. сценарий 3 на временных таблицах -------------------------------------------------------------------------

def test_sheet():
    p = make_xlsx("расходы.xlsx", [["хлеб", 45], ["сыр", 300]])
    r = sheet.add_row_and_check(p, ["молоко", 120])
    check("строка добавлена и итог сверен → success", r.status == "success", r)
    ev = r.evidence
    check("evidence: было 345, добавлено 120, стало 465", (ev["sum_before"], ev["added"], ev["sum_after"]) == (345, 120, 465), ev)
    check("все проверки по диску прошли", all(ev["checks"].values()), ev["checks"])
    check("независимое чтение файла: сумма 465, 4 строки", disk_sum(p) == 465 and load_workbook(p).active.max_row == 4)
    check("снимок до/после: хеш файла изменился", ev["before"]["sha"] != ev["after"]["sha"] and ev["after"]["n_rows"] == 3)
    check("способ — ступень 1 (api / openpyxl)", ev["method"] == "api" and ev["tried"][0]["adapter"] == "xlsx", ev["tried"])
    check("резервная копия лежит во временной папке", Path(ev["backup"]).is_file() and disk_sum(ev["backup"]) == 345)
    check("ответ говорит «было / стало» и «сверил»", "было 345" in r.summary and "465" in r.summary and "сверил" in r.summary, r.summary)

    # строка «Итого» с формулой остаётся внизу, диапазон растягивается
    p2 = make_xlsx("итог.xlsx", [["хлеб", 45], ["сыр", 300], ["чай", 90]], total=True)
    r = sheet.add_row_and_check(p2, ["молоко", 120], column="цена")
    ws = load_workbook(p2).active
    check("с «Итого»: success", r.status == "success", r)
    check("новая строка над «Итого»", ws["A5"].value == "молоко" and ws["A6"].value == "Итого", [c.value for c in ws["A"]])
    check("формула итога растянута: =SUM(B2:B5)", ws["B6"].value == "=SUM(B2:B5)", ws["B6"].value)
    check("проверка «формула захватывает строку»", r.evidence["checks"]["formula_covers_row"], r.evidence)

    # проверка не сошлась → откат из копии
    p3 = make_xlsx("сбой.xlsx", [["хлеб", 45]])
    orig = p3.read_bytes()

    class Liar(XlsxAdapter):
        def do_append_row(self, t, row, **kw):
            return super().do_append_row(t, [row[0], 999], **kw)           # «записал», но не то
    r = sheet.add_row_and_check(p3, ["молоко", 120], controller=ladder.Controller([Liar()]))
    check("запись не совпала с диском → failed verify_mismatch", r.status == "failed" and r.error_code == "verify_mismatch", r)
    check("таблица возвращена как была", p3.read_bytes() == orig)
    check("в ответе нет «готово», сказано «вернул»", "вернул" in r.summary.lower() and "готов" not in r.summary.lower(), r.summary)

    # Excel держит файл
    p4 = make_xlsx("занят.xlsx", [["хлеб", 45]])
    (TMP / ("~$" + p4.name)).write_bytes(b"x")
    before = p4.read_bytes()
    r = sheet.add_row_and_check(p4, ["молоко", 120])
    check("файл открыт в Excel → needs_user, файл не тронут", r.status == "needs_user" and p4.read_bytes() == before, r)

    r = sheet.add_row_and_check(make_xlsx("б.xlsx", [["хлеб", 45]]), ["молоко"])
    check("в строке нет числа → failed с подсказкой", r.status == "failed" and r.next_action, r)
    r = sheet.add_row_and_check(make_xlsx("в.xlsx", [["хлеб", 45]]), ["молоко", 120], column="вес")
    check("нет такой колонки → failed, названы колонки", r.status == "failed" and "Цена" in r.summary, r)
    r = sheet.add_row_and_check("", ["молоко", 120])
    check("таблицы нет → failed file_not_found", r.error_code == "file_not_found", r)


# ---- 3. лестница способов на подделках окон ---------------------------------------------------------------------

def test_ladder():
    ui = FakeUIA()
    ui.add(1, "Блокнот", [C("Сохранить", "button"), C("Текст", "edit")], "notepad.exe")
    ui.on_press[(1, "Сохранить")] = lambda w: w.update(title="Блокнот — сохранено")
    keys_sent, pasted = [], []
    uia = UIAAdapter(ui)
    ctl = ladder.Controller([XlsxAdapter(), DomAdapter(), uia, VisionAdapter(look=lambda q: "Окно: кнопка Сохранить"),
                             InputAdapter(keys=keys_sent.append, paste=pasted.append, probe=uia)])
    t = Target(app="Блокнот")

    r = ctl.do("state", t)
    check("state: окно найдено, элементы посчитаны", r.status == "success" and r.evidence["elements"] == 2, r)
    r = ctl.do("press", t, name="Сохранить")
    check("press через UIA → success, окно изменилось", r.status == "success" and r.evidence["method"] == "uia", r)
    check("снимок до и после в evidence", r.evidence["before"]["sig"] != r.evidence["after"]["sig"], r.evidence)
    r = ctl.do("press", t, name="Сохранить")
    check("повторное нажатие без изменений → unknown, а не «готово»", r.status == "unknown" and r.error_code == "no_visible_change", r)

    r = ctl.do("press", t, name="Отправить отчёт")
    check("нет элемента → failed element_not_found с подсказкой", r.status == "failed" and r.error_code == "element_not_found"
          and "Сохранить" in r.evidence.get("available", []), r)
    check("мышь/клавиши без разрешения не пробовались", not keys_sent and all(x["adapter"] != "input" for x in r.evidence["tried"]),
          r.evidence["tried"])
    r = ctl.do("press", t, name="ctrl+s", allow_input=True)
    check("с разрешением: UIA не нашёл → ступень 5, клавиша нажата", keys_sent == ["ctrl+s"]
          and [x["adapter"] for x in r.evidence["tried"]] == ["uia", "input"], r.evidence["tried"])
    check("клавиши без видимого изменения → unknown", r.status == "unknown", r)

    r = ctl.do("type", t, text="привет")
    check("type через UIA: значение перечитано → success", r.status == "success" and r.evidence["value"] == "привет", r)
    ui.reject_text = True
    r = ctl.do("type", t, text="другое", field="Текст")
    check("поле не приняло текст → failed value_not_set", r.status == "failed" and r.error_code == "value_not_set", r)
    ui.reject_text = False

    r = ctl.do("press", Target(app="Фотошоп"), name="ОК", allow_input=True)
    check("окна нет → failed window_not_found, дальше не идём", r.error_code == "window_not_found" and not pasted
          and len(keys_sent) == 1, r.evidence["tried"])

    ui.add(2, "Вход — Почта", [C("Логин", "edit"), C("Пароль", "edit"), C("Войти", "button")], "chrome.exe")
    r = ctl.do("press", Target(window="Почта"), name="Войти")
    check("окно входа → needs_user login_required, пароль не вводим", r.status == "needs_user" and r.error_code == "login_required", r)
    r = ctl.do("type", Target(window="Почта"), text="secret", field="Пароль")
    check("вписать в поле пароля нельзя → needs_user", r.status == "needs_user", r)
    ui.add(3, "Проверка безопасности", [C("Я не робот", "checkbox")], "chrome.exe")
    r = ctl.do("press", Target(window="безопасности"), name="Я не робот", allow_input=True)
    check("CAPTCHA → needs_user captcha, клавиши не нажаты", r.error_code == "captcha" and len(keys_sent) == 1, r)
    ui.add(4, "Зависла", [C("ОК", "button")], "hang.exe", hung=True)
    r = ctl.do("press", Target(window="Зависла"), name="ОК")
    check("программа не отвечает → failed app_not_responding", r.error_code == "app_not_responding", r)

    r = ctl.do("read", t)
    check("read: текст окна в рамке «чужие данные»", r.status == "success" and execution.UNTRUSTED_NOTE in r.summary, r)

    # DOM — ступень 2 раньше UIA; без backend — пропуск
    dom = FakeDom()
    dom.pages["https://example.test"] = FakePage("Магазин", [Element("Купить", "button"), Element("Поиск", "edit")])
    ctl2 = ladder.Controller([DomAdapter(dom), UIAAdapter(ui)])
    r = ctl2.do("type", Target(url="https://example.test"), text="чайник", field="Поиск")
    check("сайт: DOM (ступень 2) вписал и перечитал поле", r.status == "success" and r.evidence["method"] == "dom", r)
    r = ctl2.do("press", Target(url="https://example.test"), name="Купить")
    check("DOM press без проверки результата → unknown", r.status == "unknown" and r.evidence["method"] == "dom", r)
    check("без DOM-backend ступень 2 не участвует", not DomAdapter().supports("press", Target(url="https://x.test")))
    dom.pages["https://bank.test"] = FakePage("Банк", [Element("Код из SMS", "text"), Element("Код", "edit")])
    r = ctl2.do("type", Target(url="https://bank.test"), text="1234", field="Код")
    check("сайт просит код → needs_user mfa, код не вводим", r.error_code == "mfa" and not dom.pages["https://bank.test"].vals, r)

    # только мышь/клавиши умеют действие → без разрешения честный отказ
    r = ladder.Controller([InputAdapter(keys=keys_sent.append, paste=pasted.append)]).do("type", t, text="x")
    check("ступень 5 без разрешения → failed input_not_allowed", r.error_code == "input_not_allowed" and not pasted, r)
    r = ctl.do("frobnicate", t)
    check("неизвестное действие → failed not_supported", r.error_code == "not_supported", r)

    # зрение: только чтение, результат unknown, CAPTCHA видна
    v = VisionAdapter(look=lambda q: "Перед вами капча, введите символы")
    check("зрение видит CAPTCHA → needs_user", v.run("read", t).error_code == "captcha")
    check("зрение не нажимает", not v.supports("press", t))


# ---- 4. программы через Nova (FakePorts) --------------------------------------------------------------------------

def test_apps():
    fp = nports.FakePorts(catalog={"telegram": nports.Target("app", "Telegram", r"C:\T\Telegram.exe", ["telegram"])})
    apps = AppsAdapter(ports=fp, background=lambda fn: None, on_late=lambda turn, out: None)
    ctl = ladder.Controller([apps])
    r = ctl.do("state", Target(app="telegram"))
    check("state: установлен, не запущен", r.status == "success" and r.evidence["installed"] and not r.evidence["running"], r)
    r = ctl.do("open", Target(app="telegram"))
    check("open через Nova: окно проверено → success", r.status == "success" and r.evidence.get("nova") == "app.open", r)
    check("Nova запустила программу", ("launch", "Telegram") in fp.actions, fp.actions)
    r = ctl.do("state", Target(app="telegram"))
    check("state после open: запущен, окно спереди", r.evidence["running"] and r.evidence["front"], r)
    other = fp.add_window("notepad.exe", "Блокнот")
    r = ctl.do("switch", Target(app="telegram"))
    check("switch: Telegram снова спереди", r.status == "success" and fp.foreground_exe() == "telegram.exe", r)
    r = ctl.do("close", Target(app="telegram"))
    check("close через Nova → success", r.status == "success" and r.evidence.get("nova") == "app.close", r)
    r = ctl.do("open", Target(app="фотошоп"))
    check("нет программы → failed app_not_installed", r.status == "failed" and r.error_code == "app_not_installed", r)
    r = ctl.do("switch", Target(app="telegram"))
    check("switch к закрытой → failed window_not_found", r.error_code == "window_not_found", r)
    check("окно блокнота не тронуто", other in fp.wins)


# ---- 5. навык и маршрут -------------------------------------------------------------------------------------------

def test_skill():
    sc = sys.modules.get("jarvis_plugin_sheet_check")
    office = sys.modules.get("jarvis_plugin_office")
    check("плагин sheet_check загружен", sc is not None and office is not None)
    if not sc:
        return
    phrase = "Открой Excel, добавь строку молоко, 120 и проверь итоговую сумму"
    m = tr.match(phrase)
    check("фраза сценария 3 → office.xlsx_row_check", m is not None and m.name == "office.xlsx_row_check", m)
    check("риск R2 (меняет файл)", tr.get("office.xlsx_row_check").risk == "R2" and tr.risk_for(phrase)[0] == "R2")
    plain = tr.match("Добавь строку хлеб, 45")
    check("обычное «добавь строку» по-прежнему office.xlsx_row", plain is not None and plain.name == "office.xlsx_row", plain)

    p = make_xlsx("голос.xlsx", [["хлеб", 45], ["сыр", 300]])
    opened = []
    with mock.patch.object(office, "current", lambda k: p), mock.patch.object(sc, "OPEN", opened.append):
        reply = core.route(phrase, "ru", "текст", core.CONFIG) or ""
    check("ответ: было 345, стало 465", "345" in reply and "465" in reply, reply)
    check("LAST — ExecutionResult success с evidence", sc.LAST is not None and sc.LAST.status == "success"
          and sc.LAST.evidence["sum_after"] == 465, sc.LAST)
    check("«Открой Excel» → таблица открыта после проверки", opened == [str(p)], opened)
    res = execution.from_step(reply, core.LAST_ACTION, False, verify=tr.verify_of("office.xlsx_row_check"))
    check("для агента это success (вердикт verified)", res.status == "success", (core.LAST_ACTION, res))
    check("строка на диске", disk_sum(p) == 465)

    with mock.patch.object(office, "current", lambda k: p), mock.patch.object(sc, "OPEN", opened.append):
        reply = core.route("Добавь строку чай 90 и проверь сумму по колонке цена", "ru", "текст", core.CONFIG) or ""
    check("без «открой»: колонка по имени, 465 → 555, таблица не открывается", "555" in reply and len(opened) == 1, reply)

    (TMP / ("~$" + p.name)).write_bytes(b"x")
    with mock.patch.object(office, "current", lambda k: p), mock.patch.object(sc, "OPEN", opened.append):
        reply = core.route(phrase, "ru", "текст", core.CONFIG) or ""
    res = execution.from_step(reply, core.LAST_ACTION, False)
    check("файл открыт в Excel → агент видит needs_user", res.status == "needs_user" and sc.LAST.error_code == "file_busy", (reply, res))
    with mock.patch.object(office, "current", lambda k: None):
        reply = core.route(phrase, "ru", "текст", core.CONFIG) or ""
    res = execution.from_step(reply, core.LAST_ACTION, False)
    check("таблицы нет → failed, без «готово»", res.status == "failed" and "готов" not in reply.lower(), reply)


def main():
    for fn in (test_base, test_sheet, test_ladder, test_apps, test_skill):
        try:
            fn()
        except Exception as e:  # noqa: BLE001
            import traceback
            traceback.print_exc()
            check(f"{fn.__name__} не упал", False, repr(e))
    print("stage 78: OK" if not FAILS else f"stage 78: {len(FAILS)} FAIL: {FAILS}")
    sys.exit(1 if FAILS else 0)


main()
