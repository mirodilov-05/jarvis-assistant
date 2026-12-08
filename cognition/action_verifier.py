"""Действие = цепочка шагов с проверкой результата. Никаких «готово», пока цель не достигнута на самом деле.

Каждый шаг: pre-condition → действие → post-condition (с ожиданием и повторами). Шаг, чей результат нельзя проверить,
получает честный статус `unverified`, а не `passed`. Любой провал превращается в DiagnosticFailure — «где и что
накосячило» простым языком — и попадает в журнал косяков (data/defects.jsonl, /api/engine/defects, 3D-панель).

Здесь же два надёжных сценария, которые раньше делали полдела:
* open_chat  — мессенджер: запустить → дождаться окна → открыть поиск → ввести имя → убедиться, что чат есть в
  результатах → выбрать → убедиться, что открыт именно этот чат (заголовок справа вверху);
* play_media — музыка/видео: открыть источник → вывести на передний план → нажать Play → убедиться, что звук идёт
  (по аудио-сессиям Windows), иначе нажать ещё раз и только потом честно сказать «не заиграло».

Сценарии принимают «операции» (ops) — функции работы с Windows. В проекте их дают плагины, в тестах — подделки.
"""

from __future__ import annotations

import difflib
import json
import logging
import re
import threading
import time
from collections import deque
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Optional, Protocol

from .schemas import DiagnosticFailure, StepStatus, StepTrace

log = logging.getLogger("jarvis.verifier")


# ---------------------------------------------------------------------------
# журнал косяков
# ---------------------------------------------------------------------------

class DefectJournal:
    def __init__(self, path: Optional[Path] = None, keep: int = 200):
        self.path = path
        self.items: deque[DiagnosticFailure] = deque(maxlen=keep)
        self._sinks: list[Callable[[dict], None]] = []
        self._lock = threading.Lock()
        if path and path.exists():
            try:
                for line in path.read_text(encoding="utf-8").splitlines()[-keep:]:
                    if line.strip():
                        self.items.append(DiagnosticFailure.model_validate_json(line))
            except (OSError, ValueError):
                log.warning("журнал косяков не прочитан", exc_info=True)

    def subscribe(self, fn: Callable[[dict], None]) -> Callable[[], None]:
        """Возвращает функцию отписки (нода облака слушает журнал только на время одной задачи)."""
        self._sinks.append(fn)

        def off() -> None:
            if fn in self._sinks:
                self._sinks.remove(fn)
        return off

    def add(self, failure: DiagnosticFailure) -> DiagnosticFailure:
        with self._lock:
            self.items.append(failure)
            if self.path:
                try:
                    self.path.parent.mkdir(parents=True, exist_ok=True)
                    if self.path.exists() and self.path.stat().st_size > 2_000_000:
                        self.path.replace(self.path.with_suffix(".old"))
                    with self.path.open("a", encoding="utf-8") as f:
                        f.write(failure.model_dump_json() + "\n")
                except OSError:
                    log.warning("косяк не записан на диск", exc_info=True)
        log.warning("КОСЯК %s [%s/%s]: %s", failure.action, failure.step_id, failure.root_cause_code, failure.human_reason)
        payload = {"type": "defect", "defect": failure.model_dump(mode="json")}
        for fn in list(self._sinks):
            try:
                fn(payload)
            except Exception:  # noqa: BLE001
                log.exception("слушатель журнала косяков упал")
        return failure

    def recent(self, limit: int = 50) -> list[DiagnosticFailure]:
        with self._lock:
            return list(self.items)[-limit:]

    def mark_fixed(self, defect_id: str) -> bool:
        with self._lock:
            for d in self.items:
                if d.id == defect_id:
                    d.fixed = True
                    return True
        return False

    def stats(self) -> dict:
        with self._lock:
            items = list(self.items)
        by: dict[str, int] = {}
        for d in items:
            by[d.root_cause_code] = by.get(d.root_cause_code, 0) + 1
        return {"total": len(items), "open": sum(1 for d in items if not d.fixed), "by_cause": by}


_JOURNAL: Optional[DefectJournal] = None


def get_journal() -> DefectJournal:
    global _JOURNAL
    if _JOURNAL is None:
        try:
            import core
            _JOURNAL = DefectJournal(core.DATA / "defects.jsonl")
            _JOURNAL.subscribe(core.emit)
        except Exception:  # noqa: BLE001 — вне Джарвиса (тесты, облако) журнал живёт в памяти
            _JOURNAL = DefectJournal()
    return _JOURNAL


# ---------------------------------------------------------------------------
# шаги
# ---------------------------------------------------------------------------

@dataclass
class Step:
    id: str
    action: Callable[[], Any]
    post: Optional[Callable[[Any], Optional[bool]]] = None   # True — достигнуто, False — нет, None — проверить нечем
    pre: Optional[Callable[[], bool]] = None
    pre_text: str = ""
    post_text: str = ""
    wait: float = 0.0                 # сколько ждать post-condition (окно грузится, плеер стартует)
    poll: float = 0.4
    retries: int = 0                  # сколько раз повторить действие, если post не выполнился
    root_cause: str = "post_condition_failed"
    human: str = ""                   # что сказать человеку, если шаг провалился
    fix_hint: str = ""
    optional: bool = False            # провал не обрывает сценарий (например, «закрыть всплывашку»)
    unverified_ok: bool = True        # можно ли идти дальше, если результат шага проверить нечем


@dataclass
class ActionOutcome:
    ok: bool
    status: StepStatus
    action: str
    steps: list[StepTrace] = field(default_factory=list)
    failure: Optional[DiagnosticFailure] = None
    data: dict = field(default_factory=dict)

    @property
    def unverified(self) -> bool:
        return self.status == StepStatus.unverified

    def reason(self) -> str:
        return self.failure.human_reason if self.failure else ""


class Cancelled(Exception):
    pass


class ActionRunner:
    def __init__(self, action: str, module: str = "", cancel: Optional[threading.Event] = None,
                 journal: Optional[DefectJournal] = None, sleep: Callable[[float], None] = time.sleep,
                 clock: Callable[[], float] = time.monotonic, trace_id: str = ""):
        self.action, self.module = action, module
        self.cancel = cancel
        self.journal = journal if journal is not None else get_journal()
        self.sleep, self.clock = sleep, clock
        self.trace_id = trace_id
        self.data: dict = {}

    def _check_cancel(self) -> None:
        if self.cancel is not None and self.cancel.is_set():
            raise Cancelled()

    def _wait_post(self, step: Step, result: Any) -> Optional[bool]:
        if step.post is None:
            return True
        end = self.clock() + step.wait
        while True:
            self._check_cancel()
            try:
                got = step.post(result)
            except Exception as e:  # noqa: BLE001 — сломанная проверка = не проверено, а не «успех»
                log.warning("проверка шага %s упала: %s", step.id, e)
                got = None
            if got is True or self.clock() >= end:
                return got
            if got is None and step.wait <= 0:
                return None
            self.sleep(step.poll)

    def run(self, steps: list[Step]) -> ActionOutcome:
        traces: list[StepTrace] = []
        overall = StepStatus.passed
        for step in steps:
            t0 = self.clock()
            tr = StepTrace(step_id=step.id, module=self.module, action_or_tool=getattr(step.action, "__name__", step.id),
                           pre_condition=step.pre_text, post_condition=step.post_text)
            try:
                self._check_cancel()
                if step.pre is not None and not step.pre():
                    tr.status, tr.root_cause_code = StepStatus.failed, "pre_condition_failed"
                    tr.human_reason = step.human or f"не выполнено условие перед шагом «{step.id}»: {step.pre_text}"
                    traces.append(tr)
                    if step.optional:
                        continue
                    return self._fail(traces, tr, step)
                result, verdict, attempt = None, None, 0
                for attempt in range(1, step.retries + 2):
                    self._check_cancel()
                    try:
                        result = step.action()
                    except Cancelled:
                        raise
                    except Exception as e:  # noqa: BLE001 — исключение шага = провал шага с причиной, не тишина
                        tr.actual_result = f"{type(e).__name__}: {e}"[:200]
                        verdict = False
                        if attempt <= step.retries:
                            continue
                        break
                    verdict = self._wait_post(step, result)
                    if verdict is True or verdict is None:
                        break
                tr.attempts, tr.ms = attempt, int((self.clock() - t0) * 1000)
                if not tr.actual_result:
                    tr.actual_result = _short(result)
                if verdict is True:
                    tr.status = StepStatus.retried if attempt > 1 else StepStatus.passed
                    if attempt > 1 and overall == StepStatus.passed:
                        overall = StepStatus.retried
                elif verdict is None:
                    tr.status = StepStatus.unverified
                    tr.human_reason = f"результат шага «{step.id}» проверить нечем: {step.post_text}"
                    overall = StepStatus.unverified
                    if not step.unverified_ok:
                        traces.append(tr)
                        return self._finish(traces, StepStatus.unverified)
                else:
                    tr.status, tr.root_cause_code = StepStatus.failed, step.root_cause
                    tr.human_reason = step.human or f"шаг «{step.id}» не достиг цели: {step.post_text}"
                    tr.fix_hint = step.fix_hint
                    traces.append(tr)
                    if step.optional:
                        continue
                    return self._fail(traces, tr, step)
                traces.append(tr)
            except Cancelled:
                tr.status, tr.root_cause_code, tr.human_reason = StepStatus.cancelled, "cancelled", "остановлено кнопкой «Стоп»"
                traces.append(tr)
                return ActionOutcome(False, StepStatus.cancelled, self.action, traces, None, self.data)
        return self._finish(traces, overall)

    def _finish(self, traces: list[StepTrace], status: StepStatus) -> ActionOutcome:
        return ActionOutcome(status in (StepStatus.passed, StepStatus.retried), status, self.action, traces, None, self.data)

    def _fail(self, traces: list[StepTrace], tr: StepTrace, step: Step) -> ActionOutcome:
        failure = DiagnosticFailure(action=self.action, module=self.module, step_id=step.id, root_cause_code=tr.root_cause_code,
                                    human_reason=tr.human_reason, fix_hint=step.fix_hint, steps=traces, trace_id=self.trace_id)
        if self.journal is not None:
            self.journal.add(failure)
        return ActionOutcome(False, StepStatus.failed, self.action, traces, failure, self.data)


def _short(v: Any) -> str:
    if v is None:
        return ""
    s = v if isinstance(v, str) else repr(v)
    return s[:160]


def norm_name(s: str) -> str:
    """«Мама ❤️» → «мама»: эмодзи и знаки не мешают сравнению."""
    return " ".join(re.sub(r"[^\w\s]", " ", (s or "").lower().replace("ё", "е")).split())


def _word_fits(want: str, seen: str) -> bool:
    """«мам» ~ «мама», «ахмада» ~ «ахмад» (падеж из голоса), но «ахмад» ≁ «ахмадали»: больше 2 лишних букв — другое имя."""
    if want == seen:
        return True
    short, long_ = sorted((want, seen), key=len)
    if len(short) >= 3 and long_.startswith(short) and len(long_) - len(short) <= 2:
        return True
    return len(short) >= 4 and difflib.SequenceMatcher(None, want, seen).ratio() >= 0.8


def same_person(want: str, seen: str) -> bool:
    """«Ахмад» совпадает с «Ахмад Каримов», «ахмада» и «Ахмад ✨», но не с «Ахмадали»; «оно жоним» — с «Онажоним»."""
    w, s = norm_name(want).split(), norm_name(seen).split()
    if not w or not s:
        return False
    if all(any(_word_fits(x, y) for y in s) for x in w):
        return True
    return len(w) > 1 and any(_word_fits("".join(w), y) for y in s)    # распознавание разорвало одно имя на два слова


# ---------------------------------------------------------------------------
# сценарий 1: открыть чат в мессенджере
# ---------------------------------------------------------------------------

class ChatOps(Protocol):
    def ensure_app_running(self) -> int: ...                # окно приложения (hwnd) или 0
    def wait_window_ready(self, hwnd: int) -> bool: ...    # окно на переднем плане и отвечает
    def open_search(self, hwnd: int) -> None: ...
    def type_query(self, text: str) -> None: ...
    def search_results(self, hwnd: int) -> Optional[list[str]]: ...   # имена в результатах; None — прочитать нечем
    def select_chat(self, hwnd: int, name: str) -> None: ...
    def opened_chat_title(self, hwnd: int) -> Optional[str]: ...     # заголовок открытого чата; None — прочитать нечем


def open_chat(ops: ChatOps, who: str, app: str = "Telegram", cancel: Optional[threading.Event] = None,
              journal: Optional[DefectJournal] = None, sleep: Callable[[float], None] = time.sleep,
              clock: Callable[[], float] = time.monotonic, window_wait: float = 15.0) -> ActionOutcome:
    who = (who or "").strip()
    r = ActionRunner(f"открыть чат «{who}» в {app}", f"messengers.{app.lower()}", cancel, journal, sleep, clock)
    if not who:
        tr = StepTrace(step_id="input", status=StepStatus.failed, root_cause_code="empty_contact", human_reason="не сказано, с кем открыть чат")
        return r._fail([tr], tr, Step("input", lambda: None, human=tr.human_reason))
    st: dict = {"hwnd": 0, "match": who}

    def start():
        st["hwnd"] = ops.ensure_app_running()
        return st["hwnd"]

    def ready():
        return ops.wait_window_ready(st["hwnd"])

    def search():
        ops.open_search(st["hwnd"])
        ops.type_query(who)

    def found(_):
        names = ops.search_results(st["hwnd"])
        if names is None:
            return None
        exact = norm_name(who).split()                     # «Мама» раньше «Мамед», если сказали «мам…»
        hit = next((n for n in names if exact and all(x in norm_name(n).split() for x in exact)), None) \
            or next((n for n in names if same_person(who, n)), None)
        if hit:
            st["match"] = hit
        return bool(hit)

    def select():
        ops.select_chat(st["hwnd"], st["match"])

    def opened(_):
        title = ops.opened_chat_title(st["hwnd"])
        r.data["title"] = title
        if title is None:
            return None
        ok = same_person(who, title)
        if not ok:          # причина с фактом — до записи в журнал, чтобы и в defects.jsonl было видно, что открылось
            verify.human = (f"после выбора открылся не тот чат: «{title.strip()}» вместо «{who}»" if title.strip()
                            else f"после выбора ни один чат не открылся (искали «{who}»)")
        return ok

    verify = Step("verify_chat_opened", lambda: None, post=opened, wait=4.0, root_cause="wrong_chat_opened",
                  human=f"после выбора открылся не чат «{who}»", fix_hint="Возможно, есть похожие имена — уточните фамилию")

    steps = [
        Step("ensure_app_running", start, post=lambda h: bool(h), wait=0, root_cause="app_not_running",
             human=f"{app} не запустился (нет окна приложения)", fix_hint=f"Проверьте, что {app} Desktop установлен и входит в аккаунт"),
        Step("wait_window_ready", lambda: st["hwnd"], post=lambda _: bool(ready()), wait=window_wait, root_cause="window_not_ready",
             human=f"окно {app} не прогрузилось за {int(window_wait)} с", fix_hint="Окно могло быть свёрнуто или зависло: откройте его вручную"),
        Step("open_search_and_type", search, post=found, wait=4.0, retries=1, root_cause="chat_not_found",
             human=f"в поиске {app} нет чата «{who}»", fix_hint="Скажите имя так, как контакт подписан в мессенджере"),
        Step("select_chat", select),
        verify,
    ]
    out = r.run(steps)
    out.data["hwnd"] = st["hwnd"]
    out.data["match"] = st["match"]
    return out


def chat_reply(out: ActionOutcome, who: str, app: str) -> str:
    """Что сказать человеку — честно, по фактическому результату."""
    if out.ok:
        return f"Чат «{out.data.get('match') or who}» в {app} открыт."
    if out.status == StepStatus.cancelled:
        return "Остановил."
    if out.unverified:
        return (f"Открыл {app} и выбрал «{who}», но проверить, что открыт именно этот чат, не могу — "
                f"посмотрите на экран, прежде чем говорить «отправь».")
    return f"Не открыл чат: {out.reason()}."


# ---------------------------------------------------------------------------
# сценарий 2: запустить воспроизведение
# ---------------------------------------------------------------------------

class MediaOps(Protocol):
    def ensure_player_or_tab(self) -> bool: ...     # открыть плеер / вкладку источника
    def focus_player(self) -> bool: ...
    def trigger_play(self) -> None: ...             # медиа-клавиша / кнопка Play / API
    def is_playing(self) -> Optional[bool]: ...     # идёт ли звук; None — проверить нечем


def play_media(ops: MediaOps, what: str, source: str = "плеер", cancel: Optional[threading.Event] = None,
               journal: Optional[DefectJournal] = None, sleep: Callable[[float], None] = time.sleep,
               clock: Callable[[], float] = time.monotonic, start_wait: float = 12.0, play_wait: float = 8.0) -> ActionOutcome:
    r = ActionRunner(f"включить «{what}» ({source})", f"media.{source}", cancel, journal, sleep, clock)

    def already(_):
        return ops.is_playing()

    steps = [
        Step("ensure_player_or_tab", ops.ensure_player_or_tab, post=lambda ok: bool(ok), root_cause="player_not_opened",
             human=f"{source} не открылся", fix_hint="Проверьте интернет и что браузер/плеер установлен"),
        Step("focus_player", ops.focus_player, post=lambda ok: True if ok else None, optional=True),
        # Многие источники играют сами (autoplay): сначала просто ждём звук, чтобы второе нажатие не поставило паузу
        Step("wait_autoplay", lambda: None, post=already, wait=start_wait, optional=True, root_cause="not_playing_yet"),
    ]
    out = r.run(steps)
    if out.status == StepStatus.cancelled or (out.failure and not out.ok and out.failure.step_id == "ensure_player_or_tab"):
        return out
    auto = next((s for s in out.steps if s.step_id == "wait_autoplay"), None)
    if auto and auto.status in (StepStatus.passed, StepStatus.retried):
        return ActionOutcome(True, StepStatus.passed, r.action, out.steps, None, r.data)
    if auto and auto.status == StepStatus.unverified:
        # звук проверить нечем: жать Play вслепую нельзя — у многих плееров это переключатель, поставим на паузу
        return ActionOutcome(False, StepStatus.unverified, r.action, out.steps, None, r.data)
    # звук не пошёл сам: жмём Play и проверяем; не пошёл — ещё раз, и только потом честный провал
    r2 = ActionRunner(r.action, r.module, cancel, journal, sleep, clock)
    out2 = r2.run([Step("trigger_play_and_verify", ops.trigger_play, post=lambda _: ops.is_playing(), wait=play_wait, retries=1,
                        root_cause="not_playing", unverified_ok=True,
                        human=f"{source} открыт, но воспроизведение не запустилось",
                        fix_hint="Возможно, нужна авторизация, реклама или страница ещё грузится — нажмите Play вручную")])
    out2.steps = out.steps + out2.steps
    if out2.failure:
        out2.failure.steps = out2.steps
    return out2


def play_reply(out: ActionOutcome, what: str, source: str) -> str:
    if out.ok:
        return f"Играет: {what}."
    if out.status == StepStatus.cancelled:
        return "Остановил."
    if out.unverified:
        return f"Открыл {source}, но проверить, что звук пошёл, не могу — скажите, если тихо."
    return f"{source[:1].upper() + source[1:]} открыт, но не заиграло: {out.reason()}." if out.failure and out.failure.step_id != "ensure_player_or_tab" \
        else f"Не включил: {out.reason()}."


# ---------------------------------------------------------------------------
# универсальные пост-условия (файлы, окна, текст)
# ---------------------------------------------------------------------------

def file_ready(path: Path | str, min_size: int = 1) -> bool:
    try:
        p = Path(path)
        return p.is_file() and p.stat().st_size >= min_size
    except OSError:
        return False


def wait_until(pred: Callable[[], Optional[bool]], timeout: float, poll: float = 0.3,
               sleep: Callable[[float], None] = time.sleep, clock: Callable[[], float] = time.monotonic) -> Optional[bool]:
    end = clock() + timeout
    while True:
        try:
            got = pred()
        except Exception:  # noqa: BLE001
            got = None
        if got is True or clock() >= end:
            return got
        sleep(poll)


def to_json(out: ActionOutcome) -> dict:
    return {"ok": out.ok, "status": out.status.value, "action": out.action, "steps": [s.model_dump(mode="json") for s in out.steps],
            "failure": out.failure.model_dump(mode="json") if out.failure else None,
            "data": json.loads(json.dumps(out.data, default=str, ensure_ascii=False))}
