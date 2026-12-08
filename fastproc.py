"""Все процессы одним системным вызовом (NtQuerySystemInformation) — для «что грузит компьютер».

psutil открывает каждый процесс отдельно: ~250 процессов × 2 замера ≈ 2–3 с. Здесь один вызов ≈ 10 мс:
имя, PID, время процессора (user+kernel, в 100 нс) и рабочий набор памяти для всех процессов сразу.
Только 64-битная Windows (раскладка SYSTEM_PROCESS_INFORMATION для x64).
"""
from __future__ import annotations

import ctypes
import struct
import time

_SYSTEM_PROCESS_INFORMATION = 5
_STATUS_INFO_LENGTH_MISMATCH = 0xC0000004


def snapshot() -> dict[int, tuple[str, int, int]]:
    """{pid: (имя .exe, время процессора в 100 нс, рабочий набор в байтах)}."""
    ntdll = ctypes.windll.ntdll
    size = 1 << 20
    while True:
        buf = ctypes.create_string_buffer(size)
        need = ctypes.c_ulong(0)
        status = ntdll.NtQuerySystemInformation(_SYSTEM_PROCESS_INFORMATION, buf, size, ctypes.byref(need)) & 0xFFFFFFFF
        if status == _STATUS_INFO_LENGTH_MISMATCH:
            size = max(size * 2, need.value + 65536)
            continue
        if status != 0:
            raise OSError(f"NtQuerySystemInformation: 0x{status:08X}")
        break
    raw = buf.raw
    base = ctypes.addressof(buf)
    out: dict[int, tuple[str, int, int]] = {}
    off = 0
    while True:
        nxt = struct.unpack_from("<I", raw, off)[0]
        user, kernel = struct.unpack_from("<qq", raw, off + 40)
        name_len, _, name_ptr = struct.unpack_from("<HHxxxxQ", raw, off + 56)
        pid = struct.unpack_from("<Q", raw, off + 80)[0]
        ws = struct.unpack_from("<Q", raw, off + 144)[0]
        name = ""
        if name_ptr and name_len:
            start = name_ptr - base
            if 0 <= start < len(raw):
                name = raw[start:start + name_len].decode("utf-16-le", "replace")
        out[pid] = (name or ("System Idle Process" if pid == 0 else "?"), user + kernel, ws)
        if not nxt:
            break
        off += nxt
    if len(out) < 5:
        raise OSError("NtQuerySystemInformation вернул пустой список процессов")
    return out


def top(interval: float = 0.6) -> tuple[list[tuple[float, float, str]], float]:
    """([(% процессора от всей машины, МБ памяти, имя), …], общая загрузка %). Два снимка через interval."""
    import os
    ncpu = os.cpu_count() or 1
    a, t0 = snapshot(), time.perf_counter()
    time.sleep(interval)
    b, t1 = snapshot(), time.perf_counter()
    span = (t1 - t0) * 1e7 * ncpu                       # 100-нс тики всех ядер за интервал
    rows, idle = [], 0.0
    for pid, (name, cpu_b, ws) in b.items():
        prev = a.get(pid)
        used = (cpu_b - prev[1]) if prev and prev[0] == name else 0
        pct = max(0.0, 100.0 * used / span) if span else 0.0
        if pid == 0:
            idle = pct
            continue
        rows.append((pct, ws / 2**20, name))
    return rows, max(0.0, min(100.0, 100.0 - idle))
