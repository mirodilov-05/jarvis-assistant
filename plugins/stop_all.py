"""Глобальный «Стоп» (Jarvis 2.0): одно слово останавливает всё, что Джарвис делает сам.

Короткое «стоп / хватит / отмена» перехватывает assistant.py: глушит речь и презентацию. Ядро эту фразу не видит,
но событие «сообщение владельца» приходит раньше перехвата и в голосе, и в тексте. Поэтому плагин подписан на
события и по стоп-слову останавливает:
  • Gemini-агента (gemini_agent.stop: текущий шаг доделывается, следующего нет);
  • очередь задач ядра понимания (intent_engine: task_queue.cancel_all);
  • выученную цепочку («Утро» и т.п., teach.STOP).
Длинная фраза «Останови все задачи» — обычный навык с отчётом, что остановлено.
"""
from __future__ import annotations

import logging
import sys

import core
from core import Ctx, skill

log = logging.getLogger("jarvis.stop_all")

# те же слова, что у перехвата в assistant.py (_STOP_WORDS), — плюс «стой», «прекрати»
STOP_WORDS = {"стоп", "хватит", "замолчи", "тихо", "отмена", "стой", "прекрати", "остановись",
              "toxta", "toxtat", "jim", "bas", "yetarli", "stop"}


def stop_everything() -> dict:
    """Остановить агента, очередь задач и цепочку. -> что именно было остановлено."""
    out = {"agent": False, "queue": 0, "chain": False}
    try:
        import gemini_agent
        out["agent"] = gemini_agent.stop()
    except Exception:  # noqa: BLE001 — «стоп» не должен падать ни при каком сбое
        log.exception("stop: agent")
    try:
        from cognition import intent_engine
        eng = intent_engine._ENGINE
        if eng is not None:
            out["queue"] = eng.stop()
    except Exception:  # noqa: BLE001
        log.exception("stop: task queue")
    try:
        teach = sys.modules.get("jarvis_plugin_teach")
        if teach is not None:
            teach.STOP.set()          # цепочка проверяет флаг перед каждым шагом и сбрасывает его при новом запуске
            out["chain"] = True
    except Exception:  # noqa: BLE001
        log.exception("stop: chain")
    log.info("Глобальный стоп: %s", out)
    return out


def is_stop(text: str, lang: str = "ru") -> bool:
    t = core.normalize(text or "", lang).strip(" .,!")
    return t in STOP_WORDS or t in {"джарвис " + w for w in STOP_WORDS}


def _on_event(ev: dict) -> None:
    if ev.get("type") == "message" and ev.get("role") == "user" and is_stop(ev.get("text", ""), ev.get("lang") or "ru"):
        stop_everything()


# при «перезагрузи плагины» модуль исполняется заново: старый подписчик убираем, чтобы «стоп» не срабатывал дважды
core._listeners[:] = [f for f in core._listeners
                      if not (getattr(f, "__name__", "") == "_on_event" and getattr(f, "__module__", "") == __name__)]
core.subscribe(_on_event)


@skill("system.stop_all", title={"ru": "Остановить все задачи: агента, очередь и цепочку"},
       patterns={"ru": [r"^(?:джарвис )?(?:останови|отмени|прекрати|прерви) (?:все|всё) (?:задачи|дела|действия)$",
                        r"^(?:джарвис )?(?:стоп|хватит),? (?:все|всё|всем) (?:задачи|задачам|дела)$"]},
       examples={"ru": ["Останови все задачи"]}, priority=7)
def stop_all(ctx: Ctx) -> str:
    r = stop_everything()
    done = []
    if r["agent"]:
        done.append("агента")
    if r["queue"]:
        done.append(f"задачи в очереди ({r['queue']})")
    return "Остановил " + ", ".join(done) + "." if done else "Сейчас ничего не выполнялось. Остановил на всякий случай."
