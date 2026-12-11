"""Stage 83 (Jarvis 2.0, этап 1 в маршруте): core._understand_gate — слой понимания внутри core.route.

Флаг «understanding» выключен по умолчанию; включённый — галлюцинация Whisper → тишина, неясная рискованная команда →
один вопрос; «да» на «Открыть телеграм?» выполняет исправленную фразу через PENDING, голый глагол склеивается с ответом.
Понимание и маршрут подменены: ничего не открывается.
"""
import sys
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "prime" / "tests"))

import skill_sweep  # noqa: E402,F401 — песочница ставится при импорте
import core  # noqa: E402
import understanding  # noqa: E402

FAILS: list[str] = []


def check(name, ok, detail=""):
    print(("OK   " if ok else "FAIL ") + name + (f" — {detail}" if detail and not ok else ""), flush=True)
    if not ok:
        FAILS.append(name)


def und(kind="command", clarify="", asr=(), prog=None):
    return SimpleNamespace(kind=kind, clarify=clarify, asr_reasons=list(asr),
                           entity=lambda k: prog if k == "program" else None)


def gate(text, fake):
    with mock.patch.object(understanding, "understand", lambda *a, **k: fake), \
            mock.patch.object(understanding, "gather_context", lambda: {}), \
            mock.patch.object(understanding, "explain", lambda u: "fake"):
        return core._understand_gate(text, "ru", "голос", core.CONFIG)


def main():
    check("флаг выключен по умолчанию", core._F.get("understanding") is False if hasattr(core, "_F") else
          core.FEATURES["understanding"][2] is False)

    core.PENDING.clear()
    check("ясная команда — понимание не вмешивается", gate("открой телеграм", und()) is None)
    check("шум Whisper — тишина", gate("Продолжение следует", und(kind="noise", asr=["галлюцинация"])) == "")

    prog = SimpleNamespace(raw="телеграмп", suggest="телеграм")
    r = gate("открой телеграмп", und(clarify="Открыть телеграм?", prog=prog))
    check("неясная программа → один вопрос", r == "Открыть телеграм?", r)
    check("вопрос ждёт «да» (PENDING)", bool(core.PENDING.get("action")))
    seen = []
    with mock.patch.object(core, "route", lambda t, *a: (seen.append(t), "Открываю Telegram.")[1]):
        out = core.PENDING["action"]()
    check("«да» выполняет исправленную фразу", seen == ["открой телеграм"] and out == "Открываю Telegram.", (seen, out))
    check("повторный вход не спрашивает снова (флаг перенаправления снят)", not core._rerouting.get("und"))
    core.PENDING.clear()

    core._FRAGMENT.update(text="", at=None)
    r = gate("удали это", und(clarify="Что именно удалить?"))
    check("открытый вопрос без PENDING", r == "Что именно удалить?" and not core.PENDING, r)
    gate("открой что-нибудь", und(clarify="Что открыть?"))
    check("голый глагол ждёт ответа («открой» + «телеграм»)", core._FRAGMENT.get("text") == "открой", core._FRAGMENT)
    core._FRAGMENT.update(text="", at=None)

    with mock.patch.object(understanding, "understand", side_effect=RuntimeError("boom")), \
            mock.patch.object(understanding, "gather_context", lambda: {}), \
            mock.patch.object(understanding, "explain", lambda u: "fake"):
        check("сбой понимания = прежний путь", core._understand_gate("открой x", "ru", "голос", core.CONFIG) is None)

    print("stage 83:", "OK" if not FAILS else f"FAIL ({len(FAILS)}): {FAILS}")
    return 1 if FAILS else 0


if __name__ == "__main__":
    sys.exit(main())
