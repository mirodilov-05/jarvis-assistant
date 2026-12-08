"""Typed actions with a mandatory check of their result.

A Tool has parameters, a risk level, `run` (does the thing) and `verify` (looks at the world afterwards).
Registration refuses a tool without `verify`: «готово» is only said after the check saw the result.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Callable, Optional


class Risk(str, Enum):
    READ = "read"          # only looks (status, lists)
    CHANGE = "change"      # changes something reversible (open a program, volume)
    DANGER = "danger"      # hard to undo (close with unsaved work is the program's own prompt; shutdown) -> asks «да»


class Verdict(str, Enum):
    VERIFIED = "verified"      # the check saw the result
    FAILED = "failed"          # the check saw that it did not happen (reason says why)
    PENDING = "pending"        # the check continues in the background (a slow program window); it reports itself
    UNCHECKED = "unchecked"    # the world cannot be read here (no audio API): said honestly, never as «готово»


@dataclass
class Outcome:
    verdict: Verdict
    reply: str
    reason: str = ""                       # machine code: window_not_found, still_running, volume_not_changed…
    evidence: dict = field(default_factory=dict)

    @property
    def ok(self) -> bool:
        return self.verdict in (Verdict.VERIFIED, Verdict.PENDING)


@dataclass
class Tool:
    name: str
    title: str
    risk: Risk
    params: dict[str, type]
    run: Callable[..., Any]                             # run(ports, session, **args) -> state for verify
    verify: Callable[..., Outcome]                      # verify(ports, session, state, **args) -> Outcome
    describe: Callable[..., str] = lambda **a: ""       # dry-run text: what it WOULD do

    def check_args(self, args: dict) -> list[str]:
        errors = [f"нет параметра {k}" for k in self.params if k not in args]
        for k, v in args.items():
            if k not in self.params:
                errors.append(f"лишний параметр {k}")
            elif not isinstance(v, self.params[k]):
                errors.append(f"{k}: ожидался {self.params[k].__name__}")
        return errors


TOOLS: dict[str, Tool] = {}


def tool(name: str, *, title: str, risk: Risk, params: dict[str, type], verify: Optional[Callable[..., Outcome]],
         describe: Callable[..., str] | None = None):
    """Register a tool. Without verify it is a programming error, not a warning."""
    if verify is None:
        raise ValueError(f"инструмент {name} без проверки результата не регистрируется")

    def deco(fn):
        TOOLS[name] = Tool(name, title, risk, params, fn, verify, describe or (lambda **a: title))
        return fn
    return deco
