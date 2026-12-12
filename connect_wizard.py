"""Мастер подключения для владельца. Запуск: «Подключить ключи и почту.bat» (или python connect_wizard.py).

Ключ набирается скрыто, на экран и в журнал он не попадает. Хранится ключ в Диспетчере учётных данных Windows.
После ввода каждый ключ сразу проверяется. Флаг --check только показывает, что подключено, и ничего не спрашивает.
"""
from __future__ import annotations

import getpass
import shutil
import subprocess
import sys
from pathlib import Path

BASE = Path(__file__).resolve().parent
sys.path.insert(0, str(BASE))

import connect_setup as cs  # noqa: E402
from orchestrator import providers as pv  # noqa: E402


def _ask(q: str) -> str:
    try:
        return input(q).strip()
    except EOFError:
        return ""


def show(live: bool = False) -> None:
    print("\nЧто подключено" + (" (с живой проверкой ключей):" if live else ":"))
    for name, ok, why in cs.status_all(live):
        print(f"  [{'✓' if ok else ' '}] {name:22} {why}")


def ai_keys() -> None:
    for name in cs.AI:
        has = pv.CLASSES[name]().has_key()
        extra = " (вход через `ant auth login` найден)" if name == "anthropic" and cs.anthropic_profile() else ""
        print(f"\n{cs.TITLE[name]} — {'ключ есть' if has else 'ключа нет'}{extra}. Где взять: {pv.SPEC[name][2]}")
        val = getpass.getpass("  Вставьте ключ (Enter — пропустить, «-» — удалить): ").strip()
        if not val:
            continue
        cs.save_ai_key(name, "" if val == "-" else val)
        if val == "-":
            print("  Ключ удалён.")
            continue
        ok, why = cs.check_ai(name)
        print(f"  {'✓' if ok else '✗'} {why}")


def gmail() -> None:
    print("\nGmail, только чтение. Один раз в Google Cloud Console:\n"
          "  1) console.cloud.google.com → новый проект → «APIs & Services» → включить Gmail API;\n"
          "  2) «OAuth consent screen» → External, добавьте свою почту в Test users;\n"
          "  3) «Credentials» → Create credentials → OAuth client ID → тип «Desktop app» → Download JSON.")
    path = _ask("Путь к скачанному JSON (Enter — пропустить): ").strip('"')
    if not path:
        return
    try:
        cs.gmail_login(path)
        print("  ✓ Gmail подключён. Джарвис будет только читать письма.")
    except Exception as e:  # noqa: BLE001
        print(f"  ✗ {e}")


def outlook() -> None:
    print("\nOutlook / Microsoft 365, только чтение. Один раз в entra.microsoft.com:\n"
          "  App registrations → New registration → «Accounts in any org directory and personal Microsoft accounts»;\n"
          "  Authentication → «Allow public client flows» = Yes; API permissions → Microsoft Graph → Mail.Read.")
    cid = _ask("Application (client) ID (Enter — пропустить): ")
    if not cid:
        return
    tenant = _ask("Tenant (Enter — common): ") or "common"
    try:
        dc = cs.outlook_start(cid, tenant)
        print(f"\n  Откройте {dc.url} и введите код: {dc.user_code}\n  Жду входа…")
        cs.outlook_finish(cid, dc, tenant)
        print("  ✓ Outlook подключён.")
    except Exception as e:  # noqa: BLE001
        print(f"  ✗ {e}")


def telegram_bot() -> None:
    import connections
    print("\nTelegram-бот для команд с телефона: напишите @BotFather → /newbot → скопируйте токен.")
    val = getpass.getpass("  Токен бота (Enter — пропустить): ").strip()
    if val:
        connections.set_secret("telegram_bot:token", val)
        print("  ✓ Сохранено. Бот запустится при следующем старте Джарвиса.")


def cloud_node() -> None:
    import connections
    print("\nОблако 24/7 — только на вашем VPS (инструкция: cloud_core/README.md). NODE_TOKEN берётся из .env сервера,\n"
          "адрес сервера — в config.toml, раздел [cloud_node] url.")
    val = getpass.getpass("  NODE_TOKEN (Enter — пропустить): ").strip()
    if val:
        connections.set_secret("cloud:node_token", val)
        print("  ✓ Сохранено.")


def playwright() -> None:
    print("\nPlaywright — браузер, которым Джарвис управляет сам. Будет скачано около 150 МБ:\n"
          "пакет playwright из PyPI и Chromium от Microsoft.")
    if _ask("Установить? (да/нет): ").lower() not in ("да", "д", "y", "yes"):
        return
    py = str(BASE / ".venv" / "Scripts" / "python.exe")
    uv = shutil.which("uv")
    cmd = [uv, "pip", "install", "--python", py, "playwright"] if uv else [py, "-m", "pip", "install", "playwright"]
    if subprocess.call(cmd) == 0 and subprocess.call([py, "-m", "playwright", "install", "chromium"]) == 0:
        print("  ✓ Установлено.")
    else:
        print("  ✗ Установка не прошла — текст ошибки выше.")


MENU = [("ИИ-ключи: Claude, GPT, DeepSeek, Gemini, Groq", ai_keys), ("Gmail", gmail), ("Outlook", outlook),
        ("Telegram-бот", telegram_bot), ("Облако 24/7 (VPS)", cloud_node), ("Браузер Playwright", playwright),
        ("Проверить все ключи живым запросом", lambda: show(live=True))]


def main() -> None:
    if "--check" in sys.argv:
        show(live="--live" in sys.argv)
        return
    show()
    while True:
        print("\nЧто подключить?")
        for i, (t, _) in enumerate(MENU, 1):
            print(f"  {i}. {t}")
        print("  0. Выход")
        ch = _ask("> ")
        if ch in ("", "0"):
            break
        if ch.isdigit() and 1 <= int(ch) <= len(MENU):
            MENU[int(ch) - 1][1]()
    print("\nГотово. Перезапустите Джарвиса из трея, чтобы новые подключения подхватились.")


if __name__ == "__main__":
    main()
