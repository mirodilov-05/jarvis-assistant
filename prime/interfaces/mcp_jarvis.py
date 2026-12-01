"""MCP-сервер J.A.R.V.I.S. (stdio, JSON-RPC 2.0) — только стандартная библиотека.

Закрывает пункт аудита «prime/config/mcp_servers.json — заглушка в 20 байт»:
теперь конфиг указывает на работающий сервер с реальными инструментами поверх
prime/core/memory_core.py.

Реализован минимум Model Context Protocol, достаточный для любого клиента:
  - initialize / notifications/initialized
  - ping
  - tools/list  (JSON Schema каждого инструмента + tool annotations)
  - tools/call

Инструменты:
  jarvis_tasks_open   — открытые задачи (readOnlyHint)
  jarvis_task_add     — создать задачу
  jarvis_task_finish  — завершить задачу
  jarvis_note_add     — сохранить заметку
  jarvis_health       — состояние базы памяти (readOnlyHint)

Запуск:   python -m prime.interfaces.mcp_jarvis
Транспорт: newline-delimited JSON-RPC 2.0 через stdin/stdout; все логи — в stderr
(иначе был бы повреждён сам протокол в stdout).
"""
from __future__ import annotations

import asyncio
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))  # корень repo/

from prime.core.memory_core import Memory

DB_PATH = Path(__file__).resolve().parents[2] / "data" / "prime.db"

TOOLS = [
    {
        "name": "jarvis_tasks_open",
        "description": "Показать открытые задачи J.A.R.V.I.S. (ближайшие — первыми).",
        "inputSchema": {"type": "object", "properties": {}, "required": []},
        "annotations": {"readOnlyHint": True, "destructiveHint": False},
    },
    {
        "name": "jarvis_task_add",
        "description": "Добавить задачу. Пример: text='купить хлеб', due='2026-12-02'.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "text": {"type": "string", "description": "Что сделать"},
                "due": {"type": "string", "description": "Срок, ISO-дата, необязательно"},
            },
            "required": ["text"],
        },
        "annotations": {"readOnlyHint": False, "destructiveHint": False},
    },
    {
        "name": "jarvis_task_finish",
        "description": "Пометить задачу выполненной по её номеру id.",
        "inputSchema": {
            "type": "object",
            "properties": {"id": {"type": "integer", "description": "Номер задачи"}},
            "required": ["id"],
        },
        "annotations": {"readOnlyHint": False, "destructiveHint": True},
    },
    {
        "name": "jarvis_note_add",
        "description": "Сохранить заметку в долговременную память.",
        "inputSchema": {
            "type": "object",
            "properties": {"text": {"type": "string", "description": "Текст заметки"}},
            "required": ["text"],
        },
        "annotations": {"readOnlyHint": False, "destructiveHint": False},
    },
    {
        "name": "jarvis_health",
        "description": "Проверка целостности базы памяти SQLite.",
        "inputSchema": {"type": "object", "properties": {}, "required": []},
        "annotations": {"readOnlyHint": True, "destructiveHint": False},
    },
]


def _text(payload: str) -> dict:
    return {"content": [{"type": "text", "text": payload}]}


async def _call_tool(name: str, args: dict) -> dict:
    mem = Memory(DB_PATH)
    try:
        if name == "jarvis_tasks_open":
            rows = await mem.open_tasks()
            if not rows:
                return _text("Открытых задач нет.")
            lines = [f"#{r['id']}" + (f" (до {r['due']})" if r["due"] else "") + f" {r['text']}" for r in rows]
            return _text("\n".join(lines))
        if name == "jarvis_task_add":
            task_id = await mem.add_task(args["text"], args.get("due") or None)
            return _text(f"Задача #{task_id} добавлена.")
        if name == "jarvis_task_finish":
            await mem.finish_task(int(args["id"]))
            return _text(f"Задача #{int(args['id'])} завершена.")
        if name == "jarvis_note_add":
            await mem.add_note(args["text"])
            return _text("Заметка сохранена.")
        if name == "jarvis_health":
            ok = await mem.integrity_ok()
            return _text("integrity_check: ok" if ok else "integrity_check: FAILED")
        return {"content": [{"type": "text", "text": f"Неизвестный инструмент: {name}"}], "isError": True}
    finally:
        mem.close()


def handle(msg: dict) -> dict | None:
    method = msg.get("method", "")
    msg_id = msg.get("id")
    is_request = msg_id is not None

    if method == "initialize":
        return {
            "jsonrpc": "2.0", "id": msg_id,
            "result": {
                "protocolVersion": "2025-11-25",
                "capabilities": {"tools": {"listChanged": False}},
                "serverInfo": {"name": "jarvis", "version": "1.0.0"},
            },
        }
    if method == "notifications/initialized":
        return None  # уведомление — ответ не требуется
    if method == "ping":
        return {"jsonrpc": "2.0", "id": msg_id, "result": {}}
    if method == "tools/list":
        return {"jsonrpc": "2.0", "id": msg_id, "result": {"tools": TOOLS}}
    if method == "tools/call":
        params = msg.get("params") or {}
        try:
            result = asyncio.run(_call_tool(params.get("name", ""), params.get("arguments") or {}))
            return {"jsonrpc": "2.0", "id": msg_id, "result": result}
        except Exception as exc:  # noqa: BLE001 — ошибка инструмента отдаётся клиенту, не роняя сервер
            return {"jsonrpc": "2.0", "id": msg_id,
                    "result": {"content": [{"type": "text", "text": f"Ошибка: {exc}"}], "isError": True}}
    if is_request:
        return {"jsonrpc": "2.0", "id": msg_id,
                "error": {"code": -32601, "message": f"Method not found: {method}"}}
    return None


def main() -> None:
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            msg = json.loads(line)
        except json.JSONDecodeError as exc:
            print(json.dumps({"jsonrpc": "2.0", "id": None,
                              "error": {"code": -32700, "message": f"Parse error: {exc}"}},
                             ensure_ascii=False), flush=True)
            continue
        resp = handle(msg)
        if resp is not None:
            print(json.dumps(resp, ensure_ascii=False), flush=True)


if __name__ == "__main__":
    main()
