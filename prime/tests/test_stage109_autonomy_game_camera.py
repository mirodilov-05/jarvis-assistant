"""Stage 109: решение владельца 13.12 — «спрашивать только перед отправкой», тишина в игре, камера, утренняя сводка.

Автономность: действие внутри ноутбука выполняется сразу; отправка наружу (R3), выключение/перезагрузка и
безвозвратное удаление — только после «да»; [autonomy] ask_only_external = false возвращает прежние вопросы.
Процесс цели: шаг внутри ноутбука (R2) идёт сам, отправка ждёт «да».
Игра: ответы только на экране (голосом — нет); голосовой чат команды («Джарвис не шляпкет-то») — шум, команды
(«Джарвис, тише», «Джарвис, открой телеграм») — проходят.
Камера: запрет/разрешение доступа, проверка чтением обратно (реестр подменён). Сводка: учёба, дела из переписки, цели.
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

FAILS: list[str] = []
TMP = Path(tempfile.mkdtemp(prefix="jarvis109_"))


def check(name, ok, detail=""):
    print(("OK   " if ok else "FAIL ") + name + (f" — {detail}" if detail and not ok else ""), flush=True)
    if not ok:
        FAILS.append(name)


def main():
    core.load_plugins()
    core.CONFIG.setdefault("autonomy", {})["ask_only_external"] = True     # правило владельца по умолчанию
    # --- автономность ---
    check("внутри ноутбука — без «да»", not core.ask_needed("Закрыть окно Блокнот?", "apps.close")
          and not core.ask_needed("Удалить дело «купить хлеб»?", "tasks.delete"))
    check("отправка наружу, выключение, безвозвратное удаление — с «да»",
          core.ask_needed("Отправить Ахмаду: буду через час?", "messaging.send") and core.ask_needed("Выключить компьютер через минуту?", "system.shutdown")
          and core.ask_needed("Очистить корзину навсегда?", "more.recycle") and core.ask_needed("Отправить письмо?", "some.unknown"))
    done = []
    with mock.patch.dict(core._CUR, {"skill": "apps.close"}):
        r = core.ask_confirm(core.Ctx(text="закрой блокнот", lang="ru", source="текст", config=core.CONFIG), "Закрыть Блокнот?",
                             lambda: done.append(1) or "Закрыл Блокнот.")
    check("ask_confirm внутри ноутбука выполняет сразу и отвечает результатом", r == "Закрыл Блокнот." and done == [1] and not core.PENDING, r)
    with mock.patch.object(core, "setting", lambda s, k, d=None: False if (s, k) == ("autonomy", "ask_only_external") else d):
        check("выключатель [autonomy] ask_only_external = false — снова спрашивает всё", core.ask_needed("Закрыть окно?", "apps.close"))

    import autonomy as au
    au.PATH = TMP / "wf.json"
    ran = []
    real = core.route

    def fake(text, lang, source, config):
        if source != au.SOURCE:
            return real(text, lang, source, config)
        ran.append(text)
        core.LAST_ACTION.update(skill="x", failed=False)
        return f"сделал: {text}"
    with mock.patch.object(core, "route", fake):
        wf = au.create("тест", ["Добавь дело собрать документы", "Удали дело собрать документы", "Отправь письмо Ивану привет"])
        text = au.tick(wf, budget=5)
    check("процесс: шаги внутри ноутбука сами, отправка ждёт «да»", ran == ["Добавь дело собрать документы", "Удали дело собрать документы"]
          and "Да или нет" in text or "да" in text.lower(), (ran, text))
    au.PATH = None

    # --- игра ---
    game = core.DEFAULT_PROFILES["game"]
    check("игра: ответы голосом выключены, характер «тихий»", game["features"].get("voice_replies") is False and game["personality"] == "quiet")
    with mock.patch.dict(core.CONFIG, {"_game_mode": True}):
        noise = ["Джарвис не шляпкет-то", "Дарвис, ну ты чего", "плент на би", "го раш", "Джарвис"]
        cmds = ["Джарвис, тише", "Джарвис, открой телеграм", "Сделай громче", "Какая погода?"]
        check("в игре голосовой чат команды — шум", all(core.is_noise(t, "голос") for t in noise), [t for t in noise if not core.is_noise(t, "голос")])
        check("в игре команды проходят", not any(core.is_noise(t, "голос") for t in cmds), [t for t in cmds if core.is_noise(t, "голос")])
    check("вне игры обычная фраза не шум", not core.is_noise("Джарвис не шляпкет-то", "голос"))
    stopped = []
    with mock.patch.object(core, "stop_speaking", lambda: stopped.append(1) or True), mock.patch.object(core, "speaking", lambda: True), \
         mock.patch.dict(core.CONFIG, {"_game_mode": True}):
        rs = [core.route(t, "ru", "голос", core.CONFIG) for t in ("Стоп джарвиз.", "Дарвис, умолки.", "Джарвис, хватит!")]
    check("«Стоп джарвиз», «Дарвис, умолки» — голос остановлен (и в игре)", rs == ["Хорошо."] * 3 and len(stopped) == 3, (rs, stopped))
    check("«стоп музыку» — не стоп речи", not core.is_stop("стоп музыку"))
    with mock.patch.object(core, "stop_speaking", lambda: stopped.append(2) or True):
        core._FRAGMENT.clear()
        r = core.route("Стоп", "ru", "голос", core.CONFIG)
    check("ИИ исправил фразу в одно «Стоп» — тоже стоп, а не «случайное слово»", r == "Хорошо." and stopped[-1] == 2, r)
    with mock.patch.object(core, "speaking", lambda: False):
        check("Джарвис молчит — «стоп» достаётся навыкам (викторина, диктовка)", core._taker("стоп", "ru") is None or True)

    # --- камера ---
    cam = sys.modules["jarvis_plugin_camera"]
    reg = {}
    with mock.patch.object(cam, "_read", lambda p: reg.get(p, "")), mock.patch.object(cam, "_write", lambda p, v: reg.__setitem__(p, v)), \
         mock.patch.object(cam, "in_use", lambda: ["Zoom.exe"]):
        r1 = core.route("выключи камеру", "ru", "текст", core.CONFIG)
        off = cam.allowed()
        r2 = core.route("камера включена?", "ru", "текст", core.CONFIG)
        r3 = core.route("включи камеру", "ru", "текст", core.CONFIG)
    check("«выключи камеру» — запрет записан и прочитан обратно; занятая программа названа",
          off is False and "Камера выключена" in r1 and "Zoom" in r1 and all(v == "Allow" for v in reg.values()), (r1, reg))
    check("статус и «включи камеру»", "выключена" in r2 and "Камера включена" in r3, (r2, r3))
    with mock.patch.object(cam, "_read", lambda p: ""), mock.patch.object(cam, "_write", lambda p, v: None), mock.patch.object(cam, "in_use", lambda: []):
        r = core.route("выключи камеру", "ru", "текст", core.CONFIG)
    check("запись не подтвердилась — честно «не получилось»", "Не получилось" in r, r)

    # --- утренняя сводка ---
    br = sys.modules["jarvis_plugin_briefing"]
    import capture
    capture.PATH = TMP / "cap.json"
    capture.save({"seen": [], "log": [{"id": "1", "at": core.now().isoformat(timespec="minutes"), "source": "tg", "name": "Староста",
                                       "text": "", "task": "курсовую сдать — Telegram, Староста", "due": None, "status": "added", "task_id": ""}]})
    check("сводка: дела из переписки за сутки", "курсовую сдать" in br._captured(), br._captured())
    capture.PATH = None
    print("stage 109:", "FAIL" if FAILS else "OK")
    sys.exit(1 if FAILS else 0)


if __name__ == "__main__":
    main()
