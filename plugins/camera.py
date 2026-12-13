"""Камера ноутбука: «выключи камеру» / «включи камеру» / «камера включена?» — с проверкой результата.

Как в Параметрах Windows → Конфиденциальность → Камера: доступ к камере для приложений (и классических программ)
запрещается или разрешается для вашей учётной записи (HKCU …\\CapabilityAccessManager\\ConsentStore\\webcam).
Администратор не нужен, драйвер не трогается: включить обратно — той же фразой. После записи значение читается
обратно: «выключил», только если Windows действительно хранит «запрещено». Если камера сейчас занята программой
(идёт звонок), Джарвис говорит об этом: программа может держать камеру, пока её не перезапустить.
"""
import re
import winreg

import core
from core import Ctx, skill

BASE = r"Software\Microsoft\Windows\CurrentVersion\CapabilityAccessManager\ConsentStore\webcam"
KEYS = (BASE, BASE + r"\NonPackaged")


def _read(path: str) -> str:
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, path) as k:
            return str(winreg.QueryValueEx(k, "Value")[0])
    except OSError:
        return ""


def _write(path: str, value: str) -> None:
    with winreg.CreateKeyEx(winreg.HKEY_CURRENT_USER, path, 0, winreg.KEY_SET_VALUE) as k:
        winreg.SetValueEx(k, "Value", 0, winreg.REG_SZ, value)


def allowed() -> bool | None:
    """True — разрешена, False — запрещена, None — Windows не хранит настройку (по умолчанию разрешено)."""
    v = _read(BASE)
    return None if not v else v.lower() == "allow"


def in_use() -> list[str]:
    """Программы, которые держат камеру прямо сейчас (LastUsedTimeStop = 0)."""
    out = []
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, BASE + r"\NonPackaged") as k:
            i = 0
            while True:
                try:
                    sub = winreg.EnumKey(k, i)
                except OSError:
                    break
                i += 1
                try:
                    with winreg.OpenKey(k, sub) as s:
                        if int(winreg.QueryValueEx(s, "LastUsedTimeStop")[0]) == 0 and int(winreg.QueryValueEx(s, "LastUsedTimeStart")[0]):
                            out.append(sub.split("#")[-1])
                except OSError:
                    continue
    except OSError:
        pass
    return out


def set_camera(allow: bool) -> tuple[bool, str]:
    value = "Allow" if allow else "Deny"
    try:
        for p in KEYS:
            _write(p, value)
    except OSError as e:
        return False, f"Windows не дал изменить доступ к камере: {e}"
    ok = all(_read(p) == value for p in KEYS)
    return ok, "" if ok else "запись не подтвердилась"


@skill("camera.off", title={"ru": "Выключить камеру (запретить доступ всем программам)"},
       patterns={"ru": [r"^(?:джарвис )?(?:выключи|отключи|запрети|заблокируй|закрой доступ к) (?:веб[- ]?)?камер[уаы]\w*(?: ноутбука| на ноутбуке)?$"]},
       examples={"ru": ["Выключи камеру", "Заблокируй веб-камеру"]}, priority=20)
def camera_off(ctx: Ctx) -> str:
    busy = in_use()
    ok, why = set_camera(False)
    if not ok:
        core.LAST_ACTION["failed"] = True
        return f"Не получилось выключить камеру: {why}."
    tail = f" Сейчас её держит {', '.join(busy)} — перезапустите программу, чтобы камера отключилась и там." if busy else ""
    return "Камера выключена: программы больше не получат к ней доступ. Включить — «включи камеру»." + tail


@skill("camera.on", title={"ru": "Включить камеру (разрешить доступ программам)"},
       patterns={"ru": [r"^(?:джарвис )?(?:включи|разреши|разблокируй|открой доступ к) (?:веб[- ]?)?камер[уаы]\w*(?: ноутбука| на ноутбуке)?$"]},
       examples={"ru": ["Включи камеру", "Разреши камеру"]}, priority=20)
def camera_on(ctx: Ctx) -> str:
    ok, why = set_camera(True)
    return "Камера включена: программы снова могут ею пользоваться." if ok else f"Не получилось включить камеру: {why}."


@skill("camera.status", title={"ru": "Включена ли камера и кто ею пользуется"},
       patterns={"ru": [r"^(?:джарвис )?(?:камера (?:включена|работает|выключена)|включена ли камера|кто (?:использует|держит) камеру)\??$"]},
       examples={"ru": ["Камера включена?"]}, priority=20)
def camera_status(ctx: Ctx) -> str:
    a = allowed()
    busy = in_use()
    state = "выключена (доступ запрещён)" if a is False else "включена"
    return f"Камера {state}." + (f" Сейчас ею пользуется: {', '.join(busy)}." if busy else "")
