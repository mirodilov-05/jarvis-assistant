"""Лестница способов: для действия берётся самый надёжный подходящий адаптер, при «не подошёл / не нашёл элемент» —
следующий. Мышь и клавиши (ступень 5) только при allow_input=True. Каждая попытка и снимки до/после — в evidence.
"""
from __future__ import annotations

from execution import ExecutionResult

from control import base
from control.adapters import AppsAdapter, DomAdapter, InputAdapter, UIAAdapter, VisionAdapter, XlsxAdapter
from control.base import FALL_THROUGH, INPUT, LEVEL_NAMES, WRITES, Target


class Controller:
    def __init__(self, adapters: list | None = None):
        if adapters is None:
            uia = UIAAdapter()
            adapters = [XlsxAdapter(), DomAdapter(), AppsAdapter(), uia, VisionAdapter(), InputAdapter(probe=uia)]
        self.adapters = sorted(adapters, key=lambda a: a.level)

    def ladder(self, action: str, target: Target, allow_input: bool = False) -> list:
        return [a for a in self.adapters if a.supports(action, target) and (allow_input or a.level < INPUT)]

    def snapshot(self, target: Target) -> dict:
        for a in self.ladder("snapshot", target):
            r = a.run("snapshot", target)
            if r.status == "success":
                return r.evidence
        return {}

    def do(self, action: str, target: Target, allow_input: bool = False, **kw) -> ExecutionResult:
        tried: list[dict] = []
        chain = self.ladder(action, target, allow_input)
        if not chain:
            blocked = not allow_input and any(a.supports(action, target) for a in self.adapters if a.level >= INPUT)
            code, say = ((base.NOT_ALLOWED, f"«{action}» здесь можно сделать только мышью и клавишами — для этого нужно ваше разрешение.")
                         if blocked else (base.NOT_SUPPORTED, f"Не знаю способа сделать «{action}» для «{target.label()}»."))
            return ExecutionResult("failed", say, {"action": action, "tried": []}, code,
                                   "разрешить мышь и клавиши" if blocked else "")
        before = self.snapshot(target) if action in WRITES else {}
        res = None
        for a in chain:
            try:
                res = a.run(action, target, **kw)
            except Exception as e:  # noqa: BLE001 — сломанный способ: записать и попробовать следующий
                res = ExecutionResult("failed", f"{a.name}: {e}", {"adapter": a.name}, base.NOT_SUPPORTED)
            tried.append({"adapter": a.name, "level": LEVEL_NAMES[a.level], "status": res.status, "code": res.error_code})
            if not (res.status == "failed" and res.error_code in FALL_THROUGH):
                break
        ev = {**res.evidence, "action": action, "tried": tried, "method": tried[-1]["level"]}
        if action in WRITES:
            ev.setdefault("before", before)
            ev.setdefault("after", self.snapshot(target))
        return ExecutionResult(res.status, res.summary, ev, res.error_code, res.next_action)


_default: Controller | None = None


def get() -> Controller:
    global _default
    if _default is None:
        _default = Controller()
    return _default


def use(c: Controller | None) -> None:
    global _default
    _default = c
