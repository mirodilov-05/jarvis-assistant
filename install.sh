#!/usr/bin/env bash
# Джарвис на macOS и Linux: установка зависимостей и первый запуск ядра.
#   ./install.sh            установить и проверить
#   ./install.sh --check    только проверить, что есть
#
# ЧЕСТНО: на macOS и Linux это не проверялось на настоящем компьютере. Основная платформа — Windows 11
# (install.ps1). Что заведомо работает только на Windows: громкость отдельных приложений (pycaw), игровой режим,
# DPAPI-шифрование (на других системах — обычные файлы), горячие клавиши через keyboard (на Linux нужен root).
# Что должно работать везде: голосовые команды, ИИ-консилиум, почта, домашка, процессы, одобрения, Telegram.
set -euo pipefail
cd "$(dirname "$0")"

say() { printf '%s\n' "$*"; }
have() { command -v "$1" >/dev/null 2>&1; }

OS="$(uname -s)"
say "Система: $OS $(uname -m)"
missing=0
for tool in python3 git; do
  if have "$tool"; then say "[ есть ] $tool"; else say "[ нет  ] $tool"; missing=1; fi
done
if [ "$OS" = "Linux" ]; then
  for lib in portaudio ffmpeg; do
    if ldconfig -p 2>/dev/null | grep -q "$lib" || have "$lib"; then say "[ есть ] $lib"; else say "[ нет  ] $lib (звук/видео)"; fi
  done
fi
if [ "${1:-}" = "--check" ]; then exit $missing; fi
if [ $missing -ne 0 ]; then
  say "Сначала поставьте недостающее (macOS: brew install python git portaudio ffmpeg; Ubuntu: sudo apt install python3 python3-venv git portaudio19-dev ffmpeg)."
  exit 1
fi

if ! have uv; then
  say "Ставлю uv (менеджер Python-пакетов) с astral.sh…"
  curl -LsSf https://astral.sh/uv/install.sh | sh
  export PATH="$HOME/.local/bin:$PATH"
fi

uv venv .venv --python 3.12
# Windows-only пакеты (comtypes, pycaw) не ставим; keyboard на Linux требует root — заменяется pynput.
uv pip install --python .venv/bin/python \
  openwakeword "faster-whisper>=1.0" sounddevice numpy requests telethon "edge-tts>=7.3.1" "anthropic>=2.10.0" \
  keyring icalendar recurring-ical-events psutil pywebview "aiohttp>=3.9" pyyaml onnxruntime tokenizers av pypdf \
  openpyxl python-docx pynput "pydantic>=2.6"

say "Проверяю ядро без микрофона и сети…"
.venv/bin/python -X utf8 - <<'PY'
import importlib, sys
sys.path.insert(0, ".")
ok = True
for m in ("core", "os_adapters", "approvals", "autonomy", "mail_assistant", "homework", "proactive", "orchestrator"):
    try:
        importlib.import_module(m)
        print(f"[ ok ] {m}")
    except Exception as e:  # noqa: BLE001
        ok = False
        print(f"[сбой] {m}: {e.__class__.__name__}: {e}")
import os_adapters
print("Адаптер системы:", os_adapters.get().__class__.__name__)
sys.exit(0 if ok else 1)
PY
say "Готово. Ключи: .venv/bin/python connect_wizard.py · запуск: .venv/bin/python assistant.py"
