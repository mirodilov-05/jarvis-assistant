"""Stage 90 (Jarvis 2.0, фаза 13): автономный процесс — план, безопасные шаги сам, рискованные после «да»,
«ваш шаг» ждёт владельца, провал → пересмотр, R4 никогда, переживает перезапуск, план от оркестратора после «да».

Выполнение шагов подменено (core.route внутри autonomy._run), классификация риска — настоящая (паспорта навыков).
"""
import sys
import tempfile
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "prime" / "tests"))

import skill_sweep  # noqa: E402,F401
import core  # noqa: E402
import autonomy as au  # noqa: E402
import orchestrator as orch  # noqa: E402
from orchestrator import providers as pv  # noqa: E402

FAILS: list[str] = []
TMP = Path(tempfile.mkdtemp(prefix="jarvis90_"))
RAN: list[str] = []
FAIL_ON: set[str] = set()


def check(name, ok, detail=""):
    print(("OK   " if ok else "FAIL ") + name + (f" — {detail}" if detail and not ok else ""), flush=True)
    if not ok:
        FAILS.append(name)


real_route = core.route


def fake_route(text, lang, source, config):
    if source != au.SOURCE:
        return real_route(text, lang, source, config)
    RAN.append(text)
    core.LAST_ACTION.update(skill="x", failed=text in FAIL_ON)
    return "не вышло" if text in FAIL_ON else f"сделал: {text}"


def say(text):
    return real_route(text, "ru", "текст", core.CONFIG)


def main():
    au.PATH = TMP / "workflows.json"
    with mock.patch.object(core, "route", fake_route):
        r = say("Новый процесс переезд: Мои проекты; Добавь дело собрать документы; Отправь письмо Ивану привет; "
                "Абракадабра фывапролд; Какие модели подключены")
        check("процесс создан из 5 шагов", "5 шагов" in r, r)
        r = say("Запусти процесс переезд")
        check("безопасные шаги — сам, рискованный (отправка) ждёт «да»",
              RAN == ["Мои проекты", "Добавь дело собрать документы"] and "Отправь письмо Ивану привет" in r
              and "Да или нет" in r and core.PENDING, (RAN, r))
        r = say("нет")
        check("«нет» → отправка не выполнена", "Отправь письмо Ивану привет" not in RAN, r)
        check("статус: ждёт «да»", "ждёт вашего «да»" in say("Статус процессов"))
        r = say("Продолжи процесс переезд")
        r = say("да")
        check("«да» → выполнен ровно рискованный шаг, затем «ваш шаг»",
              RAN[-1] == "Отправь письмо Ивану привет" and "сам сделать не могу" in r and "Абракадабра" in r, (RAN, r))
        check("«да» не распространяется дальше одного шага", RAN.count("Отправь письмо Ивану привет") == 1)
        r = say("В процессе переезд шаг сделан")
        check("владелец сделал свой шаг → последний шаг выполнен, процесс завершён",
              RAN[-1] == "Какие модели подключены" and "Всё выполнено" in r, (RAN, r))
        check("статус: завершён", "завершён" in say("Статус процессов"))

        # провал и пересмотр
        FAIL_ON.add("Добавь дело позвонить в банк")
        say("Новый процесс банк: Добавь дело позвонить в банк; Мои проекты")
        RAN.clear()
        r = say("Запусти процесс банк")
        check("провал шага → пересмотр, следующий шаг не запускается",
              RAN == ["Добавь дело позвонить в банк"] and "Нужен пересмотр" in r, (RAN, r))
        r = say("Продолжи процесс банк")
        check("повторный запуск без решения не гоняет шаг снова", RAN == ["Добавь дело позвонить в банк"] and "пересмотр" in r, r)
        r = say("Пропусти шаг в процессе банк")
        check("пропуск провального шага → идёт дальше", RAN[-1] == "Мои проекты" and "Всё выполнено" in r, (RAN, r))

        # R4 никогда
        with mock.patch.object(au, "classify", lambda s: ("R4", "danger.format") if "формат" in s else ("R0", "x")):
            wf = au.create("опасный", ["Отформатируй диск C", "Мои проекты"])
            RAN.clear()
            r = au.tick(wf)
            check("R4 не выполняется ни при каком «да»", not RAN and "запрещённое действие" in r, r)
            r = au.tick(au.find("опасный"), approved=True)
            check("и с approved=True тоже", not RAN, r)

        # лимит шагов за один запуск
        wf = au.create("длинный", ["Мои проекты"] * 5)
        RAN.clear()
        au.tick(wf)
        check(f"за один запуск не больше {au.MAX_STEPS} шагов", len(RAN) == au.MAX_STEPS, RAN)

        # переживает перезапуск: всё в файле
        saved = au.load()
        check("процессы сохранены в файл со статусами и журналом",
              any(w["title"] == "переезд" and w["status"] == "done" and len(w["log"]) >= 5 for w in saved))
        r = say("Останови процесс длинный")
        check("остановка процесса", "остановлен" in r and au.find("длинный")["status"] == "stopped", r)

        # план от оркестратора
        class P(pv.Provider):
            name = "anthropic"

            def __init__(self):
                self.model = "m"

            def has_key(self):
                return True

            def complete(self, system, messages, max_tokens=2000):
                return pv.Reply("anthropic", "m", "1. Мои проекты\n2. Добавь дело повторить алгоритмы\n3. Какие модели подключены", 10, 10, 0.0, 1)
        orch.use({"anthropic": P(), **{k: type("N", (pv.Provider,), {"name": k, "has_key": lambda self: False,
                                                                       "__init__": lambda self: None})() for k in ("openai", "gemini", "deepseek", "groq")}})
        orch.LEDGER_PATH = TMP / "orch.db"
        r = say("Спланируй процесс подготовка к собеседованию")
        check("план от ИИ показывается и ждёт «да»", "1. Мои проекты" in r and "Да или нет" in r and not au.find("подготовка к собеседованию"), r)
        say("да")
        check("после «да» процесс сохранён", au.find("подготовка к собеседованию") is not None)
        orch.use({k: type("N", (pv.Provider,), {"name": k, "has_key": lambda self: False, "__init__": lambda self: None})()
                  for k in pv.SPEC})
        r = say("Спланируй процесс что-то ещё")
        check("без моделей — честно, без выдуманного плана", "не смог" in r, r)
        orch.use(None)
    au.PATH = None
    print("stage 90:", "OK" if not FAILS else f"FAIL ({len(FAILS)}): {FAILS}")
    return 1 if FAILS else 0


if __name__ == "__main__":
    sys.exit(main())
