"""A helper bot in Minecraft (Java Edition), driven by voice.

In Minecraft: Esc → «Открыть для сети» (Open to LAN) → «Разрешить читы» is not needed; then «Джарвис, подключи бота
к майнкрафту». Jarvis finds the world on the local network by itself (or say «… порт 54321», or set a server in
Настройки). The bot joins as «Jarvis» (offline account: LAN worlds and servers with online-mode=false).
Orders, each starting with «бот»: «иди ко мне», «следуй за мной», «стой», «добудь 20 дерева» (камня, угля, железа…),
«построй дом», «охраняй меня», «отдай всё», «что у тебя есть»; «отключи бота».
The bot is Node.js + mineflayer in minecraft_bot/ (installed on the first connect: npm install, about a minute).
"""
from __future__ import annotations

import json
import re
import shutil
import socket
import struct
import subprocess
import threading
import time
import urllib.request

import core
from core import Ctx, skill

DIR = core.BASE / "minecraft_bot"
CTL = 50790
MC: dict = {"proc": None, "install": False}
NUMS = {"один": 1, "одно": 1, "два": 2, "три": 3, "пять": 5, "десять": 10, "двадцать": 20, "тридцать": 30, "стак": 64, "много": 32}


def find_lan_world(wait: float = 3.0) -> int | None:
    """Minecraft announces an open-to-LAN world every 1.5 s on 224.0.2.60:4445: «[MOTD]…[/MOTD][AD]port[/AD]»."""
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM, socket.IPPROTO_UDP)
    try:
        s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        s.bind(("", 4445))
        s.setsockopt(socket.IPPROTO_IP, socket.IP_ADD_MEMBERSHIP, struct.pack("4sl", socket.inet_aton("224.0.2.60"), socket.INADDR_ANY))
        s.settimeout(wait)
        end = time.time() + wait
        while time.time() < end:
            data, _ = s.recvfrom(1024)
            m = re.search(rb"\[AD\](\d+)\[/AD\]", data)
            if m:
                return int(m.group(1))
    except OSError:
        return None
    finally:
        s.close()
    return None


def running() -> bool:
    p = MC["proc"]
    return bool(p and p.poll() is None)


def send(cmd: dict, timeout: float = 8) -> str:
    req = urllib.request.Request(f"http://127.0.0.1:{CTL}/cmd", data=json.dumps(cmd).encode("utf-8"),
                                 headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return json.loads(r.read().decode("utf-8")).get("reply", "")
    except OSError:
        return ""


def installed() -> bool:
    return (DIR / "node_modules" / "mineflayer").is_dir()


def install() -> str:
    npm = shutil.which("npm") or shutil.which("npm.cmd")
    if not npm:
        return "Нужен Node.js: скачайте с nodejs.org и повторите."
    MC["install"] = True
    try:
        r = subprocess.run([npm, "install", "--no-audit", "--no-fund"], cwd=str(DIR), capture_output=True, text=True,
                           timeout=600, creationflags=0x08000000)
        return "" if r.returncode == 0 and installed() else "Не получилось установить бота: " + (r.stderr or r.stdout)[-200:]
    finally:
        MC["install"] = False


def start(host: str, port: int) -> None:
    node = shutil.which("node") or "node"
    owner = core.setting("minecraft", "nickname", "")
    MC["proc"] = subprocess.Popen([node, "--max-old-space-size=768", str(DIR / "bot.js"), host, str(port), owner, str(CTL)], cwd=str(DIR),
                                  creationflags=0x08000000, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def connect(port: int | None) -> str:
    if running():
        return "Бот уже в игре."
    if not shutil.which("node"):
        return "Для бота нужен Node.js: скачайте с nodejs.org."
    if not installed():
        core.speak("Устанавливаю бота для Майнкрафта, это около минуты.", "ru")
        why = install()
        if why:
            return why
    host = core.setting("minecraft", "host", "127.0.0.1") or "127.0.0.1"
    port = port or core.setting("minecraft", "port", 0) or find_lan_world()
    if not port:
        return "Не нашёл открытый мир. В Майнкрафте: Esc, «Открыть для сети», затем повторите. Или скажите порт."
    start(host, int(port))
    for _ in range(40):                                # up to 20 s to join
        time.sleep(0.5)
        r = send({"cmd": "ping"}, timeout=2)
        if r == "ok":
            return "Бот зашёл в мир. Командуйте: «бот, иди ко мне», «бот, добудь 20 дерева», «бот, построй дом»."
        if r and r != "подключаюсь":
            stop()
            return f"Бот не смог зайти: {r}"
        if not running():
            break
    stop()
    return "Бот не смог зайти в мир. Проверьте, что мир открыт для сети и версия поддерживается."


def stop() -> None:
    if running():
        send({"cmd": "quit"}, timeout=2)
        time.sleep(0.5)
        if running():
            MC["proc"].terminate()
    MC["proc"] = None


@skill("mc.connect", title={"ru": "Подключить бота к Майнкрафту"},
       patterns={"ru": [r"^(?:джарвис )?(?:подключи|запусти|позови|включи) бота(?: в| к)? (?:майнкрафт\w*|minecraft)(?: (?:на )?порт (?P<p>\d{2,5}))?$",
                        r"^(?:джарвис )?(?:зайди|заходи) в (?:майнкрафт|minecraft)(?: (?:на )?порт (?P<p2>\d{2,5}))?$"]},
       examples={"ru": ["Подключи бота к майнкрафту", "Подключи бота к майнкрафту порт 54321"]}, priority=4)
def mc_connect(ctx: Ctx) -> str:
    p = ctx.match.groupdict().get("p") or ctx.match.groupdict().get("p2")

    def go() -> None:
        core.speak(connect(int(p) if p else None), "ru")

    threading.Thread(target=go, daemon=True, name="mc-connect").start()
    return "Ищу ваш мир в Майнкрафте…"


@skill("mc.disconnect", title={"ru": "Отключить бота от Майнкрафта"},
       patterns={"ru": [r"^(?:джарвис )?(?:отключи|выключи|убери) бота(?: из| от)?(?: майнкрафт\w*)?$", r"^(?:джарвис )?бот,? (?:выйди|уходи)(?: из игры)?$"]},
       examples={"ru": ["Отключи бота"]}, priority=4)
def mc_disconnect(ctx: Ctx) -> str:
    if not running():
        return "Бот и так не в игре."
    stop()
    return "Бот вышел из игры."


ORDERS = [
    (r"(?:иди|подойди|беги) (?:ко мне|сюда)|ко мне", {"cmd": "come"}),
    (r"(?:следуй|иди) за мной|за мной", {"cmd": "follow"}),
    (r"(?:стой|стоп|остановись|хватит|замри)", {"cmd": "stop"}),
    (r"(?:построй|построи|сделай|строй) (?:дом|домик|хижину|убежище)", {"cmd": "build"}),
    (r"(?:охраняй|защищай|прикрой) (?:меня|нас)?|охрана", {"cmd": "guard"}),
    (r"(?:отдай|дай|принеси|брось) (?:мне )?(?:всё|все|ресурсы|вещи|добычу)?", {"cmd": "give"}),
    (r"(?:что у тебя есть|инвентарь|как ты|статус|здоровье)", {"cmd": "status"}),
]
LONG = {"collect", "build", "give"}


@skill("mc.order", title={"ru": "Команды боту в Майнкрафте («бот, добудь 20 дерева»)"},
       patterns={"ru": [r"^(?:джарвис )?бот,? (?P<o>.+)$"]},
       examples={"ru": ["Бот иди ко мне", "Бот добудь 20 дерева", "Бот построй дом"]}, priority=4)
def mc_order(ctx: Ctx):
    if not running():
        return None if not re.search(r"майнкрафт|добудь|построй|охраняй|ко мне|за мной", ctx.norm) else \
            "Бот не в игре. Скажите «подключи бота к майнкрафту»."
    o = ctx.match.group("o").strip()
    m = re.match(r"(?:добудь|накопай|собери|наруби|выкопай|добывай|копай)(?: мне)? (?:(?P<n>\d+|один|одно|два|три|пять|десять|двадцать|тридцать|стак|много) )?(?P<w>.+)$", o)
    cmd = {"cmd": "collect", "n": int(m.group("n")) if m and (m.group("n") or "").isdigit() else NUMS.get((m.group("n") if m else "") or "", 10),
           "what": m.group("w")} if m else next((c for rx, c in ORDERS if re.search(rf"^(?:{rx})", o)), None)
    if not cmd:
        return "Бот понимает: иди ко мне, следуй за мной, стой, добудь 20 дерева, построй дом, охраняй меня, отдай всё, что у тебя есть."
    if cmd["cmd"] in LONG:                              # minutes of work: answer now, report when done
        def work() -> None:
            core.speak(send(cmd, timeout=900) or "Бот не ответил.", "ru")
        threading.Thread(target=work, daemon=True, name="mc-work").start()
        return {"collect": f"Иду добывать: {cmd.get('what', '')}.", "build": "Строю дом.", "give": "Несу тебе вещи."}[cmd["cmd"]]
    return send(cmd) or "Бот не ответил."


@skill("mc.nick", title={"ru": "Мой ник в Майнкрафте"},
       patterns={"ru": [r"^(?:джарвис )?мой ник в (?:майнкрафте|minecraft) (?P<n>[a-z0-9_]{3,16})$"]},
       examples={"ru": ["Мой ник в майнкрафте steve"]}, priority=4)
def mc_nick(ctx: Ctx) -> str:
    core.save_setting("minecraft", "nickname", ctx.match.group("n"))
    return f"Запомнил: бот будет слушать игрока {ctx.match.group('n')}."


@core.on_start
def _cleanup() -> None:
    import atexit
    atexit.register(stop)


core._LONG_OK.update({"mc.order", "mc.connect"})
