"""Stage 64: ошибки из настоящей истории голосовых команд (data/history.jsonl, 25.11–07.12.2026) исправлены.

Каждая фраза — дословно то, что сказал владелец (или распознал Whisper), и то, что было не так. Всё идёт через настоящий
core.route внутри песочницы skill_sweep: клавиатура, процессы, сеть, окна, запись файлов — подменены. Телевизор не
трогается: команды ему записываются, а не отправляются.
"""
import sys
import time
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "prime" / "tests"))

import skill_sweep  # noqa: E402,F401 — песочница ставится при импорте, до загрузки плагинов
import core  # noqa: E402
import agent  # noqa: E402

FAILS: list[str] = []


def check(name, ok, detail=""):
    print(("OK   " if ok else "FAIL ") + name + (f" — {detail}" if detail and not ok else ""), flush=True)
    if not ok:
        FAILS.append(name)


def say(phrase, keep=False):
    if not keep:
        core.PENDING.clear()
    core.LAST_ACTION.clear()
    r = core.route(phrase, "ru", "голос", core.CONFIG)
    return r or "", core.LAST_ACTION.get("skill", "")


def mod(name):
    return sys.modules[f"jarvis_plugin_{name}"]


def main():
    apps = mod("apps")
    # --- несколько программ одной фразой ---------------------------------------------------------------------
    idx = {"iscsi initiator": "iscsicpl.exe", "counter-strike 2": "steam://rungameid/730", "discord": "discord.lnk",
           "faceit": "faceit.lnk", "faceit anti-cheat": "faceitac.lnk", "telegram desktop": "tg.lnk", "claude": "claude.lnk"}
    started = []
    with mock.patch.object(apps, "app_index", lambda: idx), \
            mock.patch.object(sys.modules["jarvis_plugin_appfinder"], "find", lambda name, use_brain=True: None), \
            mock.patch("os.startfile", lambda p, *a, **k: started.append(p)):
        r, sk = say("Запусти Faceit Anticheat, Discord, CS, Faceit.")
        check("«Запусти Faceit Anticheat, Discord, CS, Faceit» (6 слов) — все четыре, а не одна",
              sk == "apps.open" and started == ["faceitac.lnk", "discord.lnk", "steam://rungameid/730", "faceit.lnk"], f"{sk} {started} {r}")
        started.clear()
        r, sk = say("Открой CS, Discord, Faceit, Faceunchit.")
        check("«CS» — Counter-Strike 2, а не «iSCSI initiator»", "iscsicpl.exe" not in started and started[0] == "steam://rungameid/730",
              f"{started} {r}")
        started.clear()
        r, sk = say("Открой-ка, Esik.")
        check("«Открой-ка, Esik» — «ка» не программа", "«открой ка»" not in r and "«ка»" not in r and r.count("Не нашёл") == 1, r)
        r, sk = say("Открой, Джарльф.")
        check("«Открой, Джарльф» — «открой» не программа", "«открой»" not in r and r.count("Не нашёл") == 1, r)
        started.clear()
        r, sk = say("Открой T Telegram.")
        check("«Открой T Telegram» — лишняя буква от распознавания", started == ["tg.lnk"], f"{started} {r}")
        check("find_app: короткое имя не ищется внутри другого слова",
              apps.find_app("cs")[0] == "counter-strike 2" and apps.find_app("si") is None, str(apps.find_app("si")))
    killed = []
    with mock.patch.object(apps, "_processes", lambda: ["discord.exe", "claude.exe", "browser.exe"]), \
            mock.patch.object(sys.modules["jarvis_plugin_appfinder"], "find_running", lambda name: None), \
            mock.patch.object(apps.subprocess, "run", lambda args, **k: killed.append(args[-1])):
        r, sk = say("Закрой Discord, Cloud, Anticheat, Faceit.")
        check("«Закрой Discord, Cloud, Anticheat, Faceit» — каждую, честно про незапущенные",
              sk == "apps.close" and killed == ["discord.exe", "claude.exe"] and "Discord" in r and "Claude" in r and "не запущен" in r,
              f"{killed} {r}")
        killed.clear()
        r, sk = say("Закрой Яндекс.")
        check("«Закрой Яндекс» — «Закрываю Яндекс Браузер», а не «browser.exe»", killed == ["browser.exe"] and "Яндекс Браузер" in r
              and "browser.exe" not in r, r)
    check("перечень программ — не «длинная фраза»", core._is_list_cmd("Запусти Faceit Anticheat, Discord, CS, Faceit.")
          and not core._is_list_cmd("Открой мне пожалуйста то что я вчера смотрел в браузере"))
    # --- цепочки ----------------------------------------------------------------------------------------------
    check("«Открой Яндекс и потом Яндекс Музыку и поставь…» — две команды, глагол переходит",
          agent.split_chain("Открой Яндекс и потом Яндекс Музыку и поставь какую-нибудь музыку для учебы.")
          == ["Открой Яндекс", "Открой Яндекс Музыку и поставь какую-нибудь музыку для учебы"],
          str(agent.split_chain("Открой Яндекс и потом Яндекс Музыку и поставь какую-нибудь музыку для учебы.")))
    check("«Открой телеграм, потом дискорд, потом стим» — три", agent.split_chain("Открой телеграм, потом дискорд, потом стим")
          == ["Открой телеграм", "Открой дискорд", "Открой стим"])
    check("«Напомни потом купить хлеб» — одна команда", agent.split_chain("Напомни потом купить хлеб") == ["Напомни потом купить хлеб"])
    check("«Запомни команду …: … и потом …» — не режется",
          len(agent.split_chain("Запомни команду утро: открой ютуб и потом включи музыку")) == 1)
    music = mod("music")
    with mock.patch.object(music, "_yandex_play", lambda url, label: None):
        r, sk = say("Открой Яндекс и потом Яндекс Музыку и поставь какую-нибудь музыку для учебы.")
        check("…и музыка для учёбы реально ставится", "для учебы" in r and r.startswith("Открываю"), r)
        # --- музыка -------------------------------------------------------------------------------------------
        r, sk = say("Поставь какую-нибудь музыку приятную.")
        check("«музыку приятную» — подборка, а не поиск слова «приятную»", "приятная" in r and "Включаю в Яндекс Музыке: приятную." != r, r)
        say("Яндекс Музыка.")
        r, sk = say("Стоп музыка.")
        check("«Стоп музыка» на вопрос «Что включить?» — отказ, а не трек «стоп музыка»", sk == "music.choice" and "без музыки" in r, f"{sk} {r}")
    tvm = mod("tv_media")
    sent = []
    with mock.patch.object(music, "_playing", lambda: False), mock.patch.object(tvm, "_prime", lambda t: sent.append(t) or "Готово."):
        tvm.LAST["at"] = time.time() - 600
        r, sk = say("Стоп музыка.")
        check("«Стоп музыка», когда музыку недавно поставили на телевизор — пауза там", sent == ["пауза телевизор"] and "телевизор" in r,
              f"{sent} {r}")
        tvm.LAST["at"] = 0.0
        sent.clear()
        r, sk = say("Стоп музыка.")
        check("телевизор давно не трогали — честно «ничего не играет», телевизор не трогает", sent == [] and "ничего не играет" in r, r)
    ptv = mod("prime_tv")
    with mock.patch.object(ptv, "ask_prime", lambda t: sent.append(t) or "Готово."):
        sent.clear()
        with mock.patch.object(next(s for s in core.SKILLS if s.name == "llm.chat"), "handler", lambda ctx: "МОЗГ"):
            r, sk = say("Почему телевизор так долго включается? Причина.")
        check("«Почему телевизор так долго включается?» — вопрос мозгу, а не кнопка пульта", sent == [] and sk != "prime.tv", f"{sk} {r}")
        r, sk = say("Можешь скачать на телевизор Яндекс Музыку.")
        check("«Скачай на телевизор…» — честно, что не умеет, без команды телевизору", sent == [] and "не умею" in r, r)
        r, sk = say("Поставь музыку в Youtube на телевизоре")
        check("музыка через телевизор запоминается для «стоп музыка»", time.time() - tvm.LAST["at"] < 5, str(tvm.LAST))
    tvm.LAST["at"] = 0.0
    # --- вкладки и папки ---------------------------------------------------------------------------------------
    ev = mod("everyday")
    with mock.patch.object(ev, "tabs", lambda action, count=1: f"TAB {action}"):
        r, sk = say("Открой вкладку.")
        check("«Открой вкладку» — новая вкладка, а не программа «вкладку»", sk == "everyday.tabs" and r == "TAB new", f"{sk} {r}")
        r, sk = say("Открой последнюю вкладку")
        check("«Открой последнюю вкладку» — по-прежнему вернуть закрытую", r == "TAB reopen", r)
    ac = mod("app_control")
    opened = []
    with mock.patch.object(ac, "press_named", lambda q, kinds=None: f"В окне «Яндекс» не нашёл «{q}»."), \
            mock.patch("os.startfile", lambda p, *a, **k: opened.append(p)):
        r, sk = say("Открой вкладку Github в Яндекс.")
        check("«Открой вкладку Github в Яндекс» — такой вкладки нет: открыть сайт", opened == ["https://github.com"] and "github" in r.lower(),
              f"{opened} {r}")
    b3 = mod("daily_batch3")
    pics = b3.FOLDERS["фото"]
    check("папки берутся из настроек Windows (у владельца — в OneDrive)", pics.exists() and b3.FOLDERS["документы"].exists(), str(pics))
    with mock.patch("os.startfile", lambda p, *a, **k: opened.append(p)):
        opened.clear()
        r, sk = say("Открой мои фото.")
        check("«Открой мои фото» — открывает, а не «Папки нет»", opened == [str(pics)], f"{opened} {r}")
        opened.clear()
        r, sk = say("Открой скриншоты.")
        check("«Открой скриншоты» — папка скриншотов", sk == "batch3.folder" and opened and "Screenshots" in opened[0], f"{opened} {r}")
    # --- «слышишь?», голос, выключение, погода ------------------------------------------------------------------
    r, sk = say("Слышишь?")
    check("«Слышишь?» — отвечает, а не молчит", sk == "everyday.here" and r, r)
    saved = {}
    with mock.patch.object(core, "save_setting", lambda s, k, v: saved.__setitem__(k, v)), \
            mock.patch.dict(core.CONFIG.setdefault("voice", {}), {"tts_engine_ru": "edge", "edge_voice_ru": "ru-RU-DmitryNeural"}):
        r, sk = say("Измени свой голос на Руслан Дмитрий.")
        check("«Измени свой голос на Руслан Дмитрий» — Руслан (первый названный), офлайн-движок",
              sk == "voice.set" and saved == {"tts_engine_ru": "piper", "piper_voice_ru": "ruslan"} and "Русланом" in r, f"{saved} {r}")
        saved.clear()
        r, sk = say("Поменяй свой голос.")
        check("«Поменяй свой голос» — следующий голос, а не «изменить нельзя»", sk == "voice.set" and saved and "Готово" in r, f"{saved} {r}")
        r, sk = say("Какие есть голоса?")
        check("«Какие есть голоса» — список и какой сейчас", "Дмитрием" in r and "Руслан" in r, r)
    runs = []
    sysmod = mod("system")
    with mock.patch.object(sysmod.subprocess, "run", lambda args, **k: runs.append(args)):
        say("Выключи ноутбук.")
        r, sk = say("Сразу выключи.", keep=True)
        check("«Сразу выключи» на «Выключить через минуту?» — выключает через 10 с, без повторного вопроса",
              runs == [["shutdown", "/s", "/t", "10"]] and "10 секунд" in r, f"{runs} {r}")
        runs.clear()
        say("Выключи ноутбук.")
        say("Спасибо.", keep=True)
        r, sk = say("Да.", keep=True)
        check("«Спасибо» между вопросом и «да» не сбивает вопрос", runs == [["shutdown", "/s", "/t", "60"]], f"{runs} {r}")
        runs.clear()
        say("Выключи ноутбук.")
        r, sk = say("Нет, не сейчас.", keep=True)
        check("«Нет, не сейчас» — отмена, не выключение", runs == [] and "отменил" in r.lower(), f"{runs} {r}")
    w = mod("weather")
    geo = {"Tashkent": (41.3, 69.2, "Ташкент"), "Ташкент": (41.3, 69.2, "Ташкент")}
    fc = {"current": {"temperature_2m": 2.2, "weather_code": 3},
          "daily": {"temperature_2m_max": [0, 2], "temperature_2m_min": [0, -1], "weather_code": [0, 71]}}
    with mock.patch.object(w, "_geocode", lambda c, lang="ru": geo.get(c)), mock.patch.object(w, "_forecast", lambda a, b: fc):
        r, sk = say("Какая сегодня погода втошнить.")
        check("«погода втошнить» — погода дома с пометкой, а не «Не нашёл город тошнить»", "Ташкент" in r and "не нашёл" in r.lower(), r)
        check("«2 градуса», а не «2 градусов»", "2 градуса," in r, r)
    print("\nИТОГ:", "всё прошло" if not FAILS else f"провалов: {len(FAILS)}", flush=True)
    skill_sweep.REAL_EXIT(1 if FAILS else 0)


if __name__ == "__main__":
    main()
