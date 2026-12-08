"""Топ-150 команд Джарвиса: каждая фраза идёт настоящим core.route в песочнице.

Песочница — та же, что у прогона всех навыков (skill_sweep: ни клавиш, ни процессов, ни сети, ни записи вне
временной папки). Ядро Nova включено с поддельной Windows (FakePorts из стадии 59), как у живого Джарвиса.

Для каждой фразы проверяется: взял её ожидаемый навык (или Nova), ответ — непустой текст без «сырой» ошибки,
не зависло, время ответа. Отчёт — JSON в stdout после метки @@REPORT@@.
"""
import json
import os
import re
import sys
import threading
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import skill_sweep as sw  # noqa: E402  (ставит песочницу при импорте)

import core  # noqa: E402
import test_stage59_nova as s59  # noqa: E402
from nova import pipeline  # noqa: E402

LIMIT = float(os.environ.get("TOP150_LIMIT", "1.5"))      # секунд на ответ в песочнице (без сети)
# в песочнице системные вызовы Windows подменены: диагностика идёт запасным путём через psutil (~3 с);
# у живого Джарвиса — один вызов NtQuerySystemInformation (fastproc.py), ~1,5 с вместе с опросом видеокарты
LIMIT_FOR = {"Что грузит компьютер": 4.0}
# пользователь не должен слышать текст исключений (сеть, WinAPI) и чужой язык
RAW_NET = re.compile(r"HTTPSConnectionPool|Max retries|\[Errno|WinError|Traceback|object has no attribute|NoneType")
UZBEK = re.compile(r"(?<!\w)(?:Sizda|Xayrli|janob|vazifa\w*|Hozir soat|Mana sizning)(?!\w)")


def matches(expect: list[str], got: str) -> bool:
    for e in expect:
        if e == "" and got == "":
            return True
        if e and (got == e or (e.endswith("*") and got.startswith(e[:-1]))):
            return True
    return False


def run(row: dict) -> dict:
    core.PENDING.clear()
    core.LAST_ACTION.clear()
    try:
        core._FRAGMENT.clear()
    except Exception:  # noqa: BLE001
        pass
    box: dict = {}

    def go():
        try:
            box["reply"] = core.route(row["phrase"], "ru", "текст", core.CONFIG)
        except BaseException as e:  # noqa: BLE001
            box["exc"] = f"{type(e).__name__}: {e}"[:300]

    th = threading.Thread(target=go, daemon=True, name="top150")
    t0 = time.monotonic()
    sw.REAL_THREAD_START(th)
    th.join(30)
    secs = round(time.monotonic() - t0, 3)
    got = core.LAST_ACTION.get("skill", "")
    rec = {"n": row["n"], "phrase": row["phrase"], "expect": row["expect"], "got": got, "secs": secs, "status": "ok"}
    reply = box.get("reply")
    if th.is_alive():
        rec["status"] = "hung"
    elif "exc" in box:
        rec["status"], rec["error"] = "exception", box["exc"]
    elif not isinstance(reply, str) or not reply.strip():
        rec["status"], rec["error"] = "empty_reply", repr(reply)[:100]
    elif any(x in reply for x in sw.RAW_ERROR_MARKERS) or reply.startswith("Ошибка в навыке") or RAW_NET.search(reply):
        rec["status"], rec["error"] = "raw_error", reply[:200]
    elif UZBEK.search(reply):
        rec["status"], rec["error"] = "wrong_language", reply[:200]
    elif not matches(row["expect"], got):
        rec["status"] = "wrong_skill"
    elif secs > LIMIT_FOR.get(row["phrase"], LIMIT):
        rec["status"] = "slow"
    rec["reply"] = (reply or "")[:160] if isinstance(reply, str) else ""
    rec["confirm"] = bool(core.PENDING)
    core.PENDING.clear()
    return rec


def main() -> None:
    rows = [json.loads(x) for x in (HERE / "top150.jsonl").read_text(encoding="utf-8").splitlines() if x.strip()]
    s59.env()                       # поддельная Windows для Nova + временный журнал
    import memory                   # как у живого Джарвиса: модель поиска по смыслу прогрета при старте (plugins/notes.py)
    memory.available()
    pipeline.BACKGROUND = lambda fn: None
    core.NOVA_LIVE = True
    core.CONFIG["engine"] = {"enabled": False}
    out = []
    for r in rows:
        out.append(run(r))
        if "langs.set" in r["expect"]:
            # язык ответов переключён на английский: приветствие и сводка не должны уйти в узбекский; затем обратно
            for phrase in ("Привет", "Джарвис, отчёт"):
                extra = run({"n": r["n"], "phrase": phrase, "expect": ["greeting.hello", "briefing.report"]})
                if extra["status"] != "ok":
                    extra["phrase"] += " (после «Переключи на английский»)"
                    out.append(extra)
            core.set_reply_lang("auto")
    core.NOVA_LIVE = False
    if os.environ.get("TOP150_DUMP"):
        with sw.REAL_OPEN(os.environ["TOP150_DUMP"], "w", encoding="utf-8") as f:
            json.dump(out, f, ensure_ascii=False, indent=1)
    sys.stdout.write("\n@@REPORT@@" + json.dumps({"rows": out}, ensure_ascii=False) + "\n")
    sys.stdout.flush()
    sw.REAL_EXIT(0)


if __name__ == "__main__":
    main()
