"""Шифрование личных данных на диске (Jarvis 3.0, раздел 17 ТЗ): Windows DPAPI.

Файл, записанный здесь, расшифрует только эта учётная запись Windows на этом компьютере — скопированный на другой
ПК или прочитанный другим пользователем он бесполезен. Ключ хранит сама Windows, Джарвис его не видит и не хранит.

Чем шифруется: одобрения (там тексты писем и превью действий). На других системах (macOS/Linux) или при выключенной
настройке `[security] encrypt_private = false` — обычный JSON; старые незашифрованные файлы читаются как раньше и
шифруются при следующей записи.
"""
from __future__ import annotations

import base64
import ctypes
import json
import sys
from ctypes import wintypes
from pathlib import Path

MAGIC = "JVDPAPI1\n"
DLLS = None          # тесты дают настоящие (crypt32, kernel32), взятые до песочницы, где WinAPI подменён


class _Blob(ctypes.Structure):
    _fields_ = [("cbData", wintypes.DWORD), ("pbData", ctypes.POINTER(ctypes.c_char))]


def available() -> bool:
    return sys.platform == "win32"


def _call(fn_name: str, data: bytes) -> bytes:
    crypt32, kernel32 = DLLS or (ctypes.windll.crypt32, ctypes.windll.kernel32)
    buf = ctypes.create_string_buffer(data, len(data))
    src, out = _Blob(len(data), ctypes.cast(buf, ctypes.POINTER(ctypes.c_char))), _Blob()
    fn = getattr(crypt32, fn_name)
    ok = (fn(ctypes.byref(src), "jarvis" if fn_name == "CryptProtectData" else None, None, None, None, 0x1,
             ctypes.byref(out)) if fn_name == "CryptProtectData" else
          fn(ctypes.byref(src), None, None, None, None, 0x1, ctypes.byref(out)))
    if not ok:
        raise OSError(f"{fn_name} не сработал: {ctypes.GetLastError()}")
    try:
        return ctypes.string_at(out.pbData, out.cbData)
    finally:
        kernel32.LocalFree(out.pbData)


def protect(data: bytes) -> bytes:
    return _call("CryptProtectData", data)


def unprotect(data: bytes) -> bytes:
    return _call("CryptUnprotectData", data)


def enabled() -> bool:
    if not available():
        return False
    try:
        import core
        return bool(core.setting("security", "encrypt_private", True))
    except Exception:  # noqa: BLE001
        return True


def dumps(obj) -> str:
    raw = json.dumps(obj, ensure_ascii=False, indent=1)
    if not enabled():
        return raw
    try:
        return MAGIC + base64.b64encode(protect(raw.encode("utf-8"))).decode("ascii")
    except OSError:
        # шифрование недоступно (нет профиля Windows, песочница) — лучше открытый файл, чем потерянные данные
        try:
            import core
            core.log.warning("secure_store: DPAPI недоступен, файл записан без шифрования")
        except Exception:  # noqa: BLE001
            pass
        return raw


def loads(text: str):
    if text.startswith(MAGIC):
        return json.loads(unprotect(base64.b64decode(text[len(MAGIC):])).decode("utf-8"))
    return json.loads(text)


def write_json(path: Path, obj) -> None:
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(dumps(obj), encoding="utf-8")
    tmp.replace(path)


def read_json(path: Path, default=None):
    try:
        return loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return default


def is_encrypted(path: Path) -> bool:
    try:
        with path.open(encoding="utf-8") as f:
            return f.read(len(MAGIC)) == MAGIC
    except OSError:
        return False
