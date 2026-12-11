"""Приватность экрана (Jarvis 2.0, фаза 8): что Джарвису можно смотреть, куда можно отправлять, что он помнит.

Настройки — data/screen_privacy.json (меняются голосом):
  mode        "on_request" — экран смотрится только когда владелец просит (по умолчанию); "off" — никогда;
  deny_apps   программы, которые не смотрятся никогда (по умолчанию — менеджеры паролей);
  deny_words  слова в заголовке окна, при которых окно не смотрится (банк, пароль, инкогнито…);
  allow_apps  если не пусто — смотрятся ТОЛЬКО эти программы;
  cloud       можно ли отправлять снимок в облачную модель (False — только локальная модель или отказ);
  history     вести ли журнал обращений к экрану (когда, какая программа, вопрос, куда ушло) — БЕЗ картинок.
Заблокированное окно не снимается вовсе: capture() отдаёт пустой кадр, look() честно говорит, почему не смотрит.
"""
from __future__ import annotations

import json
import re
import threading
from pathlib import Path
from typing import Optional

import core

PATH: Optional[Path] = None
HISTORY: Optional[Path] = None
_LOCK = threading.Lock()
DEFAULTS = {
    "mode": "on_request",
    "deny_apps": ["keepass.exe", "keepassxc.exe", "1password.exe", "bitwarden.exe", "lastpass.exe", "keeper.exe",
                  "dashlane.exe", "authy.exe"],
    "deny_words": ["банк", "bank", "пароль", "password", "инкогнито", "incognito", "inprivate", "private browsing",
                   "сбербанк", "тинькофф", "т-банк", "paypal", "kaspi", "click", "payme", "госуслуги"],
    "allow_apps": [],
    "cloud": True,
    "history": True,
}


def _p() -> Path:
    return PATH or core.DATA / "screen_privacy.json"


def _h() -> Path:
    return HISTORY or core.DATA / "screen_history.jsonl"


def settings() -> dict:
    try:
        data = json.loads(_p().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        data = {}
    return {**DEFAULTS, **{k: v for k, v in data.items() if k in DEFAULTS}}


def update(**changes) -> dict:
    with _LOCK:
        s = settings()
        s.update({k: v for k, v in changes.items() if k in DEFAULTS})
        _p().write_text(json.dumps(s, ensure_ascii=False, indent=1), encoding="utf-8")
        return s


def _exe(app: str) -> str:
    app = app.strip().lower()
    return app if app.endswith(".exe") else app.replace(" ", "") + ".exe"


def add_to(key: str, value: str) -> dict:
    s = settings()
    v = _exe(value) if key in ("deny_apps", "allow_apps") else value.strip().lower()
    if v and v not in s[key]:
        s[key] = s[key] + [v]
    return update(**{key: s[key]})


def remove_from(key: str, value: str) -> dict:
    s = settings()
    v = _exe(value) if key in ("deny_apps", "allow_apps") else value.strip().lower()
    return update(**{key: [x for x in s[key] if x != v]})


def check(title: str, exe: str) -> tuple[bool, str]:
    """(можно ли смотреть окно, причина отказа)."""
    s = settings()
    exe = (exe or "").lower()
    low = (title or "").lower()
    if s["mode"] == "off":
        return False, "просмотр экрана выключен (скажите «разреши смотреть экран»)"
    if exe and exe in s["deny_apps"]:
        return False, f"{exe} в списке программ, которые я не смотрю"
    word = next((w for w in s["deny_words"] if re.search(r"(?<![a-zа-яё])" + re.escape(w), low)), None)
    if word:
        return False, f"в заголовке окна «{word}» — такие окна я не смотрю"
    if s["allow_apps"] and exe not in s["allow_apps"]:
        return False, f"{exe or 'эта программа'} не в списке разрешённых"
    return True, ""


def foreground() -> tuple[str, str]:
    """(заголовок, exe) окна впереди; на не-Windows и в песочнице — пустые строки."""
    try:
        import vision
        import activity
        title, _rect = vision._window()
        return title, activity._foreground_app()
    except Exception:  # noqa: BLE001
        return "", ""


def log(title: str, exe: str, question: str, where: str, allowed: bool) -> None:
    if not settings()["history"]:
        return
    rec = {"at": core.now().isoformat(timespec="seconds"), "app": exe, "title": (title or "")[:80],
           "question": (question or "")[:120], "where": where, "allowed": allowed}
    with _LOCK, open(_h(), "a", encoding="utf-8") as f:
        f.write(json.dumps(rec, ensure_ascii=False) + "\n")


def history(limit: int = 20) -> list[dict]:
    try:
        lines = _h().read_text(encoding="utf-8").splitlines()
    except OSError:
        return []
    out = []
    for line in lines[-limit:]:
        try:
            out.append(json.loads(line))
        except ValueError:
            pass
    return out


def clear_history() -> int:
    n = len(history(10 ** 6))
    try:
        _h().unlink()
    except OSError:
        pass
    return n
