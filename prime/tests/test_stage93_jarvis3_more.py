"""Stage 93 (Jarvis 3.0, доделки): раздел «Центр» в окне, вложения в письма, лимит денег и расписание процессов,
финансовые расчёты, гипотезы в памяти, новые ИИ-модели, шифрование одобрений (DPAPI), сдача домашки
(открыть задание и файл), «Ножницы» не игра.

Сеть, почтовые серверы, браузер и ИИ подменены; данные — во временной папке (core.DATA). DPAPI — настоящий.
"""
import ctypes
import sys
import tempfile
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "prime" / "tests"))

REAL_DLLS = (ctypes.WinDLL("crypt32"), ctypes.WinDLL("kernel32"))     # до песочницы: DPAPI проверяется по-настоящему
import skill_sweep  # noqa: E402,F401
import core  # noqa: E402
import secure_store  # noqa: E402

secure_store.DLLS = REAL_DLLS

TMP = Path(tempfile.mkdtemp(prefix="jarvis93_"))
FAILS: list[str] = []


def check(name, ok, detail=""):
    print(("OK   " if ok else "FAIL ") + name + (f" — {detail}" if detail and not ok else ""), flush=True)
    if not ok:
        FAILS.append(name)


def say(text, source="текст"):
    core.LAST_ACTION.update(skill="", failed=False)
    return core.route(text, "ru", source, core.CONFIG) or ""


def main():
    with mock.patch.object(core, "DATA", TMP), \
            mock.patch.object(core, "save_setting", lambda sec, k, v: core.CONFIG.setdefault(sec, {}).__setitem__(k, v)), \
            mock.patch.object(core, "speak", lambda *a, **k: None):
        t_encryption()
        t_attach()
        t_budget_schedule()
        t_goal_voice()
        t_finance()
        t_memory()
        t_models()
        t_homework_submit()
        t_center()
        t_misc()
    print("stage 93:", "OK" if not FAILS else f"FAIL ({len(FAILS)}): {FAILS}")
    return 1 if FAILS else 0


def _draft(to="ivan@example.com"):
    import approvals as ap
    import workspaces
    data = workspaces.load()
    d = {"id": f"d{len(data['drafts'])}", "kind": "email", "to": to, "subject": "Re: отчёт", "body": "Отчёт во вложении.",
         "status": "draft", "origin": "mail_assistant"}
    data["drafts"].append(d)
    workspaces.save(data)
    a = ap.request("email.send", "ответ: отчёт", {"Кому": to, "Тема": d["subject"], "Текст": d["body"], "Вложения": "нет"},
                   {"draft_id": d["id"]})
    return d, a


# ------------------------------------------------------------------------------------------------------------------
def t_encryption():
    import approvals as ap
    import secure_store as ss
    a = ap.request("test.kind", "секретное письмо", {"Текст": "ПРИВАТНЫЙ_ТЕКСТ_123"}, {})
    raw = (TMP / "approvals.json").read_text(encoding="utf-8")
    check("одобрения на диске зашифрованы (DPAPI): текста письма в файле не видно",
          ss.is_encrypted(TMP / "approvals.json") and "ПРИВАТНЫЙ_ТЕКСТ_123" not in raw, raw[:60])
    check("и читаются обратно", ap.get(a["n"])["preview"]["Текст"] == "ПРИВАТНЫЙ_ТЕКСТ_123")
    plain = TMP / "plain.json"
    plain.write_text('{"x": 1}', encoding="utf-8")
    check("старый незашифрованный файл читается как раньше", ss.read_json(plain) == {"x": 1})
    with mock.patch.dict(core.CONFIG, {"security": {"encrypt_private": False}}):
        check("настройка encrypt_private=false → обычный JSON", ss.dumps({"a": 1}).startswith("{"))
    bad = TMP / "approvals.json"
    keep = bad.read_text(encoding="utf-8")
    bad.write_text(ss.MAGIC + "испорчено", encoding="utf-8")
    items = ap.load()
    left = list(TMP.glob("approvals.unreadable-*.json"))
    check("нерасшифруемый файл не затирается — откладывается копия", items == [] and left, left)
    bad.write_text(keep, encoding="utf-8")


# ------------------------------------------------------------------------------------------------------------------
def t_attach():
    import approvals as ap
    import connections
    import mail_assistant as ma
    import workspaces
    d, a = _draft()
    ap.show(a["n"])
    f = TMP / "отчёт.pdf"
    f.write_bytes(b"%PDF-1.4 test")
    ok, text = ma.attach(a["n"], str(f))
    a2 = ap.get(a["n"])
    check("файл приложен, превью показывает вложение", ok and "отчёт.pdf" in a2["preview"]["Вложения"], text)
    check("после изменения письмо нужно посмотреть заново", a2["shown"] is False and not ap.approve(a["n"])[0])
    key = TMP / "id_rsa"
    key.write_text("PRIVATE", encoding="utf-8")
    ok, text = ma.attach(a["n"], str(key))
    check("ключи и пароли не прикладываются", not ok and "ключи" in text, text)
    ok, text = ma.attach(a["n"], str(TMP / "нет.pdf"))
    check("несуществующий файл — честно", not ok and "Файла нет" in text)
    big = TMP / "big.bin"
    with big.open("wb") as fh:
        fh.truncate(ma.MAX_ATTACH + 1)
    ok, text = ma.attach(a["n"], str(big))
    check("больше 20 МБ — отказ", not ok and "20 МБ" in text, text)
    sent = []

    class FakeSMTP:
        def __init__(self, *a, **k): pass
        def __enter__(self): return self
        def __exit__(self, *a): return False
        def login(self, *a): pass
        def send_message(self, msg): sent.append(msg); return {}

    acc = [{"address": "me@example.com", "imap_host": "imap.example.com"}]
    with mock.patch.object(connections, "load", lambda: {"email": acc}), \
            mock.patch.object(connections, "get_secret", lambda k: "app-password"), \
            mock.patch("smtplib.SMTP_SSL", FakeSMTP), mock.patch("imaplib.IMAP4_SSL", side_effect=OSError("нет сети")):
        ap.show(a["n"])
        ok, text = ap.approve(a["n"])
    names = [p.get_filename() for p in sent[0].iter_attachments()] if sent else []
    check("письмо ушло с вложением", ok and names == ["отчёт.pdf"], (text, names))
    check("в «Отправленных» не найдено → честно так и сказано", "не вижу" in text, text)
    d2 = next(x for x in workspaces.load()["drafts"] if x["id"] == d["id"])
    check("черновик отмечен отправленным", d2["status"] == "sent")
    r = say("Приложи файл C:/нет/такого.pdf к письму 999")
    check("голос: «Приложи файл … к письму N»", core.LAST_ACTION.get("skill") == "jarvis3.attach" and "нет" in r.lower(), r)


# ------------------------------------------------------------------------------------------------------------------
def t_budget_schedule():
    import autonomy as au
    cost = {"v": 0.0}

    @au.tool("test.spend", "R0", retries=0)
    def spend(args, wf):
        cost["v"] += 0.10
        return True, "потратил 10 центов", {}

    with mock.patch.object(au, "_cost_now", lambda: cost["v"]):
        wf = au.create("дорогой", [{"tool": "test.spend", "text": "a"}, {"tool": "test.spend", "text": "b"}], budget_usd=0.05)
        au.tick(wf)
    wf = au.find("дорогой")
    check("лимит денег: после превышения следующий шаг не запускается, ждёт владельца",
          wf["status"] == "waiting_user" and wf["steps"][1]["status"] == "waiting" and "лимит" in wf["steps"][1]["result"]
          and abs(wf["spent_usd"] - 0.10) < 1e-6, (wf["status"], wf["steps"][1], wf["spent_usd"]))

    @au.tool("test.noop", "R0", retries=0)
    def noop(args, wf):
        return True, "ок", {}

    au.create("позже", [{"tool": "test.noop", "text": "x"}], auto=True, start_at="2999-01-01T09:00")
    au.create("уже пора", [{"tool": "test.noop", "text": "y"}], auto=True, start_at="2000-01-01T09:00")
    au.run_due()
    check("расписание: раньше start_at фон не запускает, после — запускает",
          au.find("позже")["status"] == "ready" and au.find("уже пора")["status"] == "done")
    au.create("ежедневный", [{"tool": "test.noop", "text": "z"}], auto=True, repeat_h=24)
    au.run_due()
    au.run_due()
    w = au.find("ежедневный")
    check("повтор: после «готово» шаги снова в очереди, следующий запуск через сутки",
          w["status"] == "ready" and w["steps"][0]["status"] == "todo" and w["start_at"] > core.now().isoformat()[:16], w)


def t_goal_voice():
    import autonomy as au
    goal_mod = sys.modules["jarvis_plugin_jarvis3_skills"]
    g, o = goal_mod.goal_options("следить за ценами на ноутбук, каждый день в 9, лимит 2 доллара")
    check("цель: лимит, повтор и время понимаются", g == "следить за ценами на ноутбук" and o["budget_usd"] == 2
          and o["repeat_h"] == 24 and o["start_at"][11:16] == "09:00", (g, o))
    with mock.patch.object(au, "plan", lambda goal: ["Мои проекты"]):
        r = say("Займись целью: разобрать проекты, лимит 1 доллар")
        check("голос: план и условия перед «да»", "лимит на ИИ $1" in r and "Да или нет" in r, r)
        say("да")
    wf = au.find("разобрать проекты")
    check("после «да» процесс с лимитом создан", wf and wf["budget_usd"] == 1.0 and wf["auto"], wf)


# ------------------------------------------------------------------------------------------------------------------
def t_finance():
    fc = sys.modules["jarvis_plugin_finance_calc"]
    check("формулы: окупаемость, ROI, сложный процент, аннуитет",
          fc.payback(500000, 40000) == 12.5 and fc.roi(100, 150) == 0.5
          and round(fc.compound(100000, 0.12, 5)) == 181670 and round(fc.annuity(1_000_000, 0.20, 3)) == 37164)
    check("числа «500 тысяч», «1,5 млн»", fc.num("500", "тысяч") == 500000 and fc.num("1,5", "млн") == 1_500_000)
    for phrase, sk, want in [("Посчитай окупаемость: вложение 500 тысяч, прибыль 40 тысяч в месяц", "finance.payback", "12.5"),
                             ("Посчитай ROI: вложил 100 тысяч, получил 150 тысяч", "finance.roi", "50.0%"),
                             ("Сложный процент: 100 тысяч под 12% на 5 лет", "finance.compound", "181 670"),
                             ("Кредит 1 млн под 20% на 3 года", "finance.loan", "37 164")]:
        r = say(phrase)
        check(f"«{phrase[:40]}…» → {want}", core.LAST_ACTION.get("skill") == sk and want in r and "не финансовый совет" in r,
              f"{core.LAST_ACTION.get('skill')}: {r}")


def t_memory():
    import memory_layer as ml
    h = ml.MemoryRecord("habit:x", "procedure", "привычка: «музыку» (3 раза)", "замечено по истории", confidence=0.45)
    f = ml.MemoryRecord("fact:1", "fact", "я работаю программистом", "сказал владелец («запомни факт»)", confidence=1.0)
    check("вывод Джарвиса помечен «предположение», слова владельца — нет",
          "предположение" in ml.describe(h) and "предположение" not in ml.describe(f))


# ------------------------------------------------------------------------------------------------------------------
def t_models():
    import proactive as pa
    lists = {"groq": ["llama-a", "llama-b"], "gemini": ["gemini-x"]}
    with mock.patch.object(pa, "LIST_MODELS", lambda n: list(lists.get(n, []))):
        st = pa._load()
        check("первый раз только запоминает список", pa.check_models(st) == [] and st["models"]["groq"] == ["llama-a", "llama-b"])
        check("второй раз в те же сутки сеть не трогает", pa.check_models(st) == [])
        st["models_at"] = "2000-01-01T00:00:00"
        lists["groq"].append("llama-new")
        found = pa.check_models(st)
        check("новая модель замечена", found == ["groq: llama-new"], found)
        pa._save(st)
    ev = pa.src_ai_models()
    check("событие «новые ИИ-модели» в сводке (важность 45 — без голоса)", ev and ev[0].importance == 45 and "llama-new" in ev[0].title)


def t_homework_submit():
    import approvals as ap
    import homework as hw
    folder = hw._root() / "abc123"
    folder.mkdir(parents=True, exist_ok=True)
    doc = folder / "answer.docx"
    doc.write_bytes(b"docx")
    import json
    (folder / "meta.json").write_text(json.dumps({"id": "abc123", "title": "Алгебра №5", "files": [str(folder / "answer.md"), str(doc)],
                                                  "from": "Google Classroom", "link": "https://classroom.google.com/c/1/a/2",
                                                  "due": "2026-12-20", "text": "готово", "ok": True}), encoding="utf-8")
    a = hw.request_submit("abc123")
    prev = ap.show(a["n"])
    check("превью сдачи честно говорит, что последний клик — ваш", "Сдать" in prev and "вам" in prev, prev)
    opened = []
    with mock.patch.object(hw, "OPEN_URL", opened.append), mock.patch.object(hw, "OPEN_FOLDER", opened.append):
        ok, text = ap.approve(a["n"])
    check("одобрение: открыта страница задания и файл, «сам НЕ сдал»",
          ok and opened == ["https://classroom.google.com/c/1/a/2", str(doc)] and "НЕ сдал" in text, (opened, text))


# ------------------------------------------------------------------------------------------------------------------
def t_center():
    import approvals as ap
    import autonomy as au
    ce = sys.modules["jarvis_plugin_center_api"]
    routes = {(m, p) for m, p, _ in core.API_ROUTES}
    check("адреса раздела «Центр» есть", {("GET", "/api/j3/center"), ("POST", "/api/j3/approval"), ("POST", "/api/j3/workflow"),
                                          ("POST", "/api/j3/homework"), ("POST", "/api/j3/attach"), ("POST", "/api/j3/report")} <= routes)
    ran = []
    ap.EXECUTORS["test.ui"] = lambda p: (ran.append(1), (True, "сделано"))[1]
    a = ap.request("test.ui", "из окна", {"Текст": "т"}, {})
    c = ce.center()
    check("центр: ждущее одобрение с превью и счётчиком", any(x["n"] == a["n"] and x["preview"]["Текст"] == "т" for x in c["approvals"])
          and c["waiting"] >= 1)
    ga = sys.modules.get("gemini_agent")
    if ga is not None:
        with mock.patch.dict(ga.INSIDE, {"on": True}):
            ok, text = ce.approval_action(a["n"], "approve")
        check("из окна агент сам себе не одобряет", not ok and not ran and "владелец" in text, text)
    ok, text = ce.approval_action(a["n"], "approve")
    check("владелец одобряет из окна (превью было рядом с кнопкой)", ok and ran == [1], text)
    ok, text = ce.approval_action(a["n"], "approve")
    check("повторно из окна не выполняется", not ok and ran == [1])
    b = ap.request("test.ui", "отклонить", {}, {})
    check("отклонить из окна", ce.approval_action(b["n"], "reject")[0] and ap.get(b["n"])["status"] == "rejected")

    @au.tool("test.ui_step", "R0", retries=0)
    def step(args, wf):
        return True, "ок", {}
    wf = au.create("из окна", [{"tool": "test.ui_step", "text": "a"}])
    check("процесс: пауза из окна", ce.workflow_action(wf["id"], "pause")[0] and au.find("из окна")["status"] == "paused")
    ok, text = ce.workflow_action(wf["id"], "run")
    check("процесс: «Сделать шаг» из окна продолжает и доводит", ok and au.find("из окна")["status"] == "done", text)
    view = next(w for w in ce.center()["workflows"] if w["id"] == wf["id"])
    check("в окне видны шаги, проверка и состояние", view["steps"][0]["status"] == "done" and view["state"] == "COMPLETED")
    html = (ROOT / "web/v2/index.html").read_text(encoding="utf-8")
    js = (ROOT / "web/v2/v2.js").read_text(encoding="utf-8")
    check("в окне есть кнопка «Центр» и плитка «Ждёт вас»", 'data-open="center"' in html and 'id="wCenter"' in html)
    check("окно рисует одобрения, процессы, важное, домашку, журнал",
          all(x in js for x in ("pCenter", "/api/j3/center", "/api/j3/approval", "/api/j3/workflow", "data-attach", '"Журнал"')))


def t_misc():
    qg = sys.modules.get("jarvis_plugin_quiet_games")
    check("«Ножницы» и просмотр фото на весь экран — не игра", qg and {"snippingtool.exe", "screenclippinghost.exe",
                                                                        "photos.exe"} <= qg.NOT_GAMES)
    sh = (ROOT / "install.sh").read_text(encoding="utf-8")
    check("установщик для macOS/Linux есть и честно помечен как непроверенный", "не проверялось" in sh)


if __name__ == "__main__":
    sys.exit(main())
